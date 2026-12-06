# PyInstaller spec: a one-folder "WONBA" app holding the engine and every data file it reads.
# Build from the repository root:  pyinstaller --noconfirm packaging/wonba.spec
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.dirname(SPECPATH)
sys.path.insert(0, ROOT)
ICON = os.path.join(SPECPATH, "assets", "wonba.ico" if sys.platform == "win32" else "wonba.png")

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[ROOT],
    datas=collect_data_files("wonba", include_py_files=False),
    hiddenimports=collect_submodules("wonba"),
    excludes=["tkinter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="WONBA", console=True, icon=ICON)
coll = COLLECT(exe, a.binaries, a.datas, name="WONBA")
