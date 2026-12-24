"""Takes out of the libraries what NEXORA never uses: their own tests, and files that only builders need."""

import shutil
import sys
from pathlib import Path

root, saved = Path(sys.argv[1]), 0
for folder in [f for f in root.rglob("*") if f.is_dir() and f.name in ("tests", "testing_data", "__pycache__") and f.exists()]:
    if folder.exists() and "nexora" not in folder.parts:
        saved += sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
        shutil.rmtree(folder)
for f in list(root.rglob("*")):
    if f.is_file() and f.suffix in (".pyi", ".pyx", ".pxd", ".c", ".h", ".a", ".lib", ".hpp", ".cpp"):
        saved += f.stat().st_size
        f.unlink()
print(f"left out {saved / 1e6:.0f} MB")
