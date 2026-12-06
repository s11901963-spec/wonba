#!/usr/bin/env bash
# Fetch the reviewed repositories listed in third_party/repos.json (needs internet).
# Usage: scripts/fetch_third_party.sh [dest]   ONLY=llama.cpp,ollama scripts/fetch_third_party.sh
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:-third_party/src}"
mkdir -p "$DEST"
python3 - "$DEST" <<'PY'
import json, os, subprocess, sys
dest = sys.argv[1]
only = [x for x in os.environ.get("ONLY", "").split(",") if x]
for r in json.load(open("third_party/repos.json", encoding="utf-8"))["repos"]:
    if only and r["name"] not in only:
        continue
    target = os.path.join(dest, r["name"])
    if os.path.exists(target):
        print("exists  ", r["name"]); continue
    how = r.get("fetch", "git")
    print(f"fetch   {r['name']:<18} {r['license']:<14} {r['decision']}")
    if how == "git":
        subprocess.run(["git", "clone", "--depth", "1", r["url"], target], check=False)
    elif how.startswith("pip:"):
        subprocess.run([sys.executable, "-m", "pip", "download", "--no-deps", "--no-binary", ":all:", how[4:], "-d", target], check=False)
PY
