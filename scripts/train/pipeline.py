"""The model pipeline's steps (used by .github/workflows/model-pipeline.yml, each step also runs by hand).

  hardware      record this machine (CPU, RAM, GPU, VRAM, disk, libraries)            -> hw.json
  base-info     the base model's revision, license, size, architecture from the Hub   -> base.json
  search        open datasets for a measured weakness, with license decisions         -> search.json
  data          the data engine on the accepted datasets                               -> data/ (+ manifest.json)
  tool-schemas  WONBA's real tool definitions for the frozen tools suite              -> wonba_tools.json
  plan          a training configuration that fits this machine, or a refusal (exit 3) -> plan.json
  decide        baseline vs trained on the same items: improve without regression     -> decision.json
  register      add the base, the version and the decision to the model registry      -> registry.json + run record
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wonba.evolution import data_engine, datasets, hardware, model_registry  # noqa: E402

SUITES_DIR = ROOT / "wonba" / "evolution" / "suites"


def jload(p):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p and p.exists() and p.stat().st_size else {}


def jsave(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def cmd_hardware(a):
    hw = hardware.detect(a.path)
    jsave(a.out, hw)
    print(json.dumps(hw))


def cmd_base_info(a):
    info = datasets.fetch_json(f"{datasets.HF}/api/models/{urllib.parse.quote(a.model, safe='/')}")
    card = info.get("cardData") or {}
    lic = card.get("license") or next((t.split(":", 1)[1] for t in info.get("tags") or [] if str(t).startswith("license:")), "")
    st = info.get("safetensors") or {}
    params = st.get("total") or 0
    cfg = info.get("config") or {}
    rec = {"model": a.model, "revision": info.get("sha", ""), "license": lic, "license_decision": datasets.license_decision(lic)["decision"],
           "params": params, "params_b": round(params / 1e9, 3) if params else hardware.billions(a.model),
           "architectures": cfg.get("architectures") or [], "model_type": cfg.get("model_type", ""),
           "gated": bool(info.get("gated")), "pipeline_tag": info.get("pipeline_tag", ""), "last_modified": info.get("lastModified", ""),
           "url": f"{datasets.HF}/{a.model}", "open_weight": True}
    jsave(a.out, rec)
    print(json.dumps(rec))
    if rec["license_decision"] != "accepted" or rec["gated"] or not rec["revision"]:
        print(f"the base model is not eligible: license {lic or 'missing'}, gated {rec['gated']}", file=sys.stderr)
        sys.exit(3)


def weakest(report: dict) -> tuple[str, dict]:
    """The weakest suite the lab measured that ready-made data can help (screen steps have none: WONBA generates them)."""
    for w in report.get("weakest") or []:
        if w.get("suite") in datasets.QUERIES:
            return w["suite"], {"suite": w["suite"], "score": w.get("score"), "level": report.get("level"), "day": report.get("day"),
                                "run": (report.get("baseline") or {}).get("run")}
    return "tools", {"note": "no lab measurement found: tool choice by default"}


def cmd_search(a):
    source = {}
    if a.weakness == "auto":
        a.weakness, source = weakest(jload(a.lab_report))
        print("weakness from the lab:", json.dumps(source, ensure_ascii=False))
    res = datasets.search(a.weakness, limit=a.limit)
    res["weakness_source"] = source
    jsave(a.out, res)
    for c in res["candidates"]:
        print(f"{c['decision']:15} {c['license']:18} {c['id']} @ {str(c['revision'])[:12]} ({c.get('reason')})")
    print(json.dumps(res["counts"]), res["errors"][:5])


def _pick_files(rec: dict) -> list[str]:
    files = [f for f in (rec.get("size") or {}).get("data_files") or [] if (f.get("bytes") or 0) <= 400 * 1024 * 1024]
    files.sort(key=lambda f: (0 if "train" in f["name"].lower() else 1, f.get("bytes") or 0))
    return [f["name"] for f in files[:3]]


def cmd_data(a):
    search = jload(a.search)
    used, tried = [], []
    for rec in [c for c in search.get("candidates", []) if c["decision"] == "accepted"]:
        if len(used) >= a.max_datasets:
            break
        for f in _pick_files(rec):
            try:
                p = datasets.download(rec, f, Path(a.cache) / rec["id"].replace("/", "__") / f)
                rows = data_engine.read_rows(p, limit=40000)
            except Exception as e:  # noqa: BLE001
                tried.append({"id": rec["id"], "file": f, "error": f"{type(e).__name__}: {str(e)[:160]}"})
                continue
            exs = [x for x in (data_engine.to_example(r) for r in rows) if x]
            tried.append({"id": rec["id"], "file": f, "rows": len(rows), "readable": len(exs)})
            print(f"{rec['id']} {f}: {len(rows)} rows, {len(exs)} readable tool-call examples", flush=True)
            if len(exs) >= a.min_rows:
                random.Random(20261214).shuffle(rows)          # a fixed sample, the same on every run
                keep = [r for r in rows if data_engine.to_example(r)][: a.per_dataset]
                used.append({"kind": "ready-made", "id": rec["id"], "revision": rec["revision"], "license": rec["license"],
                             "license_decision": rec["decision"], "file": f, "url": rec["url"], "examples": keep, "raw": True})
                break
    if not used:
        jsave(Path(a.out) / "manifest.json", {"blocked": True, "block_reasons": ["no accepted dataset could be read"], "tried": tried})
        print("no accepted dataset could be read", tried, file=sys.stderr)
        sys.exit(4)
    man = data_engine.build(used, Path(a.out), SUITES_DIR, sizes=(a.train, a.val, a.test))
    man["tried"] = tried
    man["weakness"] = search.get("weakness")
    jsave(Path(a.out) / "manifest.json", man)
    print(json.dumps({k: man[k] for k in ("version", "splits", "counts", "blocked")}, ensure_ascii=False))
    if man["blocked"] or man["splits"]["train"]["rows"] < a.min_rows // 2:
        print("dataset blocked or too small: training must not run", file=sys.stderr)
        sys.exit(5)


def cmd_tool_schemas(a):
    import tempfile

    from wonba.app import App
    from wonba.evolution.lab import TOOL_SET
    t = Path(tempfile.mkdtemp())
    app = App(data_dir=t / "data", workspace=t / "ws")
    sch = [app.tools.get(n).schema() for n in TOOL_SET if app.tools.get(n) is not None]
    jsave(a.out, sch)
    print(f"{len(sch)} WONBA tools")


def cmd_plan(a):
    hw = jload(a.hardware) or hardware.detect()
    base = jload(a.base)
    p = base.get("params_b") or hardware.billions(a.model)
    plan = hardware.plan_training(p, hw, a.budget, a.tokens, a.method)
    plan["model"] = a.model
    jsave(a.out, plan)
    print(json.dumps(plan))
    if not plan.get("ok"):
        sys.exit(3)


def merged(paths: str) -> dict:
    """One evaluation from parts that ran on separate machines (suites side by side)."""
    out: dict = {}
    for p in [x for x in str(paths or "").split(",") if x.strip()]:
        part = jload(p.strip())
        if part:
            suites = {**out.get("suites", {}), **part.get("suites", {})}
            peak = max(out.get("peak_memory_gb") or 0, part.get("peak_memory_gb") or 0)
            out = {**out, **part, "suites": suites, "peak_memory_gb": peak}
    return out


def cmd_decide(a):
    b, c = merged(a.base_eval), merged(a.tuned_eval)
    if not b or not c:
        d = {"passed": False, "status": "failed", "reasons": ["evaluation missing: " + ", ".join(
            x for x, v in (("baseline", b), ("trained", c)) if not v)]}
    else:
        d = model_registry.decide(b, c, target=a.target.split(","), guards=a.guards.split(","))
    jsave(a.out, d)
    print(json.dumps({k: d.get(k) for k in ("status", "reasons", "target_combined")}, ensure_ascii=False))


def cmd_register(a):
    reg = model_registry.ModelRegistry(a.registry)
    base = jload(a.base)
    man, plan, hw, info = jload(a.manifest), jload(a.plan), jload(a.hardware), jload(a.train_info)
    dec, be, te, search = jload(a.decision), merged(a.base_eval), merged(a.tuned_eval), jload(a.search)
    b = reg.add_base(base.get("model") or a.model, base.get("revision", ""), license=base.get("license"),
                     params=base.get("params"), architectures=base.get("architectures"), url=base.get("url"))
    adapter = Path(a.adapter_dir) if a.adapter_dir else None
    files = model_registry.hash_dir(adapter) if adapter and adapter.exists() else {}
    status = dec.get("status") or "failed"
    if not files:
        status = "failed"
    summ = lambda e: {s: {k: v for k, v in x.items() if k != "items"} for s, x in (e.get("suites") or {}).items()}  # noqa: E731
    v = reg.add_version(b["id"], "adapter" if plan.get("method", "lora") in ("lora", "qlora") else "weights", a.task,
                        status=status, method=plan.get("method"),
                        dataset={"version": man.get("version"), "sources": [{k: s.get(k) for k in ("id", "revision", "license", "license_decision", "file")}
                                                                             for s in man.get("sources") or []],
                                 "splits": {k: {"rows": x.get("rows"), "sha256": x.get("sha256")} for k, x in (man.get("splits") or {}).items()},
                                 "counts": man.get("counts")},
                        config={k: info.get(k) for k in ("lr", "rank", "epochs_done", "examples_seen", "examples", "max_len", "accum",
                                                         "dtype", "low_memory", "device", "minutes", "stopped_early")} | {"plan": plan},
                        checkpoint={"location": f"github-artifact://{a.repo}/runs/{a.run_id}/{a.artifact}" if files else "",
                                    "artifact": a.artifact, "files": files, "bytes": sum(p.stat().st_size for p in adapter.rglob('*') if p.is_file()) if files else 0,
                                    "original_untouched": True},
                        evaluations={"baseline": summ(be), "candidate": summ(te), "comparison": dec.get("suites"),
                                     "target_combined": dec.get("target_combined")},
                        decision={"passed": dec.get("passed", False), "reasons": dec.get("reasons", [])},
                        training={"validation_loss_before": info.get("validation_loss_before"), "validation_loss_after": info.get("validation_loss_after"),
                                  "loss_log": info.get("loss_log", [])[-30:], "trainable_params": info.get("trainable_params"),
                                  "total_params": info.get("total_params")},
                        hardware=hw, run={"id": a.run_id, "url": f"https://github.com/{a.repo}/actions/runs/{a.run_id}"},
                        resources={"train_minutes": info.get("minutes"), "eval_peak_memory_gb": max(be.get("peak_memory_gb") or 0, te.get("peak_memory_gb") or 0),
                                   "eval_seconds": {"baseline": sum(x.get("seconds", 0) for x in (be.get("suites") or {}).values()),
                                                    "candidate": sum(x.get("seconds", 0) for x in (te.get("suites") or {}).values())}},
                        search={"weakness": search.get("weakness"), "counts": search.get("counts"),
                                "candidates": [{k: c.get(k) for k in ("id", "revision", "license", "decision", "reason", "downloads")}
                                               for c in search.get("candidates") or []][:30]})
    if status == "failed":
        reg.data.setdefault("incidents", []).append({"t": model_registry._now(), "kind": "training-failure", "version": v["id"],
                                                     "evidence": v["run"]["url"], "action": "nothing deployed; the previous version stays"})
    elif status == "rejected" and any(r.startswith("regression") for r in dec.get("reasons", [])):
        reg.data.setdefault("incidents", []).append({"t": model_registry._now(), "kind": "evaluation-regression", "version": v["id"],
                                                     "evidence": "; ".join(dec.get("reasons", [])), "action": "rejected: never deployed"})
    reg.save()
    jsave(a.record, v)
    print(json.dumps({"id": v["id"], "status": v["status"], "reasons": dec.get("reasons")}, ensure_ascii=False))


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("hardware"); s.add_argument("--path", default="."); s.add_argument("--out", required=True)  # noqa: E702
    s = sub.add_parser("base-info"); s.add_argument("--model", required=True); s.add_argument("--out", required=True)  # noqa: E702
    s = sub.add_parser("search"); s.add_argument("--weakness", default="tools"); s.add_argument("--limit", type=int, default=12); s.add_argument("--out", required=True)  # noqa: E702,E501
    s.add_argument("--lab-report", default="", help="the lab's latest measurement (evolution-latest.json) for --weakness auto")
    s = sub.add_parser("data")
    for k, d in (("--search", ""), ("--out", "data"), ("--cache", "/tmp/hf-data")):
        s.add_argument(k, default=d)
    for k, d in (("--train", 600), ("--val", 60), ("--test", 60), ("--min-rows", 300), ("--per-dataset", 3000), ("--max-datasets", 2)):
        s.add_argument(k, type=int, default=d)
    s = sub.add_parser("tool-schemas"); s.add_argument("--out", required=True)  # noqa: E702
    s = sub.add_parser("plan")
    for k, d in (("--model", ""), ("--hardware", ""), ("--base", ""), ("--method", "auto"), ("--out", "plan.json")):
        s.add_argument(k, default=d)
    s.add_argument("--budget", type=float, default=40)
    s.add_argument("--tokens", type=int, default=800)
    s = sub.add_parser("decide")
    for k, d in (("--base-eval", ""), ("--tuned-eval", ""), ("--target", "tools,heldout"), ("--guards", "reasoning,coding"), ("--out", "decision.json")):
        s.add_argument(k, default=d)
    s = sub.add_parser("register")
    for k in ("--registry", "--base", "--manifest", "--plan", "--hardware", "--train-info", "--adapter-dir", "--decision",
              "--base-eval", "--tuned-eval", "--search", "--run-id", "--artifact", "--record"):
        s.add_argument(k, default="")
    s.add_argument("--model", default="")
    s.add_argument("--task", default="tool-choice")
    s.add_argument("--repo", default="s11901963-spec/wonba")
    a = ap.parse_args(argv)
    {"hardware": cmd_hardware, "base-info": cmd_base_info, "search": cmd_search, "data": cmd_data, "tool-schemas": cmd_tool_schemas,
     "plan": cmd_plan, "decide": cmd_decide, "register": cmd_register}[a.cmd](a)


if __name__ == "__main__":
    main()
