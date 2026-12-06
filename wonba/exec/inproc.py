"""In-process Python execution for hosts that cannot spawn processes (iOS/iPadOS embedded Python).

The code really runs (exec in a worker thread); stdout/stderr of that thread are captured live.
Stop/timeout is cooperative: a trace function raises KeyboardInterrupt at the next line executed.
Blocking C calls (e.g. a long time.sleep) cannot be interrupted; the thread is then abandoned (exit 137).
"""
from __future__ import annotations

import io
import os
import sys
import threading
import time
import traceback

_lock = threading.Lock()
_cwd_lock = threading.Lock()


class _ThreadRouter(io.TextIOBase):
    def __init__(self, original):
        self._orig = original
        self._sinks = {}

    def register(self, tid, fn):
        self._sinks[tid] = fn

    def unregister(self, tid):
        self._sinks.pop(tid, None)

    def write(self, s):
        fn = self._sinks.get(threading.get_ident())
        if fn is not None:
            fn(s)
            return len(s)
        return self._orig.write(s)

    def flush(self):
        try:
            self._orig.flush()
        except Exception:
            pass

    @property
    def encoding(self):
        return "utf-8"

    def isatty(self):
        return False


def _routers():
    with _lock:
        if not isinstance(sys.stdout, _ThreadRouter):
            sys.stdout = _ThreadRouter(sys.stdout)
        if not isinstance(sys.stderr, _ThreadRouter):
            sys.stderr = _ThreadRouter(sys.stderr)
        return sys.stdout, sys.stderr


def run_python(code: str, cwd: str | None = None, timeout: float | None = None, stop_event=None,
               on_output=None, grace: float = 3.0) -> tuple[int, str]:
    """Execute `code` as __main__ in this process. Returns (exit_code, output).
    exit codes: 0 ok, 1 exception, 124 timeout, 130 stopped, 137 abandoned (blocked in native code)."""
    out_router, err_router = _routers()
    chunks: list[str] = []
    state = {"code": 0, "reason": ""}
    deadline = time.time() + timeout if timeout else None

    def emit(s):
        chunks.append(s)
        if on_output:
            try:
                on_output(s)
            except Exception:
                pass

    def tracer(frame, event, arg):
        if stop_event is not None and stop_event.is_set():
            state["reason"] = "stopped"
            raise KeyboardInterrupt("stopped")
        if deadline and time.time() > deadline:
            state["reason"] = "timeout"
            raise KeyboardInterrupt("timeout")
        return tracer

    def target():
        tid = threading.get_ident()
        out_router.register(tid, emit)
        err_router.register(tid, emit)
        try:
            with _cwd_lock:
                old = os.getcwd()
                if cwd:
                    os.chdir(cwd)
                try:
                    sys.settrace(tracer)
                    exec(compile(code, "<wonba>", "exec"), {"__name__": "__main__", "__builtins__": __builtins__})
                finally:
                    sys.settrace(None)
                    os.chdir(old)
        except SystemExit as e:
            c = e.code
            if c is None:
                state["code"] = 0
            elif isinstance(c, int):
                state["code"] = c
            else:
                emit(f"{c}\n")
                state["code"] = 1
        except KeyboardInterrupt:
            state["code"] = 124 if state["reason"] == "timeout" else 130
        except BaseException:  # noqa: BLE001 - report like the interpreter would
            emit(traceback.format_exc())
            state["code"] = 1
        finally:
            out_router.unregister(tid)
            err_router.unregister(tid)

    th = threading.Thread(target=target, daemon=True, name="wonba-inproc")
    th.start()
    stop_seen = None
    while th.is_alive():
        th.join(0.1)
        if not th.is_alive():
            break
        now = time.time()
        if deadline and now > deadline + grace:
            return 137, "".join(chunks)
        if stop_event is not None and stop_event.is_set():
            stop_seen = stop_seen or now
            if now - stop_seen > grace:
                return 137, "".join(chunks)
    return state["code"], "".join(chunks)
