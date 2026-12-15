"""Promote an ACTIVE acquired skill (a result dict from scripts/skill_acquire_ci.py's run(), already on disk at
data["skill_dir"]) to wonba/skills/builtin/<name>/ on the real origin/main -- a real git commit, under the
wonba-bot identity, never a force push. Shared by .github/workflows/skill-acquire.yml (one request at a time) and
.github/workflows/skill-growth-daily.yml (several, in one scan run), so both run the exact same promotion logic
instead of two copies of it. See docs/systems/web-skills-bridge.md, sections 0 and 2, for why this step exists and
what approved=True upstream of it does and does not mean.

Usage as a script: python scripts/skill_promote.py <status.json>   (reads data["promote"]/["skill_name"]/
["skill_dir"], merges the outcome back into the same file).
Usage as a module: from skill_promote import promote; promote(result_dict) -> outcome_dict (does not touch the
file; the caller decides what to do with the merged result).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def _sh(*args: str, check: bool = True):
    return subprocess.run(args, check=check, capture_output=True, text=True)


def promote(data: dict) -> dict:
    """Never promotes anything the real pipeline did not itself mark ACTIVE (data["promote"] must be True, set only
    by skill_acquire_ci.run() after pipeline.acquire() verified format+context+functional). Returns one of:
    {"promoted": False, "reason": ...}            -- not asked to promote this one (promote was false)
    {"promoted": False, "conflict": True, "error": ...}  -- a builtin skill with this name already exists on main
    {"promoted": False, "error": ...}              -- could not push after retrying (a real, reported failure)
    {"promoted": True, "builtin_path": ..., "builtin_commit": ...}  -- really committed and pushed to main
    Must run inside a git checkout with 'origin' configured and push rights (true in both workflows above,
    `permissions: contents: write`)."""
    if not data.get("promote"):
        return {"promoted": False, "reason": f"promote={data.get('promote')!r}, status={data.get('status')!r}"}

    name, src = data["skill_name"], Path(data["skill_dir"])
    dst_rel = f"wonba/skills/builtin/{name}"
    _sh("git", "config", "user.name", "wonba-bot")
    _sh("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")

    for _attempt in range(5):
        _sh("git", "fetch", "-q", "origin", "main")
        _sh("git", "checkout", "-q", "-B", "main", "origin/main")
        dst = Path(dst_rel)
        if dst.exists():
            # someone else (a parallel run, another agent, or a human) already added a builtin skill with this
            # exact name: never overwrite another skill's files -- a path we do not own stays untouched.
            return {"promoted": False, "conflict": True, "error": f"{dst_rel} already exists on main; left untouched"}
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst)
        _sh("git", "add", dst_rel)
        msg = f"Add skill '{name}' (acquired automatically via the web-skills bridge, run {os.environ.get('GITHUB_RUN_ID', '')})"
        _sh("git", "commit", "-q", "-m", msg)
        push = _sh("git", "push", "-q", "origin", "main", check=False)
        if push.returncode == 0:
            sha = _sh("git", "rev-parse", "HEAD").stdout.strip()
            return {"promoted": True, "builtin_path": dst_rel, "builtin_commit": sha}
        # a non-fast-forward push: another run pushed to main meanwhile. This is the "pull --rebase, retry" case,
        # not a real conflict (almost certainly a different file) -- undo only our own commit and retry against
        # the new tip; `src` (outside this git checkout) is untouched, so a retry costs nothing.
        _sh("git", "reset", "-q", "--hard", "HEAD~1")
        time.sleep(3)
    return {"promoted": False, "error": "could not push to main after 5 attempts (kept losing the race); not retried further"}


def main() -> int:
    status_path = Path(sys.argv[1])
    if not status_path.exists():
        print("no status file (the previous step did not reach the point of writing one); nothing to promote")
        return 0
    data = json.loads(status_path.read_text(encoding="utf-8"))
    result = promote(data)
    data.update(result)
    status_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
