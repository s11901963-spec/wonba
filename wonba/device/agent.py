"""Desktop device agent: links this computer to a WONBA account and executes tasks sent from the web.

Outbound only: HTTP long-poll to the server (reconnects with backoff); no inbound port is opened.
Tasks run in the local engine (same approvals, audit log, undo and emergency stop as the local UI).
Approvals are forwarded to the web workspace; with `local_approve` the person at this computer can answer too.
"""
from __future__ import annotations

import json
import os
import platform
import queue
import random
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

FORWARD = {"term_start", "term_output", "term_exit", "tool_start", "tool_end", "assistant_message", "assistant_delta",
           "task_step", "task_status", "file_changed", "download_progress", "undo_recorded", "stopped"}
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


INVENTORY_EVERY = 300          # seconds between snapshots
TIERS = ("strong", "medium", "light")


def build_inventory(app) -> dict:
    """Snapshot of what really exists on this computer, for the web pages. Never includes keys, key names, URLs or
    file contents: skills, code projects, optional PM summary and model providers (kind/local/tier only)."""
    try:
        from .. import __version__ as engine
    except Exception:  # noqa: BLE001
        engine = ""
    inv = {"engine": engine, "os": f"{platform.system()} {platform.release()}", "skills": [], "projects": [], "models": []}
    try:
        for s in (app.skills.list() if getattr(app, "skills", None) else []):
            inv["skills"].append({"name": s["name"], "title": s.get("title", ""), "enabled": bool(s.get("enabled")),
                                  "source": "builtin" if s.get("builtin") else "user", "description": s.get("description", "")[:300]})
    except Exception:  # noqa: BLE001
        pass
    try:
        for p in (app.projects.list() if getattr(app, "projects", None) else []):
            inv["projects"].append({k: p.get(k) for k in ("name", "path", "kind", "description", "status", "updated")})
    except Exception:  # noqa: BLE001
        pass
    pm = getattr(app, "pm", None)
    if pm is not None:
        try:
            for fn in ("inventory", "summary", "snapshot"):
                if callable(getattr(pm, fn, None)):
                    data = getattr(pm, fn)()
                    if isinstance(data, dict):
                        inv["pm"] = {"projects": data.get("projects") or [], "tasks": data.get("tasks") or []}
                    break
        except Exception:  # noqa: BLE001
            pass
    try:
        for m in (app.models.list() if getattr(app, "models", None) else []):
            from ..llm.providers import _is_local
            model = str(m.get("model") or "")
            tier = m.get("tier") or (model[6:] if model.startswith("wonba-") else None)
            inv["models"].append({"id": m["id"], "kind": m.get("kind", ""), "local": m["id"] != "wonba-server" and _is_local(m.get("base_url", "")),
                                  "tier": tier if tier in TIERS else None, "default": bool(m.get("default")),
                                  "enabled": m.get("enabled", True) is not False, "key_set": bool(m.get("key_set"))})
    except Exception:  # noqa: BLE001
        pass
    return json.loads(json.dumps(inv, default=str))


class DeviceHttpError(Exception):
    def __init__(self, status: int, data: dict):
        super().__init__(f"HTTP {status}: {data.get('error') or data}")
        self.status, self.data = status, data


class Http:
    def __init__(self, server: str, token: str = ""):
        self.base = server.rstrip("/")
        self.token = token
        host = urllib.parse.urlsplit(self.base).hostname or ""
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if host in LOOPBACK \
            else urllib.request.build_opener()

    def call(self, method: str, path: str, body=None, timeout: float = 40) -> dict:
        data = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "User-Agent": "WONBA-Device/1"})
        if self.token:
            req.add_header("Authorization", "Device " + self.token)
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                payload = json.loads(e.read().decode("utf-8") or "{}")
            except Exception:
                payload = {"error": str(e)}
            raise DeviceHttpError(e.code, payload) from None


# ------------------------------------------------------------------ pairing / local identity
def device_file(data_dir) -> Path:
    return Path(data_dir) / "device.json"


def load_identity(data_dir) -> dict | None:
    try:
        return json.loads(device_file(data_dir).read_text(encoding="utf-8"))
    except Exception:
        return None


def _check_server(server: str, insecure: bool):
    u = urllib.parse.urlsplit(server)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("server must be an http(s) URL")
    if u.scheme == "http" and u.hostname not in LOOPBACK and not insecure:
        raise ValueError("refusing plain http to a remote server (the device token would travel unencrypted); "
                         "use https or --insecure")


def pair(server: str, code: str, name: str, data_dir, insecure: bool = False) -> dict:
    _check_server(server, insecure)
    res = Http(server).call("POST", "/api/device/pair",
                            {"code": code, "name": name or platform.node(), "os": f"{platform.system()} {platform.release()}"})
    ident = {"server": server.rstrip("/"), "device_id": res["device_id"], "token": res["token"],
             "name": name or platform.node(), "paired_at": time.time()}
    p = device_file(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(ident), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, p)
    return {"device_id": ident["device_id"], "server": ident["server"], "name": ident["name"]}


def unpair(data_dir) -> dict:
    ident = load_identity(data_dir)
    if not ident:
        return {"ok": False, "error": "this computer is not paired"}
    remote = "ok"
    try:
        Http(ident["server"], ident["token"]).call("POST", "/api/device/unpair", {})
    except Exception as e:  # noqa: BLE001
        remote = f"server not reached ({e}); the token was deleted locally, revoke the device from the website too"
    device_file(data_dir).unlink(missing_ok=True)
    return {"ok": True, "remote": remote}


# ------------------------------------------------------------------ the agent
class DeviceAgent:
    def __init__(self, app, server: str, token: str, local_approve: bool = False, poll_wait: float = 25,
                 log=None):
        self.app, self.http = app, Http(server, token)
        self.local_approve, self.poll_wait = local_approve, poll_wait
        self.log = log or (lambda *a: None)
        self.tasks: queue.Queue = queue.Queue()
        self.outq: queue.Queue = queue.Queue()
        self.current = None
        self.cancelled = False
        self.paused = threading.Event()
        self.suspended: list = []
        self.halt = threading.Event()
        self.exit_reason = ""
        self._prev_interactive = app.approvals.interactive
        self._link_server_model(server, token)
        app.approvals.interactive = self._approve
        app.events.subscribe(self._on_event)
        orig = app.executor.execute

        def gated(*a, **kw):                      # pause point between tool calls
            while self.paused.is_set() and not self.cancelled and not self.halt.is_set():
                time.sleep(0.1)
            return orig(*a, **kw)
        app.executor.execute = gated

    # ---- events → server (batched)
    def _on_event(self, ev):
        tid = self.current
        if tid and ev.get("type") in FORWARD:
            data = {k: v for k, v in ev.items() if k not in ("seq", "type")}
            self.outq.put({"task_id": tid, "type": ev["type"], "data": data})

    def _flush(self):
        batch = []
        while len(batch) < 300:
            try:
                ev = self.outq.get_nowait()
            except queue.Empty:
                break
            last = batch[-1] if batch else None
            if (last and ev["type"] == "term_output" and last["type"] == "term_output"
                    and last["task_id"] == ev["task_id"]
                    and last["data"].get("session_id") == ev["data"].get("session_id")
                    and len(last["data"].get("data", "")) < 16000):
                last["data"]["data"] = last["data"].get("data", "") + ev["data"].get("data", "")
                continue
            batch.append(ev)
        if batch:
            for attempt in range(5):
                try:
                    self.http.call("POST", "/api/device/events", {"events": batch})
                    break
                except DeviceHttpError as e:
                    if e.status in (401, 404):
                        break
                    time.sleep(0.5 * (attempt + 1))
                except Exception:  # noqa: BLE001
                    time.sleep(0.5 * (attempt + 1))
        return len(batch)

    def _sender(self):
        while not self.halt.is_set():
            if not self._flush():
                time.sleep(0.2)
        self._flush()

    def _status(self, tid, status, result=None):
        self._flush()
        body = {"status": status}
        if result is not None:
            body["result"] = result
        for attempt in range(5):
            try:
                return self.http.call("POST", f"/api/device/tasks/{tid}/status", body)
            except DeviceHttpError:
                return None
            except Exception:  # noqa: BLE001
                time.sleep(0.5 * (attempt + 1))

    # ---- approvals forwarded to the web workspace
    def _approve(self, req):
        tid = self.current
        if not tid:
            return (False, "once")
        try:
            aid = self.http.call("POST", "/api/device/approvals", {"task_id": tid, "request": req.to_dict()})["id"]
        except Exception as e:  # noqa: BLE001
            self.log(f"approval could not reach the server: {e}")
            return (False, "once")
        local = {}
        if self.local_approve and sys.stdin and sys.stdin.isatty():
            def ask():
                try:
                    ans = input(f"\n⚠ {req.summary}\n  موافقة؟ [y/N] ").strip().lower()
                    local["v"] = ans in ("y", "yes", "نعم", "ن")
                except Exception:
                    pass
            threading.Thread(target=ask, daemon=True).start()
        while not self.halt.is_set():
            if self.cancelled:
                return (False, "once")
            if "v" in local:
                try:
                    self.http.call("POST", f"/api/device/approvals/{aid}", {"approve": local["v"]})
                except Exception:  # noqa: BLE001
                    pass
                return (local["v"], "once")
            try:
                st = self.http.call("GET", f"/api/device/approvals/{aid}?wait=5", timeout=20)["status"]
            except Exception:  # noqa: BLE001
                time.sleep(1)
                continue
            if st != "pending":
                return (st == "approved", "once")
        return (False, "once")

    # ---- inventory snapshot (skills, projects, model providers) for the web pages
    def push_inventory(self) -> bool:
        try:
            self.http.call("POST", "/api/devices/inventory", build_inventory(self.app), timeout=30)
            return True
        except Exception as e:  # noqa: BLE001
            self.log(f"inventory not sent: {type(e).__name__}")
            return False

    def _inventory_loop(self):
        while not self.halt.is_set():
            self.push_inventory()
            if self.halt.wait(INVENTORY_EVERY):
                break

    # ---- controls
    def _procs(self):
        try:
            import psutil
        except Exception:
            return []
        out = []
        for s in self.app.terminal.sessions() if self.app.terminal else []:
            if s.get("status") == "running" and s.get("pid"):
                try:
                    p = psutil.Process(s["pid"])
                    out += [p] + p.children(recursive=True)
                except Exception:
                    pass
        return out

    def _control(self, ctl):
        if ctl.get("task_id") != self.current:
            return
        act = ctl.get("action")
        if act in ("stop", "cancel"):
            self.cancelled = True
            self._resume_procs()
            self.paused.clear()
            self.app.stop.trigger("remote " + act)
        elif act == "pause" and not self.paused.is_set():
            self.paused.set()
            for p in self._procs():
                try:
                    p.suspend()
                    self.suspended.append(p)
                except Exception:
                    pass
            self._status(self.current, "PAUSED")
        elif act == "resume" and self.paused.is_set():
            self._resume_procs()
            self.paused.clear()
            self._status(self.current, "RUNNING")

    def _resume_procs(self):
        for p in self.suspended:
            try:
                p.resume()
            except Exception:
                pass
        self.suspended = []

    def _link_server_model(self, server: str, token: str):
        """Make the platform server the engine's model provider (OpenAI-compatible gateway, device token as key)."""
        m = getattr(self.app, "models", None)
        if m is None:
            return
        base = server.rstrip("/") + "/api/ai/v1"
        if "wonba-server" not in {p["id"] for p in m.list()}:
            m.add("wonba-server", "custom", base, "wonba-strong", paid=False)
        else:
            m.update("wonba-server", base_url=base)
        m.set_key("wonba-server", token)
        m.set_default("wonba-server")
        self.app.llm = m.client("chat")

    def _use_tier(self, tier: str):
        m = getattr(self.app, "models", None)
        if m is not None and tier in ("strong", "medium", "light") and "wonba-server" in {p["id"] for p in m.list()}:
            m.update("wonba-server", model=f"wonba-{tier}")
            if m._cfg().get("default") == "wonba-server":
                self.app.llm = m.client("chat")

    # ---- execution
    def _execute(self, task):
        tid = task["id"]
        self.current, self.cancelled = tid, False
        self.paused.clear()
        text = task.get("text", "")
        self._use_tier(task.get("tier", "strong"))
        depth = task.get("depth", "careful")
        steps = {"fast": 40, "careful": 120, "deep": 1500}.get(depth, 120)
        self.app.settings.data.setdefault("agent", {})["max_steps"] = steps      # in memory, this run only
        if depth == "deep" and not text.startswith("/"):
            text = ("DEEP WORK MODE: the client asked for the best possible result and allows up to 8 hours. Plan in phases, "
                    "build thoroughly, test after every phase, fix every failure, polish, and verify everything before finishing.\n\n" + text)
        status, result = "FAILED", None
        try:
            if self.app.agent is None:
                raise RuntimeError("the local orchestrator is not available: " + str(self.app.module_errors.get("agent")))
            res = self.app.agent.direct(text) if text.startswith("/") else self.app.agent.run(text)
            st = (res or {}).get("status", "")
            status = "CANCELLED" if self.cancelled else {"completed": "COMPLETED", "unverified": "COMPLETED",
                                                         "stopped": "CANCELLED"}.get(st, "FAILED")
            result = {"engine_status": st, "verified": bool((res or {}).get("verified")),
                      "message": (res or {}).get("message", "")[:6000], "report": (res or {}).get("report")}
        except Exception as e:  # noqa: BLE001
            status = "CANCELLED" if self.cancelled else "FAILED"
            result = {"error": f"{type(e).__name__}: {e}"}
        finally:
            time.sleep(0.3)                       # let trailing terminal output reach the queue
            self._status(tid, status, result)
            self.current = None
            self._resume_procs()
            self.paused.clear()
            if self.app.stop.stopped:
                self.app.stop.reset()

    def _worker(self):
        while not self.halt.is_set():
            try:
                task = self.tasks.get(timeout=0.5)
            except queue.Empty:
                continue
            self._execute(task)

    def run_forever(self, stop_event: threading.Event | None = None) -> str:
        stop_event = stop_event or threading.Event()
        threads = [threading.Thread(target=self._sender, daemon=True, name="wonba-dev-send"),
                   threading.Thread(target=self._worker, daemon=True, name="wonba-dev-work"),
                   threading.Thread(target=self._inventory_loop, daemon=True, name="wonba-dev-inventory")]
        for t in threads:
            t.start()
        backoff = 1.0
        self.log("connected; waiting for tasks (outbound long-poll)")
        try:
            while not stop_event.is_set() and not self.halt.is_set():
                try:
                    res = self.http.call("GET", f"/api/device/poll?wait={self.poll_wait}", timeout=self.poll_wait + 15)
                    backoff = 1.0
                except DeviceHttpError as e:
                    if e.status == 401:
                        self.exit_reason = "revoked"
                        self.log("the server rejected this device (revoked or token invalid); stopping")
                        break
                    res = None
                except Exception as e:  # noqa: BLE001  (network down: reconnect with backoff)
                    self.log(f"connection lost ({type(e).__name__}); retrying in {backoff:.0f}s")
                    res = None
                if res is None:
                    stop_event.wait(backoff + random.random())
                    backoff = min(backoff * 2, 60)
                    continue
                for ctl in res.get("controls", []):
                    self._control(ctl)
                for task in res.get("tasks", []):
                    self.tasks.put(task)
        finally:
            if self.current:
                self.cancelled = True
                self.app.stop.trigger("device agent shutting down")
            self.halt.set()
            for t in threads:
                t.join(5)
            self.app.events.unsubscribe(self._on_event)
            self.app.approvals.interactive = self._prev_interactive
        self.exit_reason = self.exit_reason or "stopped"
        return self.exit_reason
