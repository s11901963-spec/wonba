"""Environment self-check shared by `wonba doctor` and the UI."""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys


def doctor(app, check_llm: bool = True) -> dict:
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})

    add("python", sys.version_info >= (3, 10), sys.version.split()[0])
    caps = app.caps.to_dict()
    add("platform", True, f"{caps['platform']} pty={caps['pty']} spawn={caps['can_spawn']} display={caps['display']}")
    add("not_admin", not caps["admin"] or os.environ.get("WONBA_ALLOW_ADMIN") == "1",
        "running elevated!" if caps["admin"] else "standard user")
    try:
        probe = app.data_dir / ".probe"
        probe.write_text("ok")
        probe.unlink()
        add("data_dir_writable", True, app.data_dir)
    except Exception as e:  # noqa: BLE001
        add("data_dir_writable", False, e)
    add("workspace", app.workspace.exists(), app.workspace)
    add("offline_mode", True, "on" if app.offline else "off")
    for name, ok in app.status()["modules"].items():
        add(f"module:{name}", ok, app.module_errors.get(name, "loaded" if ok else "not loaded"))
    add("tools_registered", len(app.tools.names()) > 0, len(app.tools.names()))
    v = app.audit.verify()
    add("audit_chain", v.get("ok"), f"{v.get('count')} records" + (f" - {v.get('error')}" if not v.get("ok") else ""))
    for mod in ("psutil", "PIL", "pyautogui", "pywinauto", "winpty", "playwright", "dulwich", "openpyxl"):
        add(f"py:{mod}", importlib.util.find_spec(mod) is not None, "installed" if importlib.util.find_spec(mod) else "missing (optional)")
    tc = getattr(app, "toolchain", None)
    found = None
    if tc is not None:
        try:
            found = tc.detect()
        except Exception:  # noqa: BLE001
            found = None
    if found:
        for name, info in found.items():
            add(f"tool:{name}", info.get("installed"), info.get("version") or info.get("path") or "missing")
    else:
        for t in ("python3", "node", "npm", "git", "pwsh", "winget"):
            add(f"tool:{t}", shutil.which(t) is not None, shutil.which(t) or "missing")
    llm = {"configured": app.settings.get("llm.base_url"), "model": app.settings.get("llm.model")}
    if check_llm and app.llm is not None:
        try:
            h = app.llm.health()
            llm["health"] = h
            add("local_model", bool(h.get("ok")), h.get("provider", "") or h.get("error", ""))
        except Exception as e:  # noqa: BLE001
            add("local_model", False, f"{type(e).__name__}: {e}")
    elif app.llm is None:
        add("local_model", False, app.module_errors.get("llm", "client not loaded"))
    return {"ok": all(c["ok"] for c in checks if c["name"] in ("python", "data_dir_writable", "audit_chain")),
            "checks": checks, "llm": llm}
