"""Settings, paths and platform detection."""
from __future__ import annotations

import copy
import json
import os
import platform as _pf
import shutil
import sys
import threading
from dataclasses import dataclass, asdict
from pathlib import Path

# Categories that always need a separate, per-action approval (cannot be relaxed).
MANDATORY_ALWAYS = {
    "delete", "install", "download", "network_send", "publish", "system_change",
    "privileged", "persistence", "destructive", "obfuscated", "service_control", "purchase",
}
# Categories that are always refused.
ALWAYS_BLOCK = {"credential", "wonba_state"}

DEFAULT_SETTINGS = {
    "pm": {"max_attempts": 3, "stuck_minutes": 15},
    "integrations": {"mcp_servers": {}},
    "llm": {
        "base_url": "http://127.0.0.1:11434/v1",   # Ollama default; llama-server: http://127.0.0.1:8080/v1
        "model": "",
        "api_key": "",                             # needed by OnDevice LLM (iPad) local API
        "temperature": 0.2,
        "max_tokens": 1200,
        "timeout": 600,
        "context_chars": 28000,
        "native_tools": True,
    },
    "approval": {
        "read": "auto", "write": "auto", "write_outside": "ask", "execute": "ask",
        "install_project": "ask", "network": "ask", "ui_control": "ask", "process_control": "ask",
        "delete": "always", "install": "always", "download": "always", "network_send": "always",
        "publish": "always", "system_change": "always", "privileged": "always",
        "persistence": "always", "destructive": "always", "obfuscated": "always",
        "service_control": "always", "security_tamper": "block", "credential": "block",
        "wonba_state": "block",
        "save_file": "always",          # AI File Operator: every save to the user's folders asks, with a preview
        "purchase": "always",           # buying or paying anything (screen control included)
        "dataset_use": "always",        # using a dataset to train a model (Evolution lab)
    },
    # visual computer control: assist (every step waits) | supervised (ordinary steps run, sensitive ones ask)
    # | autonomous (an approved workflow runs on its own; per-action approvals for sensitive steps never go away)
    "computer": {"mode": "supervised", "max_steps": 40, "vision": "auto", "step_delay": 0.6},
    "approval_timeout": 900,
    "ui": {"host": "127.0.0.1", "port": 8765, "open_browser": True},
    # a long task ("work on it for 8 hours", "طول الليل") runs on a time budget instead of the step limit
    "agent": {"max_steps": 40, "require_verification": True, "tool_output_chars": 6000,
              "long_hours": 8, "max_hours": 72, "long_max_steps": 5000},
    "sandbox": {"level": "restricted", "memory_mb": 4096, "cpu_seconds": 1800, "file_mb": 2048},
    "terminal": {"cols": 120, "rows": 32, "default_timeout": 900},
    "hotkey": "ctrl+alt+shift+x",
    # the WONBA server: the app uses the same API as the website (the server holds the model keys, never the app)
    "cloud": {"server": "", "auto": True,
              "discovery": ["https://raw.githubusercontent.com/s11901963-spec/wonba/main/site/server.json",
                            "https://s11901963-spec.github.io/wonba/server.json"]},
    "allow_admin": False,
}


def detect_platform() -> str:
    forced = os.environ.get("WONBA_PLATFORM", "").strip().lower()
    if forced in {"windows", "linux", "macos", "ios"}:
        return forced
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "ios":
        return "ios"
    if sys.platform == "darwin":
        if _pf.machine().startswith(("iPad", "iPhone")):
            return "ios"
        return "macos"
    return "linux"


PLATFORM = detect_platform()


def is_admin() -> bool:
    try:
        if PLATFORM == "windows":
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return hasattr(os, "geteuid") and os.geteuid() == 0
    except Exception:
        return False


@dataclass
class Capabilities:
    platform: str
    can_spawn: bool
    pty: str            # "posix" | "conpty" | "none"
    display: bool
    admin: bool
    python: str

    def to_dict(self):
        return asdict(self)


def detect_capabilities() -> Capabilities:
    plat = PLATFORM
    can_spawn = True
    if plat == "ios":
        # a-Shell routes subprocess to its built-in commands; embedded hosts may not.
        can_spawn = os.environ.get("WONBA_IOS_SPAWN", "auto") != "0" and shutil.which("python3") is not None
    pty_kind = "none"
    if plat in {"linux", "macos"}:
        try:
            import pty  # noqa: F401
            pty_kind = "posix"
        except Exception:
            pass
    elif plat == "windows":
        try:
            import winpty  # noqa: F401
            pty_kind = "conpty"
        except Exception:
            pass
    display = plat == "windows" or plat == "macos" or bool(os.environ.get("DISPLAY"))
    return Capabilities(plat, can_spawn, pty_kind, display, is_admin(), sys.version.split()[0])


def default_data_dir() -> Path:
    if os.environ.get("WONBA_HOME"):
        return Path(os.environ["WONBA_HOME"]).expanduser()
    if PLATFORM == "windows":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "WONBA"
    if PLATFORM == "ios":
        return Path.home() / "Documents" / "WONBA" / ".wonba"
    return Path.home() / ".local" / "share" / "wonba"


def default_workspace() -> Path:
    if os.environ.get("WONBA_WORKSPACE"):
        return Path(os.environ["WONBA_WORKSPACE"]).expanduser()
    if PLATFORM == "ios":
        return Path.home() / "Documents" / "WONBA"
    return Path.home() / "WONBA_Workspace"


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def clamp_policy(policy: dict) -> dict:
    """Enforce the non-negotiable approval rules from the spec."""
    fixed = dict(policy)
    for cat in MANDATORY_ALWAYS:
        if fixed.get(cat) not in ("always", "block"):
            fixed[cat] = "always"
    for cat in ALWAYS_BLOCK:
        fixed[cat] = "block"
    if fixed.get("security_tamper") not in ("always", "block"):
        fixed["security_tamper"] = "block"
    for cat, mode in list(fixed.items()):
        if mode not in ("auto", "ask", "always", "block"):
            fixed[cat] = "ask"
    return fixed


class Settings:
    def __init__(self, data_dir: Path | None = None, workspace: Path | None = None):
        self.data_dir = Path(data_dir or default_data_dir())
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "config.json"
        self._lock = threading.Lock()
        stored = {}
        if self.path.exists():
            try:
                stored = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                stored = {}
        self.data = _merge(DEFAULT_SETTINGS, stored)
        self.data["approval"] = clamp_policy(self.data["approval"])
        ws = workspace or stored.get("workspace") or default_workspace()
        self.workspace = Path(ws).expanduser().resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.data["workspace"] = str(self.workspace)

    def get(self, dotted: str, default=None):
        cur = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, dotted: str, value):
        with self._lock:
            parts = dotted.split(".")
            cur = self.data
            for p in parts[:-1]:
                cur = cur.setdefault(p, {})
            cur[parts[-1]] = value
            self.data["approval"] = clamp_policy(self.data["approval"])
            self.save()

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def sub(self, name: str) -> Path:
        p = self.data_dir / name
        p.mkdir(parents=True, exist_ok=True)
        return p
