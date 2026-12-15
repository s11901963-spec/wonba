"""The GPU-training bridge's orchestrator (used by .github/workflows/gpu-train.yml). See
docs/systems/gpu-training-bridge.md for the full design and what is and is not verified against a live provider.

This script itself never touches a GPU (the Actions runner that runs it has none); it only:
  quote       the real-money cost estimate for a GPU type and a time budget, with a per-run ceiling      -> *.json
  run         create a rented GPU pod (RunPod), poll it, fetch its results, always terminate it after    -> *.json
  terminate   the manual kill-switch: stop one pod by id, right now, from a GitHub Actions run           -> (prints)

Every network call this script makes to RunPod or GitHub goes through a small function parameter (`post`/`fetcher`)
so it can be exercised in tests with a fake responder, the same dependency-injection shape this repository already
uses elsewhere (e.g. wonba/evolution/datasets.py:search(..., fetch=fetch)). No secret value is ever printed, saved
to a file, or included in an exception message.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from wonba.evolution import model_registry  # noqa: E402

RUNPOD_GRAPHQL = "https://api.runpod.io/graphql"
RUNPOD_REPO_DEFAULT = "s11901963-spec/wonba"

# Published per-GPU-type on-demand hourly rates (USD), as RunPod's public pricing page listed them when this was
# written (see docs/systems/gpu-training-bridge.md section 5). These are an upper-bound estimate for the cost
# guardrail, not a live quote: RunPod's own pricing page is the source of truth and may have changed since.
GPU_RATES_USD_PER_HOUR = {
    "RTX A4000": 0.17,
    "RTX A5000": 0.27,
    "RTX A6000": 0.49,
    "RTX 4090": 0.39,
    "A100 80GB": 1.19,
}
DEFAULT_GPU_TYPE = "RTX A4000"
DEFAULT_MAX_USD = 10.0


def jsave(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def quote(gpu_type: str, budget_minutes: float, max_usd: float = DEFAULT_MAX_USD, confirm_cost: bool = False) -> dict:
    """The cost-estimate guardrail's math: published hourly rate x hours, with a per-run ceiling that needs an
    explicit confirm_cost=True to cross. Always computed, in both dry-run and real modes, before any pod exists."""
    rate = GPU_RATES_USD_PER_HOUR.get(gpu_type)
    if rate is None:
        return {"ok": False, "reason": f"unknown gpu_type '{gpu_type}'; known: {', '.join(sorted(GPU_RATES_USD_PER_HOUR))}"}
    hours = max(0.0, float(budget_minutes)) / 60.0
    estimated_usd = round(rate * hours, 2)
    over = estimated_usd > max_usd
    return {
        "ok": True, "gpu_type": gpu_type, "rate_usd_per_hour": rate, "budget_minutes": budget_minutes, "hours": round(hours, 3),
        "estimated_usd": estimated_usd, "ceiling_usd": max_usd, "over_ceiling": over, "allowed": (not over) or confirm_cost,
        "note": "published rate at authoring time; RunPod's own pricing page is the source of truth and may have changed since",
    }


def cmd_quote(a):
    q = quote(a.gpu_type, a.budget_minutes, a.max_usd, a.confirm_cost)
    jsave(a.out, q)
    print(json.dumps(q, ensure_ascii=False))
    if not q.get("ok"):
        sys.exit(2)


# ---------------------------------------------------------------- RunPod (dependency-injected network calls)

def runpod_graphql(query: str, variables: dict, api_key: str, post=None) -> dict:
    """One GraphQL call to RunPod. `post(url, body, headers) -> (status, json_body)` is injected so tests can use a
    fake responder; the real default uses urllib (no extra dependency needed on the Actions runner)."""
    if post is None:
        def post(url, body, headers):
            req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (fixed https host, not user input)
                return r.status, json.loads(r.read().decode("utf-8"))
    status, body = post(f"{RUNPOD_GRAPHQL}?api_key={api_key}", {"query": query, "variables": variables}, {"Content-Type": "application/json"})
    if status != 200 or "errors" in (body or {}):
        raise RuntimeError(f"RunPod GraphQL call failed: HTTP {status}, {(body or {}).get('errors')}")
    return body["data"]


POD_CREATE_MUTATION = """
mutation podFindAndDeployOnDemand($input: PodFindAndDeployOnDemandInput) {
  podFindAndDeployOnDemand(input: $input) { id desiredStatus imageName }
}
"""
POD_STATUS_QUERY = """
query pod($podId: String!) { pod(input: {podId: $podId}) { id desiredStatus runtime { uptimeInSeconds } } }
"""
POD_TERMINATE_MUTATION = """
mutation podTerminate($input: PodTerminateInput) { podTerminate(input: $input) }
"""


def create_pod(api_key: str, *, name: str, image: str, gpu_type: str, env: dict, docker_args: str, post=None) -> str:
    """Creates one on-demand GPU pod. Returns its id. `env` (e.g. the GH_DISPATCH_TOKEN value the pod needs to push
    its own results back) is sent only in this one request body, never written to a file or printed here."""
    data = runpod_graphql(POD_CREATE_MUTATION, {"input": {
        "name": name, "imageName": image, "gpuTypeId": gpu_type, "cloudType": "SECURE",
        "containerDiskInGb": 30, "volumeInGb": 0, "dockerArgs": docker_args,
        "env": [{"key": k, "value": v} for k, v in env.items()],
    }}, api_key, post)
    return data["podFindAndDeployOnDemand"]["id"]


def pod_status(api_key: str, pod_id: str, post=None) -> dict:
    data = runpod_graphql(POD_STATUS_QUERY, {"podId": pod_id}, api_key, post)
    return data["pod"] or {}


def terminate_pod(api_key: str, pod_id: str, post=None) -> bool:
    """The automatic half of the kill-switch (see docs/systems/gpu-training-bridge.md section 5): always called,
    success or failure, so a run never keeps billing after this script stops watching it."""
    data = runpod_graphql(POD_TERMINATE_MUTATION, {"input": {"podId": pod_id}}, api_key, post)
    return bool(data.get("podTerminate"))


def fetch_branch_file(repo: str, branch: str, path: str, fetcher=None) -> bytes | None:
    """A plain, public raw.githubusercontent.com read (no token needed; same mechanism server/src/skills.ts and
    models-lab.ts already use to read the 'shots' branch). None means not there (yet)."""
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{path}"
    if fetcher is None:
        def fetcher(u):
            req = urllib.request.Request(u, headers={"User-Agent": "wonba-gpu-train"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310
                    return r.status, r.read()
            except Exception:  # noqa: BLE001
                return 404, b""
    status, body = fetcher(url)
    return body if status == 200 else None


def cmd_run(a):
    status = {"request_id": a.run_id, "model": a.model, "gpu_type": a.gpu_type, "budget_minutes": a.budget_minutes,
              "dry_run": a.dry_run, "pod_id": None, "status": "starting", "t_start": model_registry._now()}
    q = quote(a.gpu_type, a.budget_minutes, a.max_usd, a.confirm_cost)
    status["cost_estimate"] = q
    if not q.get("ok"):
        status["status"] = "failed"
        status["reason"] = q.get("reason")
        jsave(a.out, status)
        print(json.dumps(status, ensure_ascii=False))
        sys.exit(2)
    if q["over_ceiling"] and not a.confirm_cost:
        status["status"] = "refused_cost"
        status["reason"] = f"estimated ${q['estimated_usd']} exceeds the ${q['ceiling_usd']} per-run ceiling; re-run with confirm_cost to proceed anyway"
        jsave(a.out, status)
        print(json.dumps(status, ensure_ascii=False))
        sys.exit(3)
    if a.dry_run:
        status["status"] = "quoted"
        status["note"] = "dry run: no pod was created and nothing was spent"
        jsave(a.out, status)
        print(json.dumps(status, ensure_ascii=False))
        return

    api_key = os.environ.get("RUNPOD_API_KEY", "")
    git_token = os.environ.get("GH_RESULTS_TOKEN", "")   # the pod's own copy of GH_DISPATCH_TOKEN, passed only as an env var
    if not api_key:
        status["status"] = "failed"
        status["reason"] = "RUNPOD_API_KEY is not set on this runner"
        jsave(a.out, status)
        print(json.dumps(status, ensure_ascii=False))
        sys.exit(4)

    results_branch = f"gpu-runs/{a.run_id}"
    docker_args = (
        f"bash -lc 'git clone --depth 1 https://github.com/{a.repo} /w && cd /w && git checkout {a.commit} && "
        f"bash scripts/gpu_train_pod_entry.sh {a.model} {a.task} {a.budget_minutes} {results_branch}'"
    )
    pod_id = None
    try:
        pod_id = create_pod(api_key, name=f"wonba-gpu-train-{a.run_id}", image=a.image, gpu_type=a.gpu_type,
                             env={"GH_DISPATCH_TOKEN": git_token} if git_token else {}, docker_args=docker_args)
        status["pod_id"] = pod_id
        status["status"] = "running"
        jsave(a.out, status)

        deadline = time.time() + (a.budget_minutes * 60 * 1.25) + 15 * 60   # section 5: budget + grace, enforced from outside too
        results = None
        while time.time() < deadline:
            results = fetch_branch_file(a.repo, results_branch, "result.json")
            if results is not None:
                break
            ps = pod_status(api_key, pod_id)
            if ps.get("desiredStatus") in ("EXITED", "TERMINATED"):
                break
            time.sleep(a.poll_seconds)

        if results is None:
            status["status"] = "timeout_or_pod_stopped"
            status["reason"] = "no result.json appeared on the results branch before the deadline"
        else:
            manifest = json.loads(results.decode("utf-8"))
            status["result_manifest"] = manifest
            status["status"] = "succeeded" if manifest.get("ok") else "failed"
    except Exception as e:  # noqa: BLE001
        status["status"] = "failed"
        status["reason"] = f"{type(e).__name__}: {e}"
    finally:
        if pod_id:
            try:
                terminate_pod(api_key, pod_id)
                status["pod_terminated"] = True
            except Exception as e:  # noqa: BLE001
                status["pod_terminated"] = False
                status["terminate_error"] = f"{type(e).__name__}: {e} -- the owner must stop pod {pod_id} by hand in the RunPod dashboard"
    jsave(a.out, status)
    print(json.dumps({k: v for k, v in status.items() if k != "result_manifest"}, ensure_ascii=False))
    if status["status"] not in ("succeeded", "quoted"):
        sys.exit(5)


def cmd_terminate(a):
    api_key = os.environ.get("RUNPOD_API_KEY", "")
    if not api_key:
        print("RUNPOD_API_KEY is not set on this runner", file=sys.stderr)
        sys.exit(4)
    ok = terminate_pod(api_key, a.pod_id)
    print(json.dumps({"pod_id": a.pod_id, "terminated": ok}))
    if not ok:
        sys.exit(1)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("quote")
    s.add_argument("--gpu-type", default=DEFAULT_GPU_TYPE)
    s.add_argument("--budget-minutes", type=float, default=60)
    s.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD)
    s.add_argument("--confirm-cost", action="store_true")
    s.add_argument("--out", required=True)

    s = sub.add_parser("run")
    s.add_argument("--model", required=True)
    s.add_argument("--task", default="tool-choice")
    s.add_argument("--gpu-type", default=DEFAULT_GPU_TYPE)
    s.add_argument("--budget-minutes", type=float, default=60)
    s.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD)
    s.add_argument("--confirm-cost", action="store_true")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--run-id", required=True)
    s.add_argument("--repo", default=RUNPOD_REPO_DEFAULT)
    s.add_argument("--commit", default="main")
    s.add_argument("--image", default="runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04")
    s.add_argument("--poll-seconds", type=int, default=30)
    s.add_argument("--out", required=True)

    s = sub.add_parser("terminate")
    s.add_argument("--pod-id", required=True)

    a = ap.parse_args(argv)
    # argparse stores --budget-minutes as a.budget_minutes etc.
    {"quote": cmd_quote, "run": cmd_run, "terminate": cmd_terminate}[a.cmd](a)


if __name__ == "__main__":
    main()
