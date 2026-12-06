"""Emergency stop: UI button, CLI Ctrl+C, global hotkey (Windows), pyautogui fail-safe corner."""
from __future__ import annotations

import threading


class StoppedError(RuntimeError):
    pass


class StopController:
    def __init__(self, events=None, audit=None):
        self._flag = threading.Event()
        self._callbacks = []
        self.events, self.audit = events, audit
        self.reason = ""

    @property
    def stopped(self) -> bool:
        return self._flag.is_set()

    def trigger(self, reason: str = "user"):
        first = not self._flag.is_set()
        self.reason = reason
        self._flag.set()
        for cb in list(self._callbacks):
            try:
                cb(reason)
            except Exception:
                pass
        if first:
            if self.audit:
                self.audit.record("emergency_stop", reason=reason)
            if self.events:
                self.events.emit("stopped", reason=reason)

    def reset(self):
        if self._flag.is_set():
            self._flag.clear()
            self.reason = ""
            if self.audit:
                self.audit.record("stop_reset")
            if self.events:
                self.events.emit("resumed")

    def check(self):
        if self._flag.is_set():
            raise StoppedError(f"stopped: {self.reason}")

    def wait(self, timeout: float) -> bool:
        return self._flag.wait(timeout)

    def on_stop(self, cb):
        self._callbacks.append(cb)
        return cb


_VK = {**{chr(c): c for c in range(0x41, 0x5B)}, **{str(d): 0x30 + d for d in range(10)},
       "pause": 0x13, "end": 0x23, "home": 0x24, "esc": 0x1B, "f12": 0x7B, "f11": 0x7A, "f10": 0x79}


def parse_hotkey(spec: str) -> tuple[int, int]:
    mods, vk = 0, 0
    for part in spec.lower().split("+"):
        part = part.strip()
        if part in ("ctrl", "control"):
            mods |= 0x2
        elif part == "alt":
            mods |= 0x1
        elif part == "shift":
            mods |= 0x4
        elif part in ("win", "super"):
            mods |= 0x8
        else:
            vk = _VK.get(part.upper() if len(part) == 1 else part, 0)
    if not vk:
        raise ValueError(f"bad hotkey: {spec}")
    return mods | 0x4000, vk  # MOD_NOREPEAT


class WindowsHotkey(threading.Thread):
    """Registers a system-wide hotkey with RegisterHotKey and triggers the stop controller."""

    def __init__(self, stop: StopController, spec: str = "ctrl+alt+shift+x"):
        super().__init__(daemon=True, name="wonba-hotkey")
        self.stop_ctl, self.spec = stop, spec
        self.thread_id = None
        self.registered = threading.Event()
        self.error = ""

    def run(self):
        import ctypes
        from ctypes import wintypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self.thread_id = kernel32.GetCurrentThreadId()
        mods, vk = parse_hotkey(self.spec)
        if not user32.RegisterHotKey(None, 0xB0B, mods, vk):
            self.error = f"RegisterHotKey failed ({ctypes.GetLastError()})"
            self.registered.set()
            return
        self.registered.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    self.stop_ctl.trigger("hotkey " + self.spec)
        finally:
            user32.UnregisterHotKey(None, 0xB0B)

    def shutdown(self):
        if self.thread_id:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)  # WM_QUIT
