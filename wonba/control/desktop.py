"""Screen, mouse, keyboard, windows, UI Automation and OCR. Every action is real input to the real desktop."""
from __future__ import annotations

import asyncio
import importlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from ..agent.tools import Tool
from ..core.risk import Assessment, analyze_command

TERMINAL_PROCS = {"cmd", "powershell", "pwsh", "windowsterminal", "wt", "conhost", "openconsole", "bash", "wsl",
                  "mintty", "alacritty", "gnome-terminal-server", "konsole", "xterm", "terminal", "iterm2",
                  "wezterm-gui", "kitty", "xfce4-terminal", "tilix", "terminator", "ssh", "putty", "git-bash"}
CREDENTIAL_PROCS = {"consent", "credentialuibroker", "logonui", "lockapp", "keepass", "keepassxc", "1password",
                    "bitwarden", "lastpass", "dashlane", "pinentry", "polkit-gnome-authentication-agent-1",
                    "securityagent", "ssh-askpass"}
CREDENTIAL_TITLE = re.compile(r"(?i)(password|passcode|passphrase|credential|windows security|sign[ -]?in|log[ -]?in|"
                              r"\b2fa\b|\botp\b|\bpin\b|كلمة المرور|كلمة السر|تسجيل الدخول|أمان windows|رمز التحقق)")
_AR_DIAC = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")


def norm_text(s: str) -> str:
    s = _AR_DIAC.sub("", s or "")
    s = re.sub("[إأآٱ]", "ا", s).replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", s).strip().lower()


def classify_foreground(proc_name: str | None, title: str | None) -> str:
    """'credential' | 'terminal' | 'normal' | 'unknown'"""
    if not proc_name and not title:
        return "unknown"
    base = re.sub(r"\.exe$", "", (proc_name or "").lower())
    if base in CREDENTIAL_PROCS or CREDENTIAL_TITLE.search(title or ""):
        return "credential"
    if base in TERMINAL_PROCS:
        return "terminal"
    return "normal"


WINDOW_ACTIONS = ("minimize", "maximize", "restore", "move", "resize", "close")


class DesktopError(Exception):
    pass


class DesktopController:
    def __init__(self, app):
        self.app = app
        self._pg_mod = None
        self._refs: dict[int, object] = {}
        self._dpi_done = False
        self._lock = threading.RLock()
        self._tess_langs = None
        self._unmapped: dict[int, str] = {}      # X11 windows we minimized without a window manager
        self._saved_rect: dict[int, list] = {}   # X11 pre-maximize geometry without a window manager

    # ------------------------------------------------------------------ backends
    def _dpi(self):
        if os.name == "nt" and not self._dpi_done:
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass
            self._dpi_done = True

    def _pg(self):
        if self._pg_mod is None:
            if os.name != "nt" and sys.platform != "darwin" and not os.environ.get("DISPLAY"):
                raise DesktopError("لا توجد شاشة رسومية (متغيّر DISPLAY غير معيَّن)")
            self._dpi()
            if "mouseinfo" not in sys.modules:
                try:
                    import tkinter  # noqa: F401  (mouseinfo calls sys.exit() on Linux without tkinter)
                except Exception:
                    import types
                    stub = types.ModuleType("mouseinfo")
                    stub.MouseInfoWindow = lambda *a, **k: None
                    sys.modules["mouseinfo"] = stub
            try:
                import pyautogui
            except (Exception, SystemExit) as e:  # noqa: BLE001
                raise DesktopError(f"مكتبة pyautogui غير متاحة: {e}")
            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.03
            self._pg_mod = pyautogui
        return self._pg_mod

    def _guarded(self, fn, *a, **kw):
        self.app.stop.check()
        pg = self._pg()
        try:
            return fn(pg, *a, **kw)
        except pg.FailSafeException:
            self.app.stop.trigger("mouse moved to a screen corner (fail-safe)")
            raise DesktopError("تفعّل الإيقاف الآمن: تحرّك الماوس إلى زاوية الشاشة")

    # ------------------------------------------------------------------ screen
    def screenshot(self, region=None, path: str | None = None) -> dict:
        self._dpi()
        from PIL import ImageGrab
        bbox = tuple(int(v) for v in region) if region else None
        if os.name == "nt":
            img = ImageGrab.grab(bbox=bbox, all_screens=True)
        elif sys.platform == "darwin":
            img = ImageGrab.grab(bbox=bbox)
        else:
            if not os.environ.get("DISPLAY"):
                raise DesktopError("لا توجد شاشة رسومية (متغيّر DISPLAY غير معيَّن)")
            img = ImageGrab.grab(bbox=bbox, xdisplay=os.environ.get("DISPLAY"))
        out = Path(path) if path else self.app.settings.sub("screenshots") / f"shot-{time.strftime('%Y%m%d-%H%M%S')}-{int(time.time()*1000)%1000:03d}.png"
        img.save(out)
        self.app.events.emit("screen_captured", path=str(out), width=img.width, height=img.height)
        return {"path": str(out), "width": img.width, "height": img.height, "offset": list(bbox[:2]) if bbox else [0, 0]}

    # ------------------------------------------------------------------ foreground window
    def foreground(self) -> dict:
        try:
            if os.name == "nt":
                import ctypes
                from ctypes import wintypes
                u = ctypes.windll.user32
                h = u.GetForegroundWindow()
                buf = ctypes.create_unicode_buffer(512)
                u.GetWindowTextW(h, buf, 512)
                pid = wintypes.DWORD()
                u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                import psutil
                name = psutil.Process(pid.value).name() if pid.value else ""
                return {"handle": int(h or 0), "title": buf.value, "pid": pid.value, "process": name}
            if os.environ.get("DISPLAY"):
                from Xlib import display as xd
                d = xd.Display()
                try:
                    w = d.get_input_focus().focus
                    title, pid = "", None
                    for _ in range(6):
                        if not hasattr(w, "get_wm_name"):
                            break
                        title = _x_title(d, w)
                        prop = w.get_full_property(d.intern_atom("_NET_WM_PID"), 0)
                        pid = prop.value[0] if prop else None
                        if title or pid:
                            break
                        w = w.query_tree().parent
                    name = ""
                    if pid:
                        import psutil
                        name = psutil.Process(pid).name()
                    return {"handle": getattr(w, "id", 0), "title": title, "pid": pid, "process": name}
                finally:
                    d.close()
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}
        return {}

    def typing_assessment(self, text: str) -> Assessment:
        a = Assessment().add("ui_control", "sends keystrokes to the active window")
        fg = self.foreground()
        kind = classify_foreground(fg.get("process"), fg.get("title"))
        if kind == "credential":
            a.add("credential", f"active window looks like a password/sign-in prompt: {fg.get('title')!r}")
        elif kind == "terminal":
            a.merge(analyze_command(text, workspace=str(self.app.workspace), data_dir=str(self.app.data_dir)))
            a.add("execute", f"typing into a terminal ({fg.get('process')}) runs commands")
        return a

    # ------------------------------------------------------------------ mouse
    def mouse_move(self, x, y, duration=0.2) -> dict:
        self._guarded(lambda pg: pg.moveTo(int(x), int(y), duration=duration))
        return {"x": int(x), "y": int(y)}

    def mouse_click(self, x=None, y=None, button="left", clicks=1) -> dict:
        def _c(pg):
            if x is None or y is None:
                pg.click(button=button, clicks=int(clicks), interval=0.08)
            else:
                pg.click(int(x), int(y), button=button, clicks=int(clicks), interval=0.08)
            return pg.position()
        pos = self._guarded(_c)
        self.app.events.emit("desktop_action", action="click", x=pos[0], y=pos[1], button=button)
        return {"x": pos[0], "y": pos[1], "button": button, "clicks": int(clicks)}

    def mouse_drag(self, x1, y1, x2, y2, duration=0.4) -> dict:
        self._guarded(lambda pg: (pg.moveTo(int(x1), int(y1)), pg.dragTo(int(x2), int(y2), duration=duration, button="left")))
        self.app.events.emit("desktop_action", action="drag", x=int(x2), y=int(y2))
        return {"from": [x1, y1], "to": [x2, y2]}

    def mouse_scroll(self, amount, x=None, y=None) -> dict:
        self._guarded(lambda pg: pg.scroll(int(amount), x=x, y=y))
        return {"scrolled": int(amount)}

    # ------------------------------------------------------------------ keyboard
    def type_text(self, text: str, interval: float = 0.0) -> dict:
        a = self.typing_assessment(text)
        if "credential" in a.categories:
            raise PermissionError("blocked: refusing to type into a password/sign-in prompt")
        self.app.stop.check()
        if os.name == "nt":
            self._dpi()
            sent = _win_type_unicode(text, interval, self.app.stop)
            method = "SendInput(KEYEVENTF_UNICODE)"
        elif all(32 <= ord(c) < 127 or c in "\n\t" for c in text):
            self._guarded(lambda pg: pg.write(text, interval=interval or 0.01))
            sent, method = len(text), "pyautogui"
        elif sys.platform == "darwin":
            esc = text.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(["osascript", "-e", f'tell application "System Events" to keystroke "{esc}"'], check=True)
            sent, method = len(text), "osascript"
        else:
            sent = _x_type_unicode(text, self.app.stop)
            method = "XTest(keysym remap)"
        self.app.events.emit("desktop_action", action="type", chars=len(text), method=method)
        return {"typed_chars": sent, "method": method}

    def key_press(self, keys) -> dict:
        if isinstance(keys, str):
            keys = [k.strip() for k in re.split(r"\+", keys) if k.strip()]
        keys = [{"control": "ctrl", "return": "enter", "escape": "esc", "windows": "win", "cmd": "command"}.get(k.lower(), k.lower()) for k in keys]
        self._guarded(lambda pg: pg.hotkey(*keys) if len(keys) > 1 else pg.press(keys[0]))
        self.app.events.emit("desktop_action", action="keys", keys=keys)
        return {"pressed": keys}

    # ------------------------------------------------------------------ windows
    def window_list(self, limit=40) -> dict:
        out = []
        if os.name == "nt":
            try:
                from pywinauto import Desktop
                import psutil
                for w in Desktop(backend="uia").windows():
                    try:
                        if not w.is_visible() or not w.window_text():
                            continue
                        r = w.rectangle()
                        pid = w.element_info.process_id
                        out.append({"handle": w.handle, "title": w.window_text(), "class": w.element_info.class_name,
                                    "pid": pid, "process": psutil.Process(pid).name() if pid else "",
                                    "rect": [r.left, r.top, r.right, r.bottom]})
                    except Exception:
                        continue
            except ImportError:
                raise DesktopError("pywinauto is not installed (pip install pywinauto)")
        elif os.environ.get("DISPLAY"):
            from Xlib import display as xd
            d = xd.Display()
            try:
                root = d.screen().root
                prop = root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), 0)
                wins = [d.create_resource_object("window", wid) for wid in prop.value] if prop else []
                if not wins:                       # no window manager: mapped top-level windows
                    for w in root.query_tree().children:
                        try:
                            g = w.get_geometry()
                            if (w.get_attributes().map_state == 2 and g.width > 20 and g.height > 20) \
                                    or w.id in self._unmapped:
                                wins.append(w)
                        except Exception:
                            continue
                for w in wins:
                    try:
                        g = w.get_geometry()
                        pos = w.translate_coords(root, 0, 0)
                        x, y = -pos.x, -pos.y
                        pid = _x_pid(d, w)
                        out.append({"handle": w.id, "title": _x_title(d, w), "class": (w.get_wm_class() or ["", ""])[-1],
                                    "pid": pid, "process": _pid_name(pid),
                                    "rect": [x, y, x + g.width, y + g.height],
                                    "state": "minimized" if (w.id in self._unmapped or w.get_attributes().map_state == 0) else "normal"})
                    except Exception:
                        continue
            finally:
                d.close()
        else:
            raise DesktopError("لا توجد شاشة رسومية")
        return {"windows": out[:limit], "count": len(out)}

    def window_focus(self, title: str | None = None, handle: int | None = None) -> dict:
        if not title and not handle:
            raise DesktopError("give title or handle")
        if os.name == "nt":
            from pywinauto import Desktop
            desk = Desktop(backend="uia")
            spec = desk.window(handle=int(handle)) if handle else desk.window(title_re=f"(?i).*{re.escape(title)}.*")
            w = spec.wrapper_object()
            if w.is_minimized():
                w.restore()
            w.set_focus()
            return {"focused": w.window_text(), "handle": w.handle}
        wins = self.window_list(200)["windows"]
        match = next((w for w in wins if (handle and w["handle"] == int(handle)) or
                      (title and title.lower() in w["title"].lower())), None)
        if not match:
            raise DesktopError(f"window not found: {title or handle}")
        from Xlib import X, display as xd
        d = xd.Display()
        try:
            w = d.create_resource_object("window", match["handle"])
            w.configure(stack_mode=X.Above)
            w.set_input_focus(X.RevertToParent, X.CurrentTime)
            d.sync()
        finally:
            d.close()
        return {"focused": match["title"], "handle": match["handle"]}


    # ------------------------------------------------------------------ window management
    def _x_state(self, d, w) -> dict:
        try:
            g = w.get_geometry()
            at = w.get_attributes()
            root = d.screen().root
            pos = w.translate_coords(root, 0, 0)
        except Exception:
            return {"exists": False}
        names = []
        try:
            prop = w.get_full_property(d.intern_atom("_NET_WM_STATE"), 0)
            names = [d.get_atom_name(a) for a in (prop.value if prop else [])]
        except Exception:
            pass
        wm_state = None
        try:
            ws = w.get_full_property(d.intern_atom("WM_STATE"), 0)
            wm_state = int(ws.value[0]) if ws is not None and len(ws.value) else None
        except Exception:
            pass
        minimized = at.map_state == 0 or wm_state == 3 or "_NET_WM_STATE_HIDDEN" in names
        maximized = ("_NET_WM_STATE_MAXIMIZED_HORZ" in names and "_NET_WM_STATE_MAXIMIZED_VERT" in names) \
            or (w.id in self._saved_rect and not minimized)
        return {"exists": True, "rect": [-pos.x, -pos.y, -pos.x + g.width, -pos.y + g.height], "width": g.width,
                "height": g.height, "minimized": bool(minimized), "maximized": bool(maximized),
                "visible": at.map_state == 2, "title": _x_title(d, w)}

    def _x_manage(self, action, handle, x, y, width, height, wait) -> dict:
        from Xlib import X, display as xd, protocol
        d = xd.Display()
        try:
            win = d.create_resource_object("window", int(handle))
            root = d.screen().root
            before = self._x_state(d, win)
            if not before["exists"]:
                raise DesktopError(f"window {handle} does not exist")
            wm = _x_wm_present(d)
            hid = win.id
            mask = X.SubstructureRedirectMask | X.SubstructureNotifyMask

            def msg(kind, data, target=None):
                ev = protocol.event.ClientMessage(window=win, client_type=d.intern_atom(kind),
                                                  data=(32, (list(data) + [0] * 5)[:5]))
                (target or root).send_event(ev, event_mask=mask)
                d.sync()

            def net_state(add, *names):
                a = [d.intern_atom(n) for n in names] + [0, 0]
                msg("_NET_WM_STATE", [1 if add else 0, a[0], a[1], 1, 0])

            scr = d.screen()
            requested = True
            if action == "minimize":
                if wm:
                    msg("WM_CHANGE_STATE", [3])
                else:
                    self._unmapped[hid] = before["title"]
                    win.unmap()
            elif action == "maximize":
                if before["minimized"]:
                    win.map()
                    self._unmapped.pop(hid, None)
                if wm:
                    net_state(True, "_NET_WM_STATE_MAXIMIZED_HORZ", "_NET_WM_STATE_MAXIMIZED_VERT")
                else:
                    self._saved_rect.setdefault(hid, before["rect"])
                    win.configure(x=0, y=0, width=scr.width_in_pixels, height=scr.height_in_pixels, stack_mode=X.Above)
            elif action == "restore":
                if before["minimized"]:
                    win.map()
                    self._unmapped.pop(hid, None)
                if wm:
                    net_state(False, "_NET_WM_STATE_MAXIMIZED_HORZ", "_NET_WM_STATE_MAXIMIZED_VERT")
                    msg("_NET_ACTIVE_WINDOW", [1, 0, 0])
                elif hid in self._saved_rect:
                    r = self._saved_rect.pop(hid)
                    win.configure(x=r[0], y=r[1], width=r[2] - r[0], height=r[3] - r[1])
            elif action in ("move", "resize"):
                if action == "move" and (x is None or y is None):
                    raise DesktopError("move needs x and y")
                if action == "resize" and (width is None or height is None):
                    raise DesktopError("resize needs width and height")
                if before["maximized"] and not wm:
                    self._saved_rect.pop(hid, None)
                nx = int(x) if x is not None else before["rect"][0]
                ny = int(y) if y is not None else before["rect"][1]
                nw = int(width) if width is not None else before["width"]
                nh = int(height) if height is not None else before["height"]
                if wm:
                    flags = (0b1111 << 8) | (1 << 12)
                    msg("_NET_MOVERESIZE_WINDOW", [flags, nx, ny, nw, nh])
                else:
                    win.configure(x=nx, y=ny, width=nw, height=nh)
            elif action == "close":
                delete = d.intern_atom("WM_DELETE_WINDOW")
                if delete not in (win.get_wm_protocols() or []):
                    return {"ok": False, "error": "the window does not support a graceful close request "
                            "(no WM_DELETE_WINDOW); use app_close with force=true", "before": before, "requested": False}
                ev = protocol.event.ClientMessage(window=win, client_type=d.intern_atom("WM_PROTOCOLS"),
                                                  data=(32, [delete, X.CurrentTime, 0, 0, 0]))
                win.send_event(ev, event_mask=0)
                self._unmapped.pop(hid, None)
            else:
                raise DesktopError(f"unknown action {action}")
            d.sync()
            deadline = time.time() + (max(0.0, wait) if action == "close" else 0.6)
            after = {}
            while True:
                time.sleep(0.1)
                after = self._x_state(d, win)
                if self._effect_ok(action, before, after, x, y, width, height) or time.time() >= deadline:
                    break
            return {"before": before, "after": after, "backend": "x11-ewmh" if wm else "x11-direct",
                    "requested": requested}
        finally:
            d.close()

    @staticmethod
    def _effect_ok(action, before, after, x, y, width, height) -> bool:
        if action == "close":
            return not after.get("exists")
        if not after.get("exists"):
            return False
        if action == "minimize":
            return after["minimized"]
        if action == "maximize":
            return after["maximized"] and not after["minimized"]
        if action == "restore":
            return not after["minimized"] and not after["maximized"]
        ok = True
        if action == "move" and x is not None:
            ok = abs(after["rect"][0] - int(x)) <= 60 and abs(after["rect"][1] - int(y)) <= 60
        if action == "resize" and width is not None:
            ok = abs(after["width"] - int(width)) <= 4 and abs(after["height"] - int(height)) <= 4
        return ok

    def _win_manage(self, action, handle, x, y, width, height, wait) -> dict:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        H = wintypes.HWND
        u.IsWindow.argtypes = [H]
        u.IsIconic.argtypes = [H]
        u.IsZoomed.argtypes = [H]
        u.ShowWindowAsync.argtypes = [H, ctypes.c_int]
        u.GetWindowRect.argtypes = [H, ctypes.POINTER(wintypes.RECT)]
        u.SetWindowPos.argtypes = [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        u.PostMessageW.argtypes = [H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.GetWindowTextW.argtypes = [H, wintypes.LPWSTR, ctypes.c_int]
        h = int(handle)

        def state():
            if not u.IsWindow(h):
                return {"exists": False}
            r = wintypes.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            buf = ctypes.create_unicode_buffer(512)
            u.GetWindowTextW(h, buf, 512)
            return {"exists": True, "rect": [r.left, r.top, r.right, r.bottom], "width": r.right - r.left,
                    "height": r.bottom - r.top, "minimized": bool(u.IsIconic(h)), "maximized": bool(u.IsZoomed(h)),
                    "title": buf.value}

        before = state()
        if not before["exists"]:
            raise DesktopError(f"window {handle} does not exist")
        if action == "minimize":
            u.ShowWindowAsync(h, 6)
        elif action == "maximize":
            u.ShowWindowAsync(h, 3)
        elif action == "restore":
            u.ShowWindowAsync(h, 9)
        elif action in ("move", "resize"):
            if action == "move" and (x is None or y is None):
                raise DesktopError("move needs x and y")
            if action == "resize" and (width is None or height is None):
                raise DesktopError("resize needs width and height")
            if before["minimized"] or before["maximized"]:
                u.ShowWindowAsync(h, 9)
                time.sleep(0.3)
                before = state()
            nx = int(x) if x is not None else before["rect"][0]
            ny = int(y) if y is not None else before["rect"][1]
            nw = int(width) if width is not None else before["width"]
            nh = int(height) if height is not None else before["height"]
            if not u.SetWindowPos(h, 0, nx, ny, nw, nh, 0x0004 | 0x0010):     # NOZORDER | NOACTIVATE
                raise DesktopError(f"SetWindowPos failed (error {ctypes.GetLastError()}; window may belong to an elevated process)")
        elif action == "close":
            u.PostMessageW(h, 0x0010, 0, 0)                                  # WM_CLOSE (the app may ask to save)
        else:
            raise DesktopError(f"unknown action {action}")
        deadline = time.time() + (max(0.0, wait) if action == "close" else 1.0)
        while True:
            time.sleep(0.1)
            after = state()
            if self._effect_ok(action, before, after, x, y, width, height) or time.time() >= deadline:
                break
        return {"before": before, "after": after, "backend": "win32", "requested": True}

    def _locate(self, title, handle):
        if handle:
            return int(handle), title
        if not title:
            raise DesktopError("give title or handle")
        wins = self.window_list(300)["windows"]
        m = next((w for w in wins if title.lower() in (w["title"] or "").lower()), None)
        if not m:
            raise DesktopError(f"window not found: {title}")
        return int(m["handle"]), m["title"]

    def window_manage(self, action: str, title: str | None = None, handle: int | None = None, x=None, y=None,
                      width=None, height=None, wait: float = 3.0) -> dict:
        """minimize | maximize | restore | move | resize | close. Returns the window state before and after."""
        self.app.stop.check()
        action = action.lower()
        if action not in WINDOW_ACTIONS:
            raise DesktopError(f"action must be one of {WINDOW_ACTIONS}")
        h, t = self._locate(title, handle)
        if os.name == "nt":
            self._dpi()
            res = self._win_manage(action, h, x, y, width, height, wait)
        elif os.environ.get("DISPLAY") and sys.platform != "darwin":
            res = self._x_manage(action, h, x, y, width, height, wait)
        else:
            raise DesktopError("window management needs Windows or an X11 display")
        res.update(action=action, handle=h)
        if res.get("ok") is False:
            return res
        res["title"] = (res.get("after") or {}).get("title") or res["before"].get("title") or t
        res["effective"] = self._effect_ok(action, res["before"], res["after"], x, y, width, height)
        if action == "close":
            res["closed"] = not res["after"].get("exists")
            if not res["closed"]:
                res["note"] = "close was requested but the window is still open (the app may be asking to save)"
        if not res["effective"] and action != "close":
            res.update(ok=False, error=f"{action} had no visible effect on the window (see before/after)")
        self.app.events.emit("desktop_action", action="window_" + action, handle=h, title=res["title"])
        return res

    # ------------------------------------------------------------------ compact description for the model
    def describe(self, ocr: bool = True, max_chars: int = 4000, max_blocks: int = 60, lang: str = "ara+eng") -> dict:
        shot = self.screenshot()
        fg = self.foreground()
        out = {"screenshot": shot["path"], "size": [shot["width"], shot["height"]],
               "active_window": {**{k: fg.get(k) for k in ("title", "process", "pid", "handle")},
                                 "kind": classify_foreground(fg.get("process"), fg.get("title"))}}
        if fg.get("error"):
            out["active_window"]["error"] = fg["error"]
        try:
            out["windows"] = [{"title": w["title"][:80], "process": w.get("process", ""), "pid": w.get("pid"),
                               "handle": w["handle"], "rect": w["rect"], "state": w.get("state", "normal")}
                              for w in self.window_list(25)["windows"]]
        except Exception as e:  # noqa: BLE001
            out["windows"], out["windows_error"] = [], str(e)
        if os.name == "nt":
            try:
                out["ui_elements"] = self.ui_tree()["tree"][:max_chars // 2]
            except Exception as e:  # noqa: BLE001
                out["ui_error"] = str(e)
        blocks = []
        if ocr:
            try:
                res = self.ocr(shot["path"], lang)
                by_line: dict[str, list] = {}
                for wd in res["words"]:
                    if wd.get("conf", 100) >= 30:
                        by_line.setdefault(wd.get("line", "0"), []).append(wd)
                for ws in by_line.values():
                    ws.sort(key=lambda q: q["x"])
                    x1, y1 = min(q["x"] for q in ws), min(q["y"] for q in ws)
                    x2, y2 = max(q["x"] + q["w"] for q in ws), max(q["y"] + q["h"] for q in ws)
                    blocks.append({"text": " ".join(q["text"] for q in ws), "box": [x1, y1, x2, y2],
                                   "conf": round(sum(q["conf"] for q in ws) / len(ws), 1)})
                blocks.sort(key=lambda b: (b["box"][1] // 12, b["box"][0]))
                out["ocr_backend"] = res["backend"]
            except Exception as e:  # noqa: BLE001
                out["ocr_error"] = str(e)
        out["text_blocks"] = blocks[:max_blocks]
        lines = [f"Screen {shot['width']}x{shot['height']}. Active: {out['active_window'].get('title') or '(none)'}"
                 f" [{out['active_window'].get('process') or '?'}]"]
        lines.append(f"Windows ({len(out['windows'])}): " + "; ".join(
            f"{w['title'] or '(untitled)'} [{w['process'] or w['handle']}]{'' if w['state'] == 'normal' else ' ' + w['state']}"
            f" @{w['rect'][0]},{w['rect'][1]} {w['rect'][2] - w['rect'][0]}x{w['rect'][3] - w['rect'][1]}" for w in out["windows"]))
        for b in out["text_blocks"]:
            lines.append(f"({b['box'][0]},{b['box'][1]},{b['box'][2]},{b['box'][3]}) {b['text']}")
        if out.get("ui_elements"):
            lines.append("UI elements:\n" + out["ui_elements"])
        desc = "\n".join(lines)
        out["truncated"] = len(desc) > max_chars
        out["description"] = desc[:max_chars]
        return out

    # ------------------------------------------------------------------ UI Automation (Windows)
    def ui_tree(self, handle: int | None = None, depth: int = 4, max_elements: int = 250) -> dict:
        if os.name != "nt":
            raise DesktopError("UI Automation tree is available on Windows (use screen OCR elsewhere)")
        self._dpi()
        from pywinauto import Desktop
        desk = Desktop(backend="uia")
        h = int(handle) if handle else self.foreground().get("handle")
        root = desk.window(handle=h).wrapper_object()
        lines, refs, items = [], {}, []

        def walk(el, d):
            if len(refs) >= max_elements:
                return
            try:
                info = el.element_info
                if not el.is_visible():
                    return
                r = info.rectangle
                n = len(refs) + 1
                refs[n] = el
                try:
                    secret = bool(info.element.CurrentIsPassword)
                except Exception:
                    secret = False
                items.append({"ref": n, "type": str(info.control_type or ""), "name": (info.name or "")[:120],
                              "id": info.automation_id or "", "rect": [r.left, r.top, r.right, r.bottom],
                              "enabled": bool(el.is_enabled()), "password": secret, "depth": d})
                lines.append(f"{'  ' * d}[{n}] {info.control_type} \"{(info.name or '')[:70]}\""
                             + (f" id={info.automation_id}" if info.automation_id else "")
                             + f" @({r.left},{r.top},{r.right},{r.bottom})" + ("" if el.is_enabled() else " disabled"))
            except Exception:
                return
            if d < depth:
                try:
                    for ch in el.children():
                        walk(ch, d + 1)
                except Exception:
                    pass

        walk(root, 0)
        with self._lock:
            self._refs = refs
        return {"window": root.window_text(), "handle": h, "elements": len(refs), "tree": "\n".join(lines), "items": items}

    def focused_text(self, limit: int = 8000) -> str | None:
        """The text inside the focused field or document (Windows UI Automation), so typing can be checked even
        when the screen text reader misses it. None where it cannot be read (and never for password fields)."""
        if os.name != "nt":
            return None
        try:
            self._dpi()
            from pywinauto.controls.uiawrapper import UIAWrapper
            from pywinauto.uia_defines import IUIA
            from pywinauto.uia_element_info import UIAElementInfo
            raw = IUIA().iuia.GetFocusedElement()
            info = UIAElementInfo(raw)
            try:
                if raw.CurrentIsPassword:
                    return None
            except Exception:
                pass
            el = UIAWrapper(info)
        except Exception:
            return None
        for get in (lambda: el.iface_value.CurrentValue, lambda: el.iface_text.DocumentRange.GetText(limit)):
            try:
                v = get()
                if v:
                    return str(v)[:limit]
            except Exception:
                continue
        return None

    def _ref(self, ref: int):
        el = self._refs.get(int(ref))
        if el is None:
            raise DesktopError(f"unknown element ref {ref}; call screen_observe first")
        return el

    def ui_click(self, ref: int) -> dict:
        el = self._ref(ref)
        name = el.element_info.name
        for how in ("invoke", "toggle", "select"):
            try:
                getattr(el, {"invoke": "iface_invoke", "toggle": "iface_toggle", "select": "iface_selection_item"}[how])
                {"invoke": lambda: el.invoke(), "toggle": lambda: el.iface_toggle.Toggle(),
                 "select": lambda: el.iface_selection_item.Select()}[how]()
                self.app.events.emit("desktop_action", action="ui_" + how, element=name)
                return {"element": name, "method": how}
            except Exception:
                continue
        el.click_input()
        self.app.events.emit("desktop_action", action="ui_click_input", element=name)
        return {"element": name, "method": "click_input"}

    def ui_set_text(self, ref: int, text: str) -> dict:
        el = self._ref(ref)
        try:
            if el.element_info.element.CurrentIsPassword:
                raise PermissionError("blocked: refusing to fill a password field")
        except PermissionError:
            raise
        except Exception:
            pass
        try:
            el.iface_value.SetValue(text)
            method = "ValuePattern"
        except Exception:
            try:
                el.set_edit_text(text)
                method = "set_edit_text"
            except Exception:
                el.click_input()
                self.type_text(text)
                method = "click+type"
        self.app.events.emit("desktop_action", action="ui_set_text", element=el.element_info.name, chars=len(text))
        return {"element": el.element_info.name, "method": method}

    # ------------------------------------------------------------------ OCR
    def _tesseract_langs(self):
        if self._tess_langs is None:
            exe = shutil.which("tesseract")
            if not exe:
                self._tess_langs = set()
            else:
                cp = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=30)
                self._tess_langs = {l.strip() for l in (cp.stdout + cp.stderr).splitlines()[1:] if l.strip()}
        return self._tess_langs

    def ocr(self, image: str | None = None, lang: str = "ara+eng", region=None, psm: int = 3) -> dict:
        offset = [0, 0]
        if not image:
            shot = self.screenshot(region)
            image, offset = shot["path"], shot["offset"]
        if os.name == "nt" and _winrt_mods() is not None:
            res = _windows_ocr(image, lang)
        elif shutil.which("tesseract"):
            res = self._tesseract(image, lang, psm)
        else:
            raise DesktopError("no OCR engine: Windows OCR (winrt) or tesseract required")
        for w in res["words"]:
            w["x"] += offset[0]
            w["y"] += offset[1]
        res["image"] = image
        return res

    def _tesseract(self, image: str, lang: str, psm: int) -> dict:
        from PIL import Image
        avail = self._tesseract_langs()
        langs = "+".join(l for l in lang.split("+") if l in avail) or "eng"
        img = Image.open(image)
        scale = 2 if img.width < 2200 else 1
        src = image
        if scale > 1:
            fd, src = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            img.convert("RGB").resize((img.width * scale, img.height * scale), Image.LANCZOS).save(src)
        try:
            cp = subprocess.run([shutil.which("tesseract"), src, "stdout", "-l", langs, "--psm", str(psm), "tsv"],
                                capture_output=True, text=True, encoding="utf-8", timeout=180)
        finally:
            if src != image:
                os.unlink(src)
        words, lines = [], {}
        for row in cp.stdout.splitlines()[1:]:
            p = row.split("\t")
            if len(p) < 12 or p[0] != "5" or not p[11].strip():
                continue
            w = {"text": p[11].strip(), "x": int(p[6]) // scale, "y": int(p[7]) // scale, "w": int(p[8]) // scale,
                 "h": int(p[9]) // scale, "conf": float(p[10]), "line": f"{p[2]}-{p[3]}-{p[4]}"}
            words.append(w)
            lines.setdefault(w["line"], []).append(w["text"])
        return {"backend": "tesseract", "lang": langs, "words": words,
                "text": "\n".join(" ".join(v) for v in lines.values())}

    def find_text(self, query: str, image: str | None = None, lang: str = "ara+eng", region=None) -> dict:
        res = self.ocr(image, lang, region)
        q = norm_text(query)
        by_line: dict[str, list] = {}
        for w in res["words"]:
            by_line.setdefault(w.get("line", "0"), []).append(w)
        matches = []
        for ws in by_line.values():
            for i in range(len(ws)):
                acc = ""
                for j in range(i, min(len(ws), i + 8)):
                    acc = (acc + " " + norm_text(ws[j]["text"])).strip()
                    if q and q in acc:
                        seg = ws[i:j + 1]
                        x1, y1 = min(s["x"] for s in seg), min(s["y"] for s in seg)
                        x2, y2 = max(s["x"] + s["w"] for s in seg), max(s["y"] + s["h"] for s in seg)
                        matches.append({"text": " ".join(s["text"] for s in seg), "box": [x1, y1, x2, y2],
                                        "center": [(x1 + x2) // 2, (y1 + y2) // 2],
                                        "conf": round(sum(s["conf"] for s in seg) / len(seg), 1)})
                        break
        matches.sort(key=lambda m: (-m["conf"], len(m["text"])))
        return {"query": query, "matches": matches[:10], "backend": res["backend"], "image": res["image"]}

    def click_text(self, query: str, button="left", clicks=1) -> dict:
        found = self.find_text(query)
        if not found["matches"]:
            return {"ok": False, "error": f"text not found on screen: {query}", "image": found["image"]}
        cx, cy = found["matches"][0]["center"]
        res = self.mouse_click(cx, cy, button, clicks)
        res.update({"matched": found["matches"][0]["text"], "image": found["image"]})
        return res

    # ------------------------------------------------------------------ observation for the model
    def observe(self, include_ocr: bool = True, include_ui: bool = True, max_chars: int = 3500) -> dict:
        shot = self.screenshot()
        out = {"screenshot": shot["path"], "size": [shot["width"], shot["height"]], "foreground": self.foreground()}
        try:
            out["windows"] = [{"title": w["title"][:80], "handle": w["handle"]} for w in self.window_list(15)["windows"]]
        except Exception as e:  # noqa: BLE001
            out["windows_error"] = str(e)
        if include_ui and os.name == "nt":
            try:
                t = self.ui_tree()
                out["ui_elements"] = t["tree"][:max_chars]
                out["ui_hint"] = "use ui_click/ui_set_text with the [n] refs"
            except Exception as e:  # noqa: BLE001
                out["ui_error"] = str(e)
        if include_ocr:
            try:
                o = self.ocr(shot["path"])
                out["ocr_text"] = o["text"][:max_chars]
                out["ocr_backend"] = o["backend"]
            except Exception as e:  # noqa: BLE001
                out["ocr_error"] = str(e)
        return out

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S, I, N = {"type": "string"}, {"type": "integer"}, {"type": "number"}
        P = ("windows", "linux", "macos")
        UI = ("ui_control",)

        def obj(props, req=()):
            return {"type": "object", "properties": props, "required": list(req)}

        reg.register(Tool("screen_observe", "Capture the screen and describe it: foreground window, windows, UI elements "
                          "(Windows, numbered refs) and OCR text.", obj({"ocr": {"type": "boolean"}, "ui": {"type": "boolean"}}),
                          lambda a, c: self.observe(a.get("ocr", True), a.get("ui", True)), group="desktop", platforms=P))
        reg.register(Tool("screen_find_text", "Find text on the screen with OCR (Arabic+English); returns boxes and centers.",
                          obj({"text": S}, ["text"]), lambda a, c: self.find_text(a["text"]), group="desktop", platforms=P))
        reg.register(Tool("mouse_click", "Click at x,y, or on visible text (OCR) when 'text' is given.",
                          obj({"x": I, "y": I, "text": S, "button": {"type": "string", "enum": ["left", "right", "middle"]},
                               "clicks": I}),
                          lambda a, c: self.click_text(a["text"], a.get("button", "left"), a.get("clicks", 1)) if a.get("text")
                          else self.mouse_click(a.get("x"), a.get("y"), a.get("button", "left"), a.get("clicks", 1)),
                          categories=UI, group="desktop", platforms=P,
                          summary=lambda a: f"click {a.get('text') or (a.get('x'), a.get('y'))}"))
        reg.register(Tool("mouse_move", "Move the mouse.", obj({"x": I, "y": I}, ["x", "y"]),
                          lambda a, c: self.mouse_move(a["x"], a["y"]), categories=UI, group="desktop", platforms=P))
        reg.register(Tool("mouse_drag", "Drag with the left button held from x1,y1 to x2,y2.",
                          obj({"x1": I, "y1": I, "x2": I, "y2": I}, ["x1", "y1", "x2", "y2"]),
                          lambda a, c: self.mouse_drag(a["x1"], a["y1"], a["x2"], a["y2"]), categories=UI,
                          group="desktop", platforms=P, summary=lambda a: f"drag {a.get('x1')},{a.get('y1')} -> {a.get('x2')},{a.get('y2')}"))
        reg.register(Tool("mouse_scroll", "Scroll (positive = up).", obj({"amount": I, "x": I, "y": I}, ["amount"]),
                          lambda a, c: self.mouse_scroll(a["amount"], a.get("x"), a.get("y")), categories=UI,
                          group="desktop", platforms=P))
        reg.register(Tool("keyboard_type", "Type text (Unicode/Arabic supported) into the focused window.",
                          obj({"text": S}, ["text"]), lambda a, c: self.type_text(a["text"]),
                          assess=lambda a, c: self.typing_assessment(a.get("text", "")), group="desktop", platforms=P,
                          summary=lambda a: f"type {a.get('text', '')[:80]!r}"))
        reg.register(Tool("key_press", "Press a key or shortcut, e.g. 'enter', 'ctrl+s', 'alt+tab'.",
                          obj({"keys": S}, ["keys"]), lambda a, c: self.key_press(a["keys"]), categories=UI,
                          group="desktop", platforms=P, summary=lambda a: f"press {a.get('keys')}"))
        reg.register(Tool("window_list", "List visible windows.", obj({}), lambda a, c: self.window_list(),
                          group="desktop", platforms=P))
        reg.register(Tool("window_focus", "Bring a window to the front by title or handle.",
                          obj({"title": S, "handle": I}), lambda a, c: self.window_focus(a.get("title"), a.get("handle")),
                          categories=UI, group="desktop", platforms=P))
        def manage_assess(a, ctx):
            r = Assessment().add("ui_control", f"{a.get('action')} window {a.get('title') or a.get('handle')}")
            if str(a.get("action", "")).lower() == "close":
                r.add("destructive", "closing a window can lose unsaved work")
            return r

        reg.register(Tool("window_manage", "Minimize, maximize, restore, move, resize or close a window (by title or handle). "
                          "Returns the window state before and after.",
                          obj({"action": {"type": "string", "enum": list(WINDOW_ACTIONS)}, "title": S, "handle": I, "x": I, "y": I,
                               "width": I, "height": I}, ["action"]),
                          lambda a, c: self.window_manage(a["action"], a.get("title"), a.get("handle"), a.get("x"), a.get("y"),
                                                          a.get("width"), a.get("height")),
                          assess=manage_assess, group="desktop", platforms=P,
                          summary=lambda a: f"{a.get('action')} window {a.get('title') or a.get('handle')}"))
        reg.register(Tool("screen_describe", "One compact description of the screen for the model: active window, window list, "
                          "OCR text blocks with coordinates and (Windows) UI Automation elements.",
                          obj({"ocr": {"type": "boolean"}, "max_chars": I}),
                          lambda a, c: self.describe(a.get("ocr", True), a.get("max_chars", 4000)), group="desktop", platforms=P))
        reg.register(Tool("ui_click", "Click a UI element by [n] ref from screen_observe (Windows UI Automation) or by visible text.",
                          obj({"ref": I, "text": S}),
                          lambda a, c: self.ui_click(a["ref"]) if a.get("ref") is not None else self.click_text(a.get("text", "")),
                          categories=UI, group="desktop", platforms=P,
                          summary=lambda a: f"click element {a.get('ref') or a.get('text')}"))
        reg.register(Tool("ui_set_text", "Set the text of an input element by ref (Windows UI Automation).",
                          obj({"ref": I, "text": S}, ["ref", "text"]), lambda a, c: self.ui_set_text(a["ref"], a["text"]),
                          categories=UI, group="desktop", platforms=("windows",)))


# ---------------------------------------------------------------------- platform helpers
def _x_title(d, w) -> str:
    try:
        prop = w.get_full_property(d.intern_atom("_NET_WM_NAME"), d.intern_atom("UTF8_STRING"))
        if prop and prop.value:
            v = prop.value
            return v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)
        name = w.get_wm_name()
        return name.decode("latin-1") if isinstance(name, bytes) else (name or "")
    except Exception:
        return ""


def _x_pid(d, w):
    try:
        prop = w.get_full_property(d.intern_atom("_NET_WM_PID"), 0)
        return int(prop.value[0]) if prop is not None and len(prop.value) else None
    except Exception:
        return None


def _pid_name(pid) -> str:
    if not pid:
        return ""
    try:
        import psutil
        return psutil.Process(pid).name()
    except Exception:
        return ""


def _x_wm_present(d) -> bool:
    """True when an EWMH window manager is running (it answers _NET_SUPPORTING_WM_CHECK)."""
    try:
        root = d.screen().root
        prop = root.get_full_property(d.intern_atom("_NET_SUPPORTING_WM_CHECK"), 0)
        return prop is not None and len(prop.value) > 0
    except Exception:
        return False


def _win_type_unicode(text: str, interval: float, stop) -> int:
    import ctypes
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    KEYUP, UNICODE = 0x0002, 0x0004
    send = ctypes.windll.user32.SendInput
    sent = 0
    for ch in text:
        if stop.stopped:
            break
        seq = []
        if ch in "\n\r":
            if ch == "\r":
                continue
            seq = [(0x0D, 0, 0), (0x0D, 0, KEYUP)]
        elif ch == "\t":
            seq = [(0x09, 0, 0), (0x09, 0, KEYUP)]
        else:
            units = ch.encode("utf-16-le")
            for i in range(0, len(units), 2):
                cu = int.from_bytes(units[i:i + 2], "little")
                seq += [(0, cu, UNICODE), (0, cu, UNICODE | KEYUP)]
        arr = (INPUT * len(seq))()
        for k, (vk, scan, flags) in enumerate(seq):
            arr[k].type = 1
            arr[k].u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
        if send(len(seq), arr, ctypes.sizeof(INPUT)) != len(seq):
            raise DesktopError("SendInput was blocked (UIPI: target window may run as administrator)")
        sent += 1
        if interval:
            time.sleep(interval)
    return sent


def _x_type_unicode(text: str, stop, delay: float = 0.015) -> int:
    from Xlib import X, XK, display as xd
    from Xlib.ext import xtest
    d = xd.Display()
    sent = 0
    try:
        lo, hi = d.display.info.min_keycode, d.display.info.max_keycode
        mapping = d.get_keyboard_mapping(lo, hi - lo + 1)
        per = len(mapping[0]) if mapping else 2
        spare = next((lo + i for i in range(len(mapping) - 1, -1, -1) if not any(mapping[i])), hi)
        original = tuple(mapping[spare - lo])
        try:
            for ch in text:
                if stop.stopped:
                    break
                cp = ord(ch)
                if ch == "\n":
                    ks = XK.XK_Return
                elif ch == "\t":
                    ks = XK.XK_Tab
                else:
                    ks = cp if (0x20 <= cp <= 0x7E or 0xA0 <= cp <= 0xFF) else 0x01000000 + cp
                d.change_keyboard_mapping(spare, [tuple([ks] * per)])
                d.sync()
                time.sleep(delay)
                xtest.fake_input(d, X.KeyPress, spare)
                xtest.fake_input(d, X.KeyRelease, spare)
                d.sync()
                time.sleep(delay)
                sent += 1
        finally:
            d.change_keyboard_mapping(spare, [original])
            d.sync()
    finally:
        d.close()
    return sent


_WINRT = "unset"


def _winrt_mods():
    global _WINRT
    if _WINRT == "unset":
        _WINRT = None
        for base in ("winrt.windows", "winsdk.windows"):
            try:
                _WINRT = tuple(importlib.import_module(f"{base}.{m}") for m in
                               ("media.ocr", "globalization", "graphics.imaging", "storage.streams"))
                break
            except Exception:
                continue
    return _WINRT


def _windows_ocr(image: str, lang: str) -> dict:
    from PIL import Image
    ocr, glob, imaging, streams = _winrt_mods()
    img = Image.open(image).convert("RGBA")
    maxdim = int(getattr(ocr.OcrEngine, "max_image_dimension", 10000) or 10000)
    scale = 1.0
    if max(img.size) > maxdim:
        scale = maxdim / max(img.size)
        img = img.resize((int(img.width * scale), int(img.height * scale)))
    avail = list(ocr.OcrEngine.available_recognizer_languages)
    want = {"ara": "ar", "eng": "en", "fra": "fr", "deu": "de"}
    tags = []
    for code in lang.split("+"):
        pre = want.get(code, code)
        tag = next((l.language_tag for l in avail if l.language_tag.lower().startswith(pre)), None)
        if tag and tag not in tags:
            tags.append(tag)

    async def run(tag):
        eng = ocr.OcrEngine.try_create_from_language(glob.Language(tag)) if tag else \
            ocr.OcrEngine.try_create_from_user_profile_languages()
        w = streams.DataWriter()
        data = img.tobytes()
        try:
            w.write_bytes(data)
        except TypeError:
            w.write_bytes(list(data))
        sb = imaging.SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(), imaging.BitmapPixelFormat.RGBA8,
                                                            img.width, img.height)
        return await eng.recognize_async(sb)

    words, texts = [], []
    for li, tag in enumerate(tags or [None]):
        res = asyncio.run(run(tag))
        for ln_i, line in enumerate(res.lines):
            texts.append(line.text)
            for wd in line.words:
                r = wd.bounding_rect
                words.append({"text": wd.text, "x": int(r.x / scale), "y": int(r.y / scale), "w": int(r.width / scale),
                              "h": int(r.height / scale), "conf": 90.0, "line": f"{li}-{ln_i}"})
    return {"backend": "windows-ocr", "lang": ",".join(t for t in tags if t) or "user-profile", "words": words,
            "text": "\n".join(texts)}
