"""Run the real skill-acquisition pipeline (wonba/skills/growth.py + lifecycle.py) from a GitHub Actions runner,
for a request that came from the public web chat through the Worker bridge (server/src/index.ts -> repository_dispatch).

This is NOT a second implementation of the engine: it builds the same App() + SkillManager the desktop app builds,
calls the same growth.plan()/pipeline.acquire() the desktop tools call, and writes one honest status JSON record of
what really happened (discover -> vet -> download -> neutralize -> test -> register), with the real GitHub Actions
run id as evidence. See docs/systems/web-skills-bridge.md for the design and its limits.

Usage: python scripts/skill_acquire_ci.py --request "<the user's description>" --request-id <id> --out <path.json>
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path


def run(request: str, request_id: str, run_url: str) -> dict:
    # Fresh, disposable App: no desktop data carries over, no desktop data is touched by this run.
    tmp = Path(tempfile.mkdtemp(prefix="wonba-skill-ci-"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from wonba.app import App  # noqa: E402

    app = App(data_dir=tmp / "data", workspace=tmp / "ws", offline=False, modules=["skills"])
    sk = app.skills
    if sk is None:
        return {"ok": False, "request_id": request_id, "error": f"skills module failed to load: {app.module_errors.get('skills')}",
                "run_url": run_url, "finished": time.time(), "promote": False}

    plan = sk.plan_growth(request)
    if not plan["capabilities"]:
        return {"ok": True, "request_id": request_id, "request": request, "status": "no_known_capability",
                "message": "لم يتعرّف محرك المهارات على حاجة معروفة في هذا الطلب (كلمات الوصف لا تطابق أي قدرة مسجّلة)؛ "
                           "لم يُطلب أي بحث أو تثبيت.",
                "run_url": run_url, "finished": time.time(), "promote": False}
    if not plan["missing"]:
        return {"ok": True, "request_id": request_id, "request": request, "status": "already_covered",
                "message": "الطلب مغطى بمهارة مفعّلة حالياً، لا حاجة لمهارة جديدة.",
                "capabilities": plan["capabilities"], "covered": plan["covered"], "run_url": run_url, "finished": time.time(), "promote": False}
    if not plan["proposals"]:
        return {"ok": False, "request_id": request_id, "request": request, "status": "no_candidate",
                "error": "لم يُعثر على مرشح مناسب على GitHub لهذه الحاجة.",
                "missing": plan["missing"], "errors": plan["errors"], "run_url": run_url, "finished": time.time(), "promote": False}

    prop = plan["proposals"][0]
    cap = prop["capability"]
    pick = next((i for i in prop["inspected"] if i.get("ok") and i.get("installable") and not i.get("installed")), None)
    if pick is None:
        return {"ok": False, "request_id": request_id, "request": request, "status": "no_installable_candidate",
                "capability": cap["id"], "candidates": prop["candidates"], "run_url": run_url, "finished": time.time(), "promote": False}

    # approved=True: the public request itself (made through the Worker bridge) is the human go-ahead for THIS
    # automated path; the pipeline's own vetting (license, risk, structural/context/functional checks) still runs
    # unchanged and can still fail or refuse the skill. See docs/systems/web-skills-bridge.md, "What approved=True
    # means here" for why this is not a silent bypass of safety, only of the interactive click.
    out = sk.pipeline.acquire(pick["repo"], pick["path"], "", task_id=f"skillreq-{request_id}", request=request,
                               capability=cap, approved=True)
    out["ok"] = bool(out.get("ok"))
    out.update({"request_id": request_id, "request": request, "status": "acquired" if out["ok"] else "failed",
                "run_url": run_url, "finished": time.time()})

    # Promotion: a skill only becomes a permanent part of WONBA (wonba/skills/builtin/<name>/, committed to main by
    # the workflow) when the real pipeline actually marked it ACTIVE (format + context + functional checks all
    # passed) -- never on a bare "ok": the status JSON on the shots branch is proof the engine ran, not proof the
    # skill is good enough to ship. A FAILED skill stays only as evidence (see docs/systems/web-skills-bridge.md).
    result = out.get("result") or {}
    out["promote"] = bool(out["ok"] and result.get("status") == "active" and result.get("path"))
    if out["promote"]:
        skill_dir = Path(result["path"])
        out["skill_dir"] = str(skill_dir)
        out["skill_name"] = out.get("name", "")
        ev = next((s for s in out.get("steps", []) if s.get("step") == "evaluate"), {})
        (skill_dir / "ACQUISITION.md").write_text(
            "# Acquired through the public web-chat bridge\n\n"
            f"- Original request (user's own words): {request}\n"
            f"- Matched capability: {cap.get('id', '')} ({cap.get('title', '')})\n"
            f"- Source: https://github.com/{pick['repo']}/tree/{result.get('commit_sha', '')}/{pick['path']}\n"
            f"- License found: {ev.get('license') or 'not identified'}"
            + (" -- NEEDS REVIEW: no recognisable license was found upstream; a human should confirm this skill "
               "may be used/redistributed before relying on it.\n" if ev.get('verdict') == "needs review" else
               (" (allow-listed)\n" if ev.get('license') else "\n")) +
            f"- Vetting verdict: {ev.get('verdict', 'unknown')}"
            + ((" -- " + "; ".join(ev.get("reasons", []))) if ev.get("reasons") else "") + "\n"
            f"- Risk level: {ev.get('risk', 'unknown')}\n"
            f"- Verified (format + context + functional checks): active, {time.strftime('%Y-%m-%d', time.gmtime())}\n"
            f"- GitHub Actions run that acquired and verified it: {run_url}\n"
            "\nThis file is written by scripts/skill_acquire_ci.py; see docs/systems/web-skills-bridge.md.\n",
            encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--request", required=True)
    ap.add_argument("--request-id", required=True)
    ap.add_argument("--run-url", default="")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    try:
        result = run(args.request, args.request_id, args.run_url)
    except Exception as e:  # noqa: BLE001
        result = {"ok": False, "request_id": args.request_id, "request": args.request,
                  "status": "error", "error": f"{type(e).__name__}: {e}", "run_url": args.run_url, "finished": time.time(), "promote": False}
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False)[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
