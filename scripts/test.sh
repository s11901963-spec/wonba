#!/usr/bin/env bash
# compileall + full test suite. Exit code = test result.
set -u
cd "$(dirname "$0")/.."
python3 -m compileall -q wonba tests || exit 1
if python3 -c "import pytest" 2>/dev/null; then
  python3 -m pytest -q tests "$@"
else
  python3 -m unittest discover -s tests -v
fi
