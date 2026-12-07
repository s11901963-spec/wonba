"""The Evolution lab against the live WONBA server with a real model, the way the desktop app runs it:
measure production at one level on the frozen test split -> weaknesses -> candidate versions -> paired experiments
on the same test items -> reports. Nothing is promoted here: that needs the user's approval in the app.

  WONBA_E2E_EMAIL=... WONBA_E2E_PASSWORD=... python scripts/evolution_ci.py --level medium --out shots
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from wonba.app import App  # noqa: E402
from wonba.evolution.lab import SUITE_AR, SUITES  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--level", default="medium", choices=["max", "strong", "medium", "light", "fast"])
    ap.add_argument("--limit", type=int, default=0, help="items per suite (0 = the whole test split)")
    ap.add_argument("--candidates", type=int, default=3, help="experiments to run at most")
    ap.add_argument("--out", default="shots")
    ap.add_argument("--pace", type=float, default=3.0, help="seconds between model calls (keeps the shared server responsive)")
    ap.add_argument("--reuse-baseline", action="store_true",
                    help="compare candidates with today's baseline run instead of measuring production again (fewer calls)")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="wonba-evo-ci-"))
    (tmp / "data").mkdir()
    app = App(data_dir=tmp / "data", workspace=tmp / "ws")
    app.approvals.interactive = lambda req: (False, "once")      # nothing may be approved in CI
    app.settings.set("evolution.pace_seconds", args.pace)
    c = app.models.connect_cloud()
    print("cloud:", json.dumps({k: c.get(k) for k in ("ok", "server", "error")}, ensure_ascii=False), flush=True)
    if not c.get("ok"):
        sys.exit(2)
    if os.environ.get("WONBA_E2E_EMAIL"):
        li = app.models.cloud_login(os.environ["WONBA_E2E_EMAIL"], os.environ.get("WONBA_E2E_PASSWORD", ""))
        print("account:", json.dumps({k: li.get(k) for k in ("ok", "unlimited", "error")}, ensure_ascii=False), flush=True)
    lab = app.evolution
    prod = lab.production()
    cfg = json.loads(json.dumps(prod["config"]))
    cfg["model"] = {"provider": "", "level": args.level}
    lab._update_version(prod["id"], config=cfg, note=f"الإنتاج: مستوى {args.level} بالإعدادات الافتراضية")
    t0 = time.time()
    out = {"day": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "level": args.level, "limit": args.limit}

    run = lab.evaluate(prod["id"], list(SUITES), "test", args.limit)
    out["baseline"] = {"run": run["id"], "model": run["model"], "overall": run["overall"], "errors": run["errors"],
                       "suites": {s: x["score"] for s, x in run["suites"].items()},
                       "answered": {s: f"{x['n_valid']}/{x['n']}" for s, x in run["suites"].items()}, "stopped": run.get("stopped", "")}
    print("baseline:", json.dumps(out["baseline"], ensure_ascii=False), flush=True)
    if run.get("stopped"):
        print("stopped:", run["stopped"], flush=True)
    w = lab.weaknesses(run["id"])
    out["weakest"] = [{"suite": x["suite"], "score": x["score"], "weak_tags": x["weak_tags"],
                       "failures": [f["id"] + ": " + (f["note"] or f["error"])[:80] for f in x["failures"][:3]]} for x in w["weakest"][:3]]
    cands = lab.propose(run["id"])
    out["candidates"] = [{"id": v["id"], "kind": v["kind"], "note": v["note"],
                          "learned": (v["config"].get("prompt") or {}).get("agent", "")[:600] or (v["config"].get("prompt") or {}).get("screen", "")[:600]}
                         for v in cands]
    print("candidates:", json.dumps(out["candidates"], ensure_ascii=False), flush=True)
    out["experiments"] = []
    for v in cands[: args.candidates]:
        exp = lab.experiment(v["id"], list(SUITES), args.limit, baseline_run=run["id"] if args.reuse_baseline else "")
        cmp_ = exp["compare"]
        rec = {"candidate": v["id"], "kind": v["kind"], "note": v["note"], "verdict": cmp_["verdict"], "delta": cmp_["delta"],
               "p": cmp_["p"], "wins": cmp_["wins"], "losses": cmp_["losses"], "regressions": cmp_["regressions"],
               "excluded": cmp_.get("excluded", 0), "not_judged": cmp_.get("not_judged", []),
               "suites": {s: {k: x.get(k) for k in ("a", "b", "delta", "wins", "losses", "p", "n", "excluded", "valid")}
                          for s, x in cmp_["suites"].items()},
               "report": Path(exp["report"]).read_text(encoding="utf-8")}
        out["experiments"].append(rec)
        print("experiment:", json.dumps({k: rec[k] for k in ("candidate", "kind", "verdict", "delta", "p", "wins", "losses", "excluded")},
                                        ensure_ascii=False), flush=True)
        if lab.run(exp["runs"][1]).get("stopped"):
            print("stopped: the account's daily balance is used up", flush=True)
            break
    out["minutes"] = round((time.time() - t0) / 60, 1)
    out["calls"] = sum(lab.run(r["id"]).get("calls", 0) for r in lab.runs(100))

    od = Path(args.out)
    od.mkdir(parents=True, exist_ok=True)
    (od / "evolution-latest.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    hist_p = od / "evolution-history.json"
    hist = json.loads(hist_p.read_text(encoding="utf-8")) if hist_p.exists() else []
    hist.append({k: out[k] for k in ("day", "level", "limit", "minutes", "calls")} | {
        "baseline": out["baseline"]["overall"], "suites": out["baseline"]["suites"],
        "experiments": [{k: e[k] for k in ("candidate", "kind", "verdict", "delta", "p")} for e in out["experiments"]]})
    hist_p.write_text(json.dumps(hist[-60:], ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# WONBA EVOLUTION Ω — قياس حقيقي ({out['day']})", "",
             f"- المستوى: **{args.level}** · النموذج: {out['baseline']['model']} · مدة: {out['minutes']} دقيقة · طلبات: {out['calls']}",
             f"- الدرجة الإجمالية على قسم الاختبار: **{out['baseline']['overall']}/100** (أسئلة ما رد عليها الخادم: {out['baseline']['errors']}، "
             "مستبعدة من الدرجات)", "",
             "| القسم | الدرجة | أسئلة جاوب عليها |", "|---|---|---|"]
    lines += [f"| {SUITE_AR[s]} | {v} | {out['baseline']['answered'][s]} |" for s, v in out["baseline"]["suites"].items()]
    for e in out["experiments"]:
        lines += ["", "---", "", e["report"]]
    (od / "evolution-report.md").write_text("\n".join(lines), encoding="utf-8")
    shutil.copytree(app.settings.sub("evolution"), od / "evolution-lab", dirs_exist_ok=True)
    print(json.dumps({k: out[k] for k in ("level", "minutes", "calls")} | {"baseline": out["baseline"]["overall"]}, ensure_ascii=False))
    app.close()


if __name__ == "__main__":
    main()
