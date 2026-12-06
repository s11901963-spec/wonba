"""In-process event bus. Every UI update comes from a real event emitted by the engine."""
from __future__ import annotations

import threading
import time
from collections import deque


class EventBus:
    def __init__(self, maxlen: int = 20000):
        self._events: deque = deque(maxlen=maxlen)
        self._seq = 0
        self._cond = threading.Condition()
        self._listeners = []

    def emit(self, type_: str, **data) -> dict:
        with self._cond:
            self._seq += 1
            ev = {"seq": self._seq, "ts": time.time(), "type": type_, **data}
            self._events.append(ev)
            self._cond.notify_all()
        for fn in list(self._listeners):
            try:
                fn(ev)
            except Exception:
                pass
        return ev

    def subscribe(self, fn):
        self._listeners.append(fn)
        return fn

    def unsubscribe(self, fn):
        if fn in self._listeners:
            self._listeners.remove(fn)

    @property
    def last_seq(self) -> int:
        return self._seq

    def since(self, seq: int, timeout: float | None = None, types: set | None = None) -> list:
        """Return events with seq > `seq`; wait up to `timeout` seconds if none."""
        deadline = None if timeout is None else time.time() + timeout
        with self._cond:
            while True:
                out = [e for e in self._events if e["seq"] > seq and (not types or e["type"] in types)]
                if out or timeout is None:
                    return out
                remaining = deadline - time.time()
                if remaining <= 0:
                    return []
                self._cond.wait(remaining)
