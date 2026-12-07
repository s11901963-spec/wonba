# PyInstaller spec: a one-folder "WONBA" app holding the engine and every data file it reads.
# Build from the repository root:  pyinstaller --noconfirm packaging/wonba.spec
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.dirname(SPECPATH)
sys.path.insert(0, ROOT)
ICON = os.path.join(SPECPATH, "assets", "wonba.ico" if sys.platform == "win32" else "wonba.png")


def version_resource():
    """Windows file properties for WONBA.exe (publisher, product, version): an exe with none of them looks
    anonymous to people and to reputation systems. Version = the release tag, else the app's own version."""
    if sys.platform != "win32":
        return None
    import re
    import tempfile
    version = os.environ.get("WONBA_VERSION") or os.environ.get("VERSION") or ""
    if not version:
        from wonba import __version__ as version
    nums = tuple((list(int(n) for n in re.findall(r"\d+", version)[:4]) + [0, 0, 0, 0])[:4])
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'WONBA'),
      StringStruct('FileDescription', 'WONBA desktop assistant'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('InternalName', 'WONBA'),
      StringStruct('LegalCopyright', 'Copyright (C) 2026 WONBA'),
      StringStruct('OriginalFilename', 'WONBA.exe'),
      StringStruct('ProductName', 'WONBA'),
      StringStruct('ProductVersion', '{version}'),
      StringStruct('Comments', 'https://s11901963-spec.github.io/wonba/')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)"""
    path = os.path.join(tempfile.gettempdir(), "wonba_version_info.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[ROOT],
    datas=collect_data_files("wonba", include_py_files=False),
    hiddenimports=collect_submodules("wonba"),
    excludes=["tkinter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
# a visible console window (the engine's log) and standard user rights: never asks for administrator rights
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="WONBA", console=True, icon=ICON,
          version=version_resource(), uac_admin=False, uac_uiaccess=False)
coll = COLLECT(exe, a.binaries, a.datas, name="WONBA")
