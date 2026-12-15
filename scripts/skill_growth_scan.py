"""Need-driven automatic growth: look at REAL unmet need already recorded by this bridge -- the status files every
/api/skills/request run writes to shots/skills/requests/*.json (see skill_acquire_ci.py) -- and retry, a bounded
number per run, only the ones that are a real recorded failure to find or install a skill. No fixed quota of
skills to add per run and no invented demand signal: zero retries (and zero new skills) is the normal, healthy
outcome of a run when nothing in the backlog looks retriable. This deliberately reuses the one real signal this
bridge already has rather than inventing a second one -- see docs/systems/web-skills-bridge.md for why.

Usage: python scripts/skill_growth_scan.py <run_url> <out.json>
Must run inside a git checkout of this repository with 'origin' configured and push rights (the backlog is read
from the real "shots" branch; promoted skills are written to the real "main" branch, exactly like
skill_acquire_ci.py + skill_promote.py do for a single request).
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skill_acquire_ci import run as acquire_run  # noqa: E402
from skill_promote import promote  # noqa: E402

# A request whose recorded outcome was one of these genuinely found no usable skill -- the real, already-existing
# signal of unmet need. "already_covered" and "no_known_capability" are NOT unmet need (nothing was missing, or
# the words matched no known capability at all); "acquired" that was not promoted is handled by skill_promote.py's
# own conflict/retry logic already and is left alone here, not re-attempted as a fresh acquisition.
RETRIABLE_STATUS = {"no_candidate", "no_installable_candidate", "failed", "error"}
MAX_PER_RUN = 8   # a bounded number per run, as asked: real GitHub Actions minutes and the GitHub API are not free


def _sh(*args: str, check: bool = True, input_text: str | None = None):
    return subprocess.run(args, check=check, capture_output=True, text=True, input=input_text)


def backlog() -> list[dict]:
    """Every real request record on the shots branch, read without switching this checkout off whatever branch it
    is already on (no git checkout here: git show reads a blob straight out of the fetched ref)."""
    r = _sh("git", "fetch", "-q", "origin", "shots", check=False)
    if r.returncode != 0:
        return []   # no shots branch yet (e.g. a brand-new repository): an empty, honestly-reported backlog
    names = _sh("git", "ls-tree", "-r", "--name-only", "FETCH_HEAD", "--", "skills/requests").stdout.splitlines()
    out = []
    for n in names:
        if not n.endswith(".json"):
            continue
        shown = _sh("git", "show", f"FETCH_HEAD:{n}", check=False)
        if shown.returncode != 0:
            continue
        try:
            d = json.loads(shown.stdout)
        except ValueError:
            continue
        d["_path"] = n
        out.append(d)
    return out


def main() -> int:
    run_url = sys.argv[1] if len(sys.argv) > 1 else ""
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("run/growth-scan.json")

    items = backlog()
    candidates = [d for d in items if d.get("status") in RETRIABLE_STATUS and not d.get("growth_retried")
                  and d.get("request") and d.get("request_id")]
    todo = candidates[:MAX_PER_RUN]

    results, updated = [], []
    for d in todo:
        req, rid = d["request"], d["request_id"]
        try:
            res = acquire_run(req, rid, run_url)
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "status": "error", "error": f"{type(e).__name__}: {e}", "promote": False}
        promo = promote(res)
        res.update(promo)
        results.append({"request_id": rid, "request": req, "previous_status": d.get("status"),
                         "new_status": res.get("status"), "promoted": bool(res.get("promoted")),
                         "promoted_as": res.get("builtin_path", ""), "error": res.get("error", "")})
        d["growth_retried"] = True
        d["growth_retry_outcome"] = {"status": res.get("status"), "promoted": bool(res.get("promoted")),
                                      "builtin_path": res.get("builtin_path", ""), "error": res.get("error", ""),
                                      "at": time.time(), "run_url": run_url}
        updated.append(d)

    log = {
        "run_url": run_url, "finished": time.time(),
        "backlog_scanned": len(items),
        "unmet_need_found": len(candidates),       # the real, honest count -- often 0, which is a healthy outcome
        "retried_this_run": len(todo),
        "promoted_this_run": sum(1 for r in results if r["promoted"]),
        "results": results,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")

    # the updated originals (growth_retried: true, so a dead end is not retried forever): written next to the log
    # for the workflow step to commit back to the shots branch, under their original file names.
    upd_dir = out_path.parent / "updated-requests"
    upd_dir.mkdir(parents=True, exist_ok=True)
    for d in updated:
        name = Path(d.pop("_path")).name
        (upd_dir / name).write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(log, ensure_ascii=False)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
