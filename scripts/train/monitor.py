"""Model monitoring (System 5): reads the model pipeline's own records (no new state) and writes one report.

  availability         the server's five levels, from the daily levels check (levels-history.json)
  training failures    versions in the registry with status "failed", or a model-pipeline run whose "register" job
                       did not complete (read from the GitHub Actions API)
  evaluation regressions  versions with status "rejected" because of a regression (model_registry.decide's reasons)
  checkpoint integrity sha256 re-check of every registered adapter against its recorded hashes (needs the artifact
                       downloaded first; this script checks what it was given and reports a version it could not
                       check as "not checked this run", never as broken)
  incidents            every problem above, with its evidence and the safe action already taken (nothing is deployed
                       automatically; a rejected or failed version simply never reaches "active")

  python scripts/train/monitor.py --registry models/registry.json --levels levels-history.json \
      --runs runs.json --checkpoints checkpoints.json --out models/monitor.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wonba.evolution import model_registry as MR  # noqa: E402


def jload(p):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p and p.exists() and p.stat().st_size else {}


def check_availability(levels_history: list) -> dict:
    last = levels_history[-1] if levels_history else {}
    down = [t for t, x in (last.get("levels") or {}).items() if not x.get("working")]
    return {"day": last.get("day"), "levels": last.get("levels"), "down": down,
            "ok": bool(last) and not down}


def check_training_failures(reg: dict, runs: list) -> list:
    incidents = []
    for v in reg.get("versions") or []:
        if v.get("status") == "failed":
            incidents.append({"kind": "training-failure", "version": v["id"], "evidence": (v.get("run") or {}).get("url", ""),
                              "action": "nothing deployed; the previous version stays active"})
    for r in runs:
        if r.get("conclusion") not in (None, "success") and r.get("conclusion") is not None:
            incidents.append({"kind": "pipeline-run-failure", "run": r.get("id"), "evidence": r.get("html_url", ""),
                              "conclusion": r.get("conclusion"), "action": "nothing registered from this run"})
    return incidents


def check_regressions(reg: dict) -> list:
    out = []
    for v in reg.get("versions") or []:
        reasons = (v.get("decision") or {}).get("reasons") or []
        if v.get("status") == "rejected" and any(r.startswith("regression") for r in reasons):
            out.append({"kind": "evaluation-regression", "version": v["id"], "evidence": "; ".join(reasons),
                       "action": "rejected: never approved or deployed"})
    return out


def check_integrity(reg: dict, checkpoints_dir: str) -> list:
    """Re-hashes every registered checkpoint found under checkpoints_dir/<version-id>/ against its recorded hashes."""
    out, base = [], Path(checkpoints_dir) if checkpoints_dir else None
    for v in reg.get("versions") or []:
        want = (v.get("checkpoint") or {}).get("files") or {}
        if not want:
            continue
        folder = base / v["id"] if base else None
        if folder is None or not folder.exists():
            out.append({"version": v["id"], "checked": False, "note": "checkpoint not downloaded for this run"})
            continue
        got = MR.hash_dir(folder)
        bad = [k for k in want if got.get(k) != want[k]]
        out.append({"version": v["id"], "checked": True, "ok": not bad, "mismatched": bad})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default="")
    ap.add_argument("--levels", default="")
    ap.add_argument("--runs", default="", help="JSON list of recent model-pipeline workflow runs (id, conclusion, html_url)")
    ap.add_argument("--checkpoints", default="", help="folder with downloaded checkpoints, one subfolder per version id")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    reg = jload(a.registry)
    levels = jload(a.levels) if a.levels else []
    runs = jload(a.runs) if a.runs else []
    avail = check_availability(levels if isinstance(levels, list) else [])
    failures = check_training_failures(reg, runs if isinstance(runs, list) else [])
    regressions = check_regressions(reg)
    integrity = check_integrity(reg, a.checkpoints)
    broken = [c for c in integrity if c.get("checked") and not c.get("ok")]
    incidents = failures + regressions + [{"kind": "checkpoint-integrity", "version": c["version"],
                                           "evidence": "sha256 mismatch: " + ", ".join(c["mismatched"]),
                                           "action": "marked unusable; the previous approved version stays"} for c in broken]
    if not avail["ok"]:
        incidents.append({"kind": "availability", "evidence": f"level(s) not answering: {', '.join(avail['down'])} on {avail['day']}",
                          "action": "reported; no automatic switch without the owner"})
    out = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "availability": avail, "training_failures": failures,
           "evaluation_regressions": regressions, "checkpoint_integrity": integrity, "incidents": incidents,
           "ok": not incidents}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"incidents": len(incidents), "ok": out["ok"]}))


if __name__ == "__main__":
    main()
