"""Self-update from WONBA's GitHub releases: check, download the package for this machine, verify it against the
release's SHA256SUMS.txt, then install it (Windows: the installer runs silently after the app closes and starts the
new version; Linux AppImage: the file is replaced in place). Every download asks for approval first."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import __version__

REPO = "s11901963-spec/wonba"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
WINDOWS_ASSET = "WONBA-Windows-x64-Setup.exe"
APPIMAGE_ASSET = "WONBA-Linux-x86_64.AppImage"
# the installer shows its progress window during an update (nothing installs out of sight)
SILENT = ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER"]


class UpdateError(Exception):
    pass


def parse_version(v: str) -> tuple:
    nums = re.findall(r"\d+", str(v or "").split("-")[0])
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def install_kind() -> str:
    """How this copy was installed: 'windows-installer' | 'appimage' | 'source' (no self-update)."""
    if not getattr(sys, "frozen", False):
        return "source"
    if os.name == "nt":
        return "windows-installer"
    if os.environ.get("APPIMAGE"):
        return "appimage"
    return "source"


def asset_for(kind: str) -> str:
    return {"windows-installer": WINDOWS_ASSET, "appimage": APPIMAGE_ASSET}.get(kind, "")


def _get(url: str, timeout: float = 20, raw: bool = False):
    headers = {"User-Agent": "WONBA-update", "Accept": "application/octet-stream" if raw else "application/vnd.github+json"}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
    except Exception as e:  # noqa: BLE001
        raise UpdateError(f"cannot reach {url.split('?')[0]}: {e}") from e
    return data if raw else json.loads(data.decode("utf-8"))


class Updater:
    def __init__(self, app, api: str = LATEST_API, current: str = __version__, kind: str | None = None):
        self.app, self.api, self.current = app, api, current
        self.kind = kind or install_kind()
        self._cache: tuple[float, dict] = (0.0, {})
        self.state = {"state": "idle", "error": "", "progress": 0}

    # ------------------------------------------------------------------ check
    def check(self, force: bool = False) -> dict:
        ts, cached = self._cache
        if cached and not force and time.time() - ts < 6 * 3600:
            return cached
        if getattr(self.app, "offline", False):
            return {"ok": False, "current": self.current, "error": "offline"}
        rel = _get(self.api)
        latest = str(rel.get("tag_name") or "").lstrip("v")
        name = asset_for(self.kind)
        asset = next((a for a in rel.get("assets") or [] if a.get("name") == name), None)
        sums = next((a for a in rel.get("assets") or [] if a.get("name") == "SHA256SUMS.txt"), None)
        out = {"ok": True, "current": self.current, "latest": latest,
               "newer": parse_version(latest) > parse_version(self.current), "kind": self.kind,
               "can_apply": bool(asset and sums), "page": rel.get("html_url", ""),
               "asset": {"name": asset["name"], "size": asset.get("size", 0), "url": asset["browser_download_url"]} if asset else None,
               "sums_url": sums["browser_download_url"] if sums else ""}
        self._cache = (time.time(), out)
        return out

    # ------------------------------------------------------------------ download + verify
    def download(self, info: dict, task_id: str = "") -> Path:
        if not (info.get("newer") and info.get("can_apply")):
            raise UpdateError("no update to install for this copy")
        a = info["asset"]
        self.app.guard("app_update", _assessment(), f"تحديث WONBA إلى {info['latest']} ({a['size'] // 2**20} MB)",
                       {"url": a["url"]}, task_id)
        sums = _get(info["sums_url"], raw=True).decode("utf-8", "replace")
        want = next((ln.split()[0].lower() for ln in sums.splitlines() if ln.strip().endswith(a["name"])), "")
        if not re.fullmatch(r"[0-9a-f]{64}", want):
            raise UpdateError("the release has no checksum for " + a["name"])
        folder = Path(self.app.data_dir) / "updates"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"{info['latest']}-{a['name']}"
        h, done = hashlib.sha256(), 0
        tmp = dest.with_suffix(dest.suffix + ".part")
        req = urllib.request.Request(a["url"], headers={"User-Agent": "WONBA-update"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    self.state["progress"] = int(done * 100 / max(1, a["size"]))
        except Exception as e:  # noqa: BLE001
            tmp.unlink(missing_ok=True)
            raise UpdateError(f"download failed: {e}") from e
        if h.hexdigest() != want:
            tmp.unlink(missing_ok=True)
            raise UpdateError("the downloaded file does not match the release checksum")
        os.replace(tmp, dest)
        return dest

    # ------------------------------------------------------------------ install
    def windows_command(self, setup: Path) -> str:
        """Runs after this app has closed: wait, install silently over this copy, start the new version."""
        exe = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "WONBA" / "WONBA.exe"
        return (f'timeout /t 3 /nobreak >nul & "{setup}" {" ".join(SILENT)} & start "" "{exe}"')

    def apply(self, task_id: str = "") -> dict:
        info = self.check(force=True)
        self.state.update(state="downloading", error="", progress=0)
        try:
            path = self.download(info, task_id)
            if self.kind == "windows-installer":
                flags = 0x00000008 | 0x00000200          # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                subprocess.Popen(["cmd", "/c", self.windows_command(path)], creationflags=flags, close_fds=True)
                self.state.update(state="restarting")
                return {"ok": True, "version": info["latest"], "restart": True}
            if self.kind == "appimage":
                target = Path(os.environ["APPIMAGE"])
                os.chmod(path, 0o755)
                os.replace(path, target)
                self.state.update(state="done")
                return {"ok": True, "version": info["latest"], "restart": False,
                        "message": "close WONBA and open it again to use the new version"}
            raise UpdateError("this copy cannot update itself")
        except Exception as e:  # noqa: BLE001
            self.state.update(state="failed", error=str(e)[:300])
            return {"ok": False, "error": str(e)[:300]}


def _assessment():
    from .core.risk import Assessment
    return Assessment({"download", "install"}, ["downloads and installs the new WONBA version from its GitHub release"])
