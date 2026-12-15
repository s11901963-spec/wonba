"""Local web UI server: stdlib HTTP + Server-Sent Events. Bound to 127.0.0.1, token protected."""
from __future__ import annotations

import json
import mimetypes
import hashlib
import os
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import __version__
from ..core.redact import redact
from ..core.risk import assess_path, norm_path

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 2 * 1024 * 1024
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
       "connect-src 'self'; frame-src http://127.0.0.1:* http://localhost:*; object-src 'none'; base-uri 'none'; "
       "form-action 'self'; frame-ancestors 'none'")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("font/woff2", ".woff2")

ROUTES: list = []


def route(method: str, pattern: str):
    def deco(fn):
        ROUTES.append((method, re.compile(pattern), fn))
        return fn
    return deco


class ModuleMissing(Exception):
    pass


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class UIServer:
    def __init__(self, app, host: str | None = None, port: int | None = None, token: str | None = None):
        self.app = app
        self.host = host or app.settings.get("ui.host", "127.0.0.1")
        self.port = app.settings.get("ui.port", 8765) if port is None else port
        self.token = token or secrets.token_urlsafe(24)
        self.preview_token = secrets.token_urlsafe(18)    # only opens previews, never the API
        self.preview_roots: dict[str, Path] = {}
        self.httpd = None
        self._closing = False

    def start(self):
        handler = type("WonbaHandler", (_Handler,), {"ui": self})
        try:
            self.httpd = _Server((self.host, self.port), handler)
        except OSError:
            if self.port == 0:
                raise
            self.httpd = _Server((self.host, 0), handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.25},
                         daemon=True, name="wonba-ui").start()
        self.app.audit.record("ui_start", host=self.host, port=self.port)
        evo = getattr(self.app, "evolution", None)
        if evo is not None and hasattr(evo, "start_schedule"):
            evo.start_schedule()
        sk = getattr(self.app, "skills", None)
        if sk is not None and hasattr(sk, "start_monitoring"):
            sk.start_monitoring()                     # skill monitor (wonba/skills/monitor.py)
        return self

    @property
    def base(self) -> str:
        h = "127.0.0.1" if self.host in ("", "0.0.0.0", "127.0.0.1") else self.host
        return f"http://{h}:{self.port}"

    @property
    def url(self) -> str:
        return f"{self.base}/?token={self.token}"

    def allowed_hosts(self) -> set:
        p = self.port
        return {f"127.0.0.1:{p}", f"localhost:{p}", f"[::1]:{p}", f"{self.host}:{p}"}

    def stop(self):
        self._closing = True
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()


class _Handler(BaseHTTPRequestHandler):
    server_version = "WONBA"
    sys_version = ""
    ui: UIServer = None

    def log_message(self, fmt, *args):  # keep the console clean; the audit log is the record
        pass

    # ------------------------------------------------------------------ plumbing
    @property
    def app(self):
        return self.ui.app

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._send(405, b"method not allowed", "text/plain")

    do_DELETE = do_PATCH = do_PUT

    # ---- cross-origin bridge: the hosted WONBA site (GitHub Pages) may drive this engine WITH the token
    def _remote_origin(self) -> str:
        import fnmatch
        origin = (self.headers.get("Origin") or "").strip()
        if not origin or not self._host_ok():
            return ""
        pats = self.app.settings.get("ui.allowed_origins", ["https://s11901963-spec.github.io"]) or []
        return origin if any(fnmatch.fnmatch(origin.lower(), str(pt).lower()) for pt in pats) else ""

    def _cors(self):
        o = self._remote_origin()
        if o:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Private-Network", "true")

    def do_OPTIONS(self):
        o = self._remote_origin()
        self.send_response(204 if o else 403)
        if o:
            self._cors()
            self.send_header("Access-Control-Allow-Headers", "X-WONBA-Token, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _sec_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)

    def _send(self, code: int, body: bytes, ctype: str, cache: bool = False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=300" if cache else "no-store")
        self._cors()
        self._sec_headers()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "").lower() in {h.lower() for h in self.ui.allowed_hosts()}

    def _token_ok(self, q: dict) -> bool:
        tok = self.headers.get("X-WONBA-Token") or (q.get("token") or [""])[0]
        return bool(tok) and secrets.compare_digest(tok, self.ui.token)

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True          # non-browser client (CLI, tests); token still required
        return origin.lower() in {f"http://{h.lower()}" for h in self.ui.allowed_hosts()} or bool(self._remote_origin())

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("request body too large")
        raw = self.rfile.read(n) if n else b""
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON object expected")
        return data

    def _dispatch(self, method: str):
        try:
            if not self._host_ok():
                return self._json(403, {"ok": False, "error": "host not allowed"})
            parts = urllib.parse.urlsplit(self.path)
            path, q = parts.path, urllib.parse.parse_qs(parts.query)
            if not path.startswith("/api/"):
                if method != "GET":
                    return self._send(405, b"method not allowed", "text/plain")
                return self._static(path)
            if path.startswith("/api/pair/"):                    # quick link: no token yet, only the WONBA site, and the user decides in the app
                if not self._remote_origin():
                    return self._json(403, {"ok": False, "error": "only the WONBA site may ask to link"})
            elif not self._token_ok(q):
                return self._json(401, {"ok": False, "error": "missing or invalid token"})
            if method == "POST" and not self._origin_ok():
                return self._json(403, {"ok": False, "error": "cross-origin request refused"})
            body = self._body() if method == "POST" else {}
            for m, rx, fn in ROUTES:
                if m == method:
                    mm = rx.fullmatch(path)
                    if mm:
                        res = fn(self, q, body, *mm.groups())
                        if res is not None:
                            code = res.pop("_status", 200) if isinstance(res, dict) else 200
                            self._json(code, res)
                        return
            return self._json(404, {"ok": False, "error": "not found"})
        except ModuleMissing as e:
            self._json(503, {"ok": False, "error": str(e)})
        except PermissionError as e:
            self._json(403, {"ok": False, "error": str(e)})
        except (ValueError, KeyError) as e:
            self._json(400, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:  # noqa: BLE001
            try:
                self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
            except Exception:
                pass

    def _preview(self, path: str):
        """/preview/<preview token>/<root id>/<file>: a project's or a design's own files, shown in the app's frames.
        Sandboxed (no access to the app or its API) and limited to the folder the user opened."""
        parts = path.split("/", 4)
        if len(parts) < 4 or not secrets.compare_digest(parts[2], self.ui.preview_token):
            return self._send(404, b"not found", "text/plain")
        root = self.ui.preview_roots.get(parts[3])
        rel = urllib.parse.unquote(parts[4]) if len(parts) > 4 and parts[4] else "index.html"
        if root is None:
            return self._send(404, b"not found", "text/plain")
        f = (root / rel).resolve()
        if f.is_dir():
            f = f / "index.html"
        if root != f and root not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        body = f.read_bytes()
        self.send_response(200)
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-forms allow-popups allow-modals; "
                                                    "frame-ancestors 'self'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _static(self, path: str):
        if path.startswith("/preview/"):
            return self._preview(path)
        if path in ("/", "/index.html"):
            f = STATIC / "index.html"
        elif path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        elif path.startswith("/static/"):
            f = (STATIC / urllib.parse.unquote(path[len("/static/"):])).resolve()
            if STATIC not in f.parents:
                return self._send(404, b"not found", "text/plain")
        else:
            return self._send(404, b"not found", "text/plain")
        if not f.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype, cache=f.name != "index.html")

    def mod(self, name: str):
        obj = getattr(self.app, name, None)
        if obj is None:
            raise ModuleMissing(f"module '{name}' is not available: {self.app.module_errors.get(name, 'not loaded')}")
        return obj


def _bg(fn, *a):
    threading.Thread(target=fn, args=a, daemon=True).start()


def _int(q, key, default):
    try:
        return int((q.get(key) or [default])[0])
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------- status & events
@route("GET", r"/api/status")
def _status(h, q, b):
    app = h.app
    st = app.status()
    st.update({"ok": True, "version": __version__, "seq": app.events.last_seq,
               "pending_approvals": len(app.approvals.pending()), "stop_reason": app.stop.reason,
               "llm": {"base_url": app.settings.get("llm.base_url"), "model": app.settings.get("llm.model"),
                       "has_key": bool(app.settings.get("llm.api_key")), "client": app.llm is not None}})
    return st


@route("GET", r"/api/events")
def _events(h, q, b):
    app = h.app
    since = _int(q, "since", 0)
    lei = h.headers.get("Last-Event-ID")
    if lei and lei.isdigit():
        since = int(lei)
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream; charset=utf-8")
    h.send_header("Cache-Control", "no-store")
    h.send_header("X-Accel-Buffering", "no")
    h._cors()
    h._sec_headers()
    h.end_headers()
    h.wfile.write(b"retry: 1500\n\n")
    h.wfile.flush()
    last = since
    while not h.ui._closing:
        evs = app.events.since(last, timeout=10)
        if not evs:
            h.wfile.write(b": ping\n\n")
            h.wfile.flush()
            continue
        out = []
        for e in evs:
            last = e["seq"]
            out.append(f"id: {e['seq']}\ndata: {json.dumps(e, ensure_ascii=False, default=str)}\n\n")
        h.wfile.write("".join(out).encode("utf-8"))
        h.wfile.flush()
    return None


@route("GET", r"/api/doctor")
def _doctor(h, q, b):
    from .doctor import doctor
    return doctor(h.app, check_llm=(q.get("llm") or ["1"])[0] != "0")


@route("GET", r"/api/tools")
def _tools(h, q, b):
    return {"ok": True, "tools": [{"name": t.name, "group": t.group, "description": t.description,
                                   "network": t.network, "platforms": list(t.platforms)}
                                  for t in h.app.tools.list()]}


# ---------------------------------------------------------------------- chat & control
@route("POST", r"/api/chat")
def _chat(h, q, b):
    app = h.app
    msg = str(b.get("message") or "").strip()
    if not msg:
        raise ValueError("empty message")
    agent = h.mod("agent")
    app.audit.record("user_message", text=msg[:4000], via="ui")
    app.events.emit("user_message", text=msg)
    mem = getattr(app, "memory", None)  # System 1 hook: record message + (re)arm the idle memory-analysis timer
    if mem is not None:
        mem.on_user_message(str(b.get("conversation_id") or "default"), msg, role="user")
    if msg.startswith("/"):
        def work():
            try:
                res = agent.direct(msg)
            except Exception as e:  # noqa: BLE001
                res = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            app.events.emit("direct_result", line=msg, result=res)
        _bg(work)
        return {"ok": True, "mode": "direct"}
    return {"ok": True, "mode": "agent", "task_id": agent.submit(msg, level=str(b.get("level") or ""))}


# ---------------------------------------------------------------------- memory interface (System 1.6 / System 6)
@route("GET", r"/api/memory/items")
def _mem_items(h, q, b):
    mem = h.mod("memory")
    return {"ok": True, "items": mem.list_items(project=(q.get("project") or [None])[0],
                                                category=(q.get("category") or [None])[0]),
           "auto_collect": mem.auto_collect_enabled()}


@route("GET", r"/api/memory/items/(?P<id>[^/]+)/history")
def _mem_item_history(h, q, b, id):
    return {"ok": True, "history": h.mod("memory").item_history(id)}


@route("POST", r"/api/memory/items/(?P<id>[^/]+)/correct")
def _mem_correct(h, q, b, id):
    ok = h.mod("memory").correct_item(id, str(b.get("content") or ""))
    return {"ok": ok}


@route("POST", r"/api/memory/items/(?P<id>[^/]+)/pin")
def _mem_pin(h, q, b, id):
    return {"ok": h.mod("memory").pin_item(id, bool(b.get("pinned", True)))}


@route("POST", r"/api/memory/items/(?P<id>[^/]+)/delete")
def _mem_delete(h, q, b, id):
    return {"ok": h.mod("memory").delete_item(id, hard=bool(b.get("hard", True)))}


@route("POST", r"/api/memory/toggle")
def _mem_toggle(h, q, b):
    mem = h.mod("memory")
    mem.set_auto_collect(bool(b.get("enabled", True)))
    return {"ok": True, "auto_collect": mem.auto_collect_enabled()}


@route("POST", r"/api/memory/analyze")
def _mem_analyze(h, q, b):
    return h.mod("memory").analyze_now(str(b.get("conversation_id") or "default"))


@route("GET", r"/api/memory/activity")
def _mem_activity(h, q, b):
    return {"ok": True, "activity": h.mod("memory").recent_activity(int(_int(q, "limit", 30)))}


# ---------------------------------------------------------------------- first run: a working model in one click
_SETUP = {"state": "idle", "step": "", "error": "", "tier": ""}
_SETUP_LOCK = threading.Lock()
_CLOUD = {"tried": 0.0, "trying": False}


def _model_ready(app) -> bool:
    try:
        return bool(app.llm is not None and app.llm.available)
    except Exception:  # noqa: BLE001
        return False


def _cloud_try(app):
    try:
        app.models.connect_cloud()
    finally:
        _CLOUD["trying"] = False


def _setup_local_job(app, tiers):
    """Download the llama.cpp engine and one free open model, then make it this app's model (asks before downloading)."""
    m = app.models
    emb = m.embedded
    try:
        if emb.runtime_binary() is None:
            r = emb.install_runtime()
            if not r.get("ok"):
                raise RuntimeError(r.get("error") or "engine download failed")
        for tier in tiers:                       # the strongest the computer can hold (ماكس), then the next one (قوي)
            _SETUP.update(step="model", tier=tier)
            if tier not in emb.installed():
                r = emb.install_model(tier)
                if not r.get("ok"):
                    raise RuntimeError(r.get("error") or "model download failed")
        _SETUP.update(step="start")
        m.register_embedded()
        m.set_default("embedded")
        app.llm = m.client("chat")
        emb.ensure_running(tiers[0])
        _SETUP.update(state="done", step="")
        app.events.emit("providers_changed")
    except Exception as e:  # noqa: BLE001
        _SETUP.update(state="failed", error=f"{e}"[:400])


@route("GET", r"/api/setup")
def _setup_status(h, q, b):
    app, m = h.app, h.app.models
    ready = _model_ready(app)
    if (m is not None and not ready and app.settings.get("cloud.auto", True) and not m.cloud_status()["connected"]
            and not _CLOUD["trying"] and time.time() - _CLOUD["tried"] > 300 and _SETUP["state"] != "running"):
        _CLOUD.update(tried=time.time(), trying=True)        # the server's published address: the website's API
        _bg(_cloud_try, app)
    out = {"ok": True, "ready": ready, "job": dict(_SETUP), "cloud_trying": _CLOUD["trying"]}
    if m is None:
        return out
    cfg = m._cfg()
    d = cfg.get("default") or ""
    out["provider"] = {"id": d, "kind": (cfg["items"].get(d) or {}).get("kind", "")}
    out["cloud"] = m.cloud_status()
    st = m.embedded.status()
    out["local"] = {"recommended": st["recommended_tier"], "recommended_pair": st["recommended_pair"], "ram_gb": st["ram_gb"], "installed": sorted(st["models"]),
                    "runtime": st["runtime"]["installed"], "progress": st["progress"],
                    "catalog": {t: {"label": c["label"], "size_gb": c["size_gb"]} for t, c in st["catalog"].items()}}
    return out


@route("POST", r"/api/setup/local")
def _setup_local(h, q, b):
    app, m = h.app, h.app.models
    if m is None:
        raise ModuleMissing("models")
    from ..llm.embedded import CATALOG, best_two
    tier = str(b.get("tier") or "")
    if tier and tier not in CATALOG:
        raise ValueError("unknown model size")
    tiers = [tier] if tier else best_two(m.embedded.status()["ram_gb"])     # default: the best two this computer can hold
    with _SETUP_LOCK:
        if _SETUP["state"] == "running":
            return {"ok": True, "already_running": True, "tier": _SETUP["tier"]}
        _SETUP.update(state="running", step="runtime", error="", tier=tiers[0])
    _bg(_setup_local_job, app, tiers)
    return {"ok": True, "started": True, "tier": tiers[0], "tiers": tiers}


@route("POST", r"/api/setup/import")
def _setup_import(h, q, b):
    """Add a big model: a Hugging Face repo/file, a GitHub release link or your own https link (.gguf, split parts included)."""
    m = h.app.models
    if m is None:
        raise ModuleMissing("models")
    source = str(b.get("source") or "").strip()
    if not source or len(source) > 400:
        raise ValueError("source required")
    tier = str(b.get("tier") or "")
    _bg(lambda: m.embedded.import_url(source, tier, str(b.get("sha256") or "")))
    return {"ok": True, "started": True, "progress": "/api/setup"}


PAIRS: dict = {}


@route("GET", r"/api/pair/ping")
def _pair_ping(h, q, b):
    return {"ok": True, "wonba": True}


@route("POST", r"/api/pair/request")
def _pair_request(h, q, b):
    """The site asks to be linked: the app shows an approval with a 4-digit code that the site shows too; only an approval
    in the app releases the token, and only once."""
    from ..core.risk import Assessment
    origin = h._remote_origin()
    now = time.time()
    for k in [k for k, v in PAIRS.items() if now - v["t"] > 180]:
        PAIRS.pop(k, None)
    if any(v["status"] == "pending" for v in PAIRS.values()):
        raise ValueError("a link request is already waiting in the app")
    pid, code = secrets.token_hex(6), f"{secrets.randbelow(10000):04d}"
    PAIRS[pid] = {"status": "pending", "t": now, "token": ""}
    app, token = h.app, h.ui.token

    def wait():
        d = app.approvals.request("link_site", Assessment({"persistence"}, ["الموقع يطلب التحكم بهذا الجهاز"]),
                                  f"ربط الموقع بجهازك — تأكد أن الرمز في الموقع هو {code}", {"origin": origin, "code": code}, "pair")
        PAIRS[pid]["status"] = "approved" if d.approved else "denied"
        if d.approved:
            PAIRS[pid]["token"] = token
    threading.Thread(target=wait, daemon=True).start()
    return {"ok": True, "id": pid, "code": code}


@route("GET", r"/api/pair/status")
def _pair_status(h, q, b):
    v = PAIRS.get((q.get("id") or [""])[0])
    if v is None:
        return {"ok": False, "error": "unknown or expired request", "_status": 404}
    out = {"ok": True, "status": v["status"]}
    if v["status"] == "approved" and v["token"]:
        out["token"], v["token"] = v["token"], ""                  # handed over once
    return out


@route("POST", r"/api/setup/cloud")
def _setup_cloud(h, q, b):
    m = h.app.models
    if m is None:
        raise ModuleMissing("models")
    server = str(b.get("server") or "").strip()
    if server and not re.match(r"^https?://[\w.:-]+(/[\w./-]*)?$", server):
        raise ValueError("invalid server address")
    return m.connect_cloud(server)


@route("POST", r"/api/setup/cloud-login")
def _setup_cloud_login(h, q, b):
    m = h.app.models
    if m is None:
        raise ModuleMissing("models")
    return m.cloud_login(str(b.get("email") or ""), str(b.get("password") or ""))


@route("POST", r"/api/setup/cloud-logout")
def _setup_cloud_logout(h, q, b):
    m = h.app.models
    if m is None:
        raise ModuleMissing("models")
    return m.cloud_logout()


@route("POST", r"/api/setup/keys")
def _setup_keys(h, q, b):
    """The owner's own keys (OrcaRouter, Google): stored in the local secrets file only, never sent back."""
    m = h.app.models
    if m is None:
        raise ModuleMissing("models")
    one = str(b.get("key") or "").strip()
    if one:                                    # any provider: detected by format (or chosen), tested for real
        if not re.match(r"^[\w.\-]{16,300}$", one):
            raise ValueError("paste a valid key")
        res = m.connect_key(one, str(b.get("provider") or "").strip().lower())
        if res.get("ok"):
            h.app.llm = m.client("chat")
            h.app.events.emit("providers_changed")
        return res
    ok_key = lambda k: not k or re.match(r"^[\w.\-]{16,300}$", k)  # noqa: E731
    okey, gkey = str(b.get("orcarouter") or "").strip(), str(b.get("google") or "").strip()
    if not (okey or gkey) or not ok_key(okey) or not ok_key(gkey):
        raise ValueError("paste a valid key")
    res = m.connect(okey, gkey)
    if res.get("ok"):
        h.app.llm = m.client("chat")
    return {"ok": bool(res.get("ok")), "linked": res.get("linked", [])}


@route("POST", r"/api/setup/free")
def _setup_free(h, q, b):
    """One click, on purpose: link the free provider that needs no key (tested with a real chat first)."""
    m = h.app.models
    if m is None:
        raise ModuleMissing("models")
    res = m.connect_free()
    if res.get("ok"):
        h.app.llm = m.client("chat")
        h.app.events.emit("providers_changed")
    return res


@route("GET", r"/api/levels")
def _levels(h, q, b):
    m = h.app.models
    if m is None:
        from ..llm.levels import menu
        return {"ok": True, "levels": [{**x, "available": False, "served_by": ""} for x in menu()], "default": "medium"}
    return {"ok": True, "levels": m.levels(), "default": "medium"}


@route("POST", r"/api/stop")
def _stop(h, q, b):
    h.app.stop.trigger("ui stop button")
    return {"ok": True, "stopped": True}


@route("POST", r"/api/resume")
def _resume(h, q, b):
    h.app.stop.reset()
    return {"ok": True, "stopped": False}


@route("GET", r"/api/approvals")
def _approvals(h, q, b):
    return {"ok": True, "pending": h.app.approvals.pending()}


@route("POST", r"/api/approvals/([\w-]+)")
def _decide(h, q, b, rid):
    approve = b.get("approve")
    if not isinstance(approve, bool):
        raise ValueError("'approve' must be true or false")
    scope = "task" if b.get("scope") == "task" else "once"
    res = h.app.approvals.decide(rid, approve, scope, by="ui")
    if not res.get("ok"):
        res["_status"] = 404
    return res


# ---------------------------------------------------------------------- terminal
@route("GET", r"/api/terminal/sessions")
def _sessions(h, q, b):
    return {"ok": True, "sessions": h.mod("terminal").sessions()}


@route("POST", r"/api/terminal/shell")
def _shell(h, q, b):
    term = h.mod("terminal")
    res = term.open_shell(b.get("shell") or "auto", b.get("cwd") or str(h.app.workspace))
    h.app.audit.record("ui_open_shell", shell=b.get("shell") or "auto", session=res.get("session_id"))
    return {"ok": True, **res}


@route("POST", r"/api/terminal/run")
def _run(h, q, b):
    term = h.mod("terminal")
    cmd = str(b.get("command") or "").strip()
    if not cmd:
        raise ValueError("empty command")
    app = h.app
    app.audit.record("user_command", command=cmd, via="ui")

    def work():
        try:
            res = term.run(cmd, shell=b.get("shell") or "auto", cwd=b.get("cwd") or str(app.workspace),
                           title="ui", preapproved=False)
        except PermissionError as e:
            res = {"ok": False, "status": "refused", "error": str(e)}
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "status": "error", "error": f"{type(e).__name__}: {e}"}
        res = {k: v for k, v in res.items() if k != "output"}
        app.events.emit("ui_command_result", command=cmd, result=res)
    _bg(work)
    return {"ok": True, "accepted": True}


@route("POST", r"/api/terminal/([\w-]+)/input")
def _input(h, q, b, sid):
    data = str(b.get("data") or "")
    h.mod("terminal").write(sid, data)
    if "\r" in data or "\n" in data:
        h.app.audit.record("terminal_input", session=sid, data=data[:500])
    return {"ok": True}


@route("POST", r"/api/terminal/([\w-]+)/resize")
def _resize(h, q, b, sid):
    h.mod("terminal").resize(sid, int(b.get("cols") or 120), int(b.get("rows") or 32))
    return {"ok": True}


@route("POST", r"/api/terminal/([\w-]+)/kill")
def _kill(h, q, b, sid):
    res = h.mod("terminal").kill(sid, "ui")
    return res if isinstance(res, dict) else {"ok": True}


@route("GET", r"/api/terminal/([\w-]+)/output")
def _output(h, q, b, sid):
    res = h.mod("terminal").read(sid, _int(q, "offset", 0))
    return {"ok": True, **res}


@route("GET", r"/api/commands")
def _commands(h, q, b):
    return {"ok": True, "commands": h.mod("terminal").history(_int(q, "limit", 100))}


# ---------------------------------------------------------------------- files
def _readable(h, raw: str) -> Path:
    app = h.app
    a = assess_path(raw, "read", str(app.workspace), str(app.data_dir))
    if a.categories & {"credential", "wonba_state"}:
        app.audit.record("ui_blocked", path=raw, risk=a.to_dict())
        raise PermissionError("blocked: " + "; ".join(a.reasons))
    return Path(norm_path(raw))


@route("GET", r"/api/files")
def _files(h, q, b):
    p = _readable(h, (q.get("path") or [str(h.app.workspace)])[0] or str(h.app.workspace))
    if not p.exists():
        return {"ok": False, "error": "not found", "_status": 404}
    if p.is_file():
        st = p.stat()
        return {"ok": True, "path": str(p), "file": True, "size": st.st_size, "mtime": st.st_mtime}
    entries = []
    with os.scandir(p) as it:
        for e in it:
            try:
                st = e.stat()
                entries.append({"name": e.name, "path": str(Path(e.path)), "dir": e.is_dir(),
                                "size": st.st_size, "mtime": st.st_mtime})
            except OSError:
                continue
    entries.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    return {"ok": True, "path": str(p), "parent": str(p.parent), "entries": entries[:2000],
            "truncated": len(entries) > 2000}


@route("GET", r"/api/files/read")
def _file_read(h, q, b):
    p = _readable(h, (q.get("path") or [""])[0])
    if not p.is_file():
        return {"ok": False, "error": "not a file", "_status": 404}
    size = p.stat().st_size
    with open(p, "rb") as f:
        raw = f.read(1024 * 1024)
    if b"\0" in raw[:8000]:
        return {"ok": True, "path": str(p), "binary": True, "size": size}
    text = None
    for enc in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    text, n = redact(text or "")
    return {"ok": True, "path": str(p), "text": text, "size": size, "truncated": size > len(raw), "redacted": n}


@route("GET", r"/api/files/changes")
def _changes(h, q, b):
    evs = [e for e in h.app.events.since(0) if e["type"] == "file_changed"]
    return {"ok": True, "changes": evs[-200:]}


# ---------------------------------------------------------------------- audit, undo, tasks
@route("GET", r"/api/audit")
def _audit(h, q, b):
    t = (q.get("type") or [None])[0]
    return {"ok": True, "records": h.app.audit.tail(_int(q, "limit", 200), t)}


@route("GET", r"/api/audit/verify")
def _audit_verify(h, q, b):
    return {"ok": True, **h.app.audit.verify()}


@route("GET", r"/api/undo")
def _undo_list(h, q, b):
    st = (q.get("status") or ["all"])[0]
    return {"ok": True, "items": h.app.undo.list(_int(q, "limit", 100), None if st == "all" else st)}


@route("POST", r"/api/undo/([\w-]+)")
def _undo(h, q, b, uid):
    return h.app.undo.undo(uid, force=bool(b.get("force")))


@route("GET", r"/api/tasks")
def _tasks(h, q, b):
    agent = getattr(h.app, "agent", None)
    if agent is not None and hasattr(agent, "tasks"):
        return {"ok": True, "tasks": agent.tasks()}
    return {"ok": True, "tasks": h.app.db.query(
        "SELECT id, goal, status, created, updated, verified FROM tasks ORDER BY updated DESC LIMIT 100")}


@route("POST", r"/api/tasks/([\w-]+)/resume")
def _task_resume(h, q, b, tid):
    agent = h.mod("agent")
    _bg(agent.resume, tid)
    return {"ok": True, "task_id": tid}


# ---------------------------------------------------------------------- skills, models, config
@route("GET", r"/api/skills")
def _skills(h, q, b):
    return {"ok": True, "skills": h.mod("skills").list()}


@route("GET", r"/api/skills/([\w.-]+)")
def _skill(h, q, b, name):
    for s in h.mod("skills").list():
        if s.get("name") == name:
            text = s.get("instructions") or ""
            if not text and s.get("path"):
                f = Path(s["path"]) / "SKILL.md"
                text = f.read_text(encoding="utf-8") if f.is_file() else ""
            return {"ok": True, "skill": s, "instructions": text}
    return {"ok": False, "error": "unknown skill", "_status": 404}


@route("POST", r"/api/skills/([\w.-]+)/(enable|disable)")
def _skill_toggle(h, q, b, name, action):
    sk = h.mod("skills")
    res = getattr(sk, action)(name)
    h.app.audit.record("skill_" + action, name=name, via="ui")
    return res if isinstance(res, dict) else {"ok": True}


@route("POST", r"/api/skills/([\w.-]+)/test")
def _skill_test(h, q, b, name):
    return h.mod("skills").selftest(name)


@route("POST", r"/api/skills/([\w.-]+)/save")
def _skill_save(h, q, b, name):
    trig = b.get("triggers")
    if isinstance(trig, str):
        trig = [t.strip() for t in re.split(r"[,،\n]", trig) if t.strip()]
    return h.mod("skills").save(name, b.get("description"), b.get("instructions"), trig)


@route("POST", r"/api/skills/import")
def _skill_import(h, q, b):
    """A SKILL.md or a .zip/.skill package chosen in the app (sent as base64). Code inside a package asks first."""
    import base64
    import tempfile
    name = os.path.basename(str(b.get("filename") or ""))
    if not re.search(r"\.(md|zip|skill)$", name, re.I):
        raise ValueError("choose a SKILL.md, .zip or .skill file")
    data = base64.b64decode(str(b.get("data") or ""), validate=True)
    if len(data) > 20 * 1024 * 1024:
        raise ValueError("file too large (20 MB max)")
    d = Path(tempfile.mkdtemp(prefix="wonba-skill-upload-"))
    f = d / ("SKILL.md" if name.lower().endswith(".md") else name)
    f.write_bytes(data)
    res = h.mod("skills").install_package(str(f))
    if res.get("ok"):
        sk = h.mod("skills")
        if (Path(res.get("path", "")) / "tools.py").is_file():
            res["tools"] = sk._load_tools(h.app.tools, res["name"])
        res["test"] = sk.selftest(res["name"])
    return res


@route("POST", r"/api/skills")
def _skill_create(h, q, b):
    name = str(b.get("name") or "").strip()
    if not re.fullmatch(r"[\w.-]{2,60}", name):
        raise ValueError("invalid skill name")
    trig = b.get("triggers") or []
    if isinstance(trig, str):
        trig = [t.strip() for t in re.split(r"[,،\n]", trig) if t.strip()]
    res = h.mod("skills").create(name, str(b.get("description") or ""), str(b.get("instructions") or ""), trig)
    h.app.audit.record("skill_create", name=name, via="ui")
    return res if isinstance(res, dict) else {"ok": True}


@route("GET", r"/api/models")
def _models(h, q, b):
    llm = h.app.llm
    if llm is None:
        raise ModuleMissing("local model client not available: " + h.app.module_errors.get("llm", ""))
    out = {"ok": True}
    try:
        out["health"] = llm.health()
    except Exception as e:  # noqa: BLE001
        out["health"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    try:
        out["models"] = llm.list_models()
    except Exception as e:  # noqa: BLE001
        out["models"], out["models_error"] = [], f"{type(e).__name__}: {e}"
    return out


@route("POST", r"/api/config")
def _config(h, q, b):
    app = h.app
    s = app.settings
    llm = b.get("llm") or {}
    for k in ("base_url", "model", "api_key", "temperature", "max_tokens"):
        if k in llm:
            s.set(f"llm.{k}", llm[k])
    for cat, mode in (b.get("approval") or {}).items():
        s.set(f"approval.{cat}", mode)
    if llm:
        try:
            from ..llm.client import LLMClient
            app.llm = LLMClient.from_settings(s)
            app.module_errors.pop("llm", None)
        except Exception as e:  # noqa: BLE001
            app.module_errors["llm"] = f"{type(e).__name__}: {e}"
    if "offline" in b:
        app.set_offline(bool(b["offline"]))
    elif b.get("approval"):
        app.set_offline(app.offline, persist=False)
    app.audit.record("config_changed", via="ui", llm_keys=sorted(llm), approval=b.get("approval") or {},
                     offline=b.get("offline"))
    return {"ok": True, "offline": app.offline, "approval": app.approvals.policy,
            "llm": {"base_url": s.get("llm.base_url"), "model": s.get("llm.model"), "has_key": bool(s.get("llm.api_key"))}}


# ---------------------------------------------------------------------- twin, projects, screenshots
@route("GET", r"/api/twin/inventory")
def _inventory(h, q, b):
    return {"ok": True, "inventory": h.mod("twin").inventory()}


@route("GET", r"/api/twin/health")
def _health(h, q, b):
    tw = h.mod("twin")
    fn = getattr(tw, "health", None) or getattr(tw, "monitor")
    return {"ok": True, "health": fn()}


@route("POST", r"/api/twin/snapshot")
def _snapshot(h, q, b):
    return {"ok": True, "snapshot": h.mod("twin").snapshot()}


@route("GET", r"/api/providers")
def _providers(h, q, b):
    m = h.app.models
    if m is None:
        return {"ok": False, "error": "model manager unavailable", "_status": 503}
    cfg = h.app.settings.get("providers") or {}
    return {"ok": True, "providers": m.list(), "routes": cfg.get("routes", {}), "fallback": cfg.get("fallback", []),
            "kinds": sorted(__import__("wonba.llm.providers", fromlist=["PRESETS"]).PRESETS)}


@route("POST", r"/api/providers")
def _providers_add(h, q, b):
    m = h.app.models
    res = m.add(str(b.get("id", "")), str(b.get("kind", "custom")), str(b.get("base_url", "")), str(b.get("model", "")),
                str(b.get("key_env", "")), b.get("paid"), int(b.get("daily_token_limit") or 0))
    if res.get("ok") and b.get("api_key"):
        m.set_key(res["id"], str(b["api_key"]))
    h.app.llm = m.client("chat") or h.app.llm
    return res


@route("POST", r"/api/providers/([\w-]+)/(default|test|remove|key|route|model)")
def _providers_act(h, q, b, pid, act):
    m = h.app.models
    if act == "default":
        res = m.set_default(pid)
    elif act == "test":
        res = m.test(pid)
    elif act == "remove":
        res = m.remove(pid)
    elif act == "key":
        res = m.set_key(pid, str(b.get("api_key", "")))
    elif act == "model":
        res = m.update(pid, model=str(b.get("model", "")))
    else:
        res = m.set_route(str(b.get("role", "chat")), pid)
    h.app.llm = m.client("chat") or h.app.llm
    return res


@route("GET", r"/api/projects")
def _projects(h, q, b):
    return {"ok": True, "projects": h.mod("projects").list()}


GROUP_AR = {"files": "الملفات والمستندات", "desktop": "التحكم بالشاشة", "browser": "المتصفح والإنترنت", "dev": "البرمجة والمواقع",
            "system": "النظام والبرامج", "skills": "المهارات", "exec": "الأوامر", "project": "إدارة المشاريع",
            "mcp": "الأدوات الخارجية", "memory": "الذاكرة", "control": "التحكم والتراجع", "core": "النواة", "twin": "التوأم الرقمي", "media": "الصور"}


@route("GET", r"/api/brain")
def _brain(h, q, b):
    """WONBA's brain as it really is: its tool groups, every tool, installed skills, memories, and how often each
    tool has really run (from the audit log). Nothing here is decoration."""
    app = h.app
    uses: dict = {}
    try:
        for e in app.audit.tail(5000, "tool_call"):
            t = e.get("tool")
            if t:
                uses[t] = uses.get(t, 0) + 1
    except Exception:  # noqa: BLE001
        pass
    nodes = [{"id": "core", "kind": "core", "label": "WONBA"}]
    links = []
    groups = {}
    for t in app.tools.list():
        g = t.group or "core"
        if g not in groups:
            groups[g] = {"id": "g:" + g, "kind": "group", "label": GROUP_AR.get(g, g), "group": g, "tools": 0, "uses": 0}
            links.append(["core", "g:" + g])
        groups[g]["tools"] += 1
        groups[g]["uses"] += uses.get(t.name, 0)
        nodes.append({"id": "t:" + t.name, "kind": "tool", "label": t.name, "group": g, "uses": uses.get(t.name, 0),
                      "desc": (t.description or "")[:140]})
        links.append(["g:" + g, "t:" + t.name])
    nodes[1:1] = list(groups.values())
    skills = []
    sk = getattr(app, "skills", None)
    if sk is not None:
        try:
            skills = sk.list()
        except Exception:  # noqa: BLE001
            skills = []
    if skills and "skills" not in groups:
        nodes.append({"id": "g:skills", "kind": "group", "label": GROUP_AR["skills"], "group": "skills", "tools": 0, "uses": 0})
        links.append(["core", "g:skills"])
    for s in skills:
        nodes.append({"id": "s:" + s["name"], "kind": "skill", "label": s.get("title") or s["name"], "group": "skills",
                      "enabled": bool(s.get("enabled")), "ready": not s.get("missing_requirements") and not s.get("error"),
                      "desc": (s.get("description") or "")[:140]})
        links.append(["g:skills", "s:" + s["name"]])
    try:
        mem = app.db.one("SELECT count(*) AS n FROM memories") or {"n": 0}
    except Exception:  # noqa: BLE001
        mem = {"n": 0}
    try:
        tasks = app.db.one("SELECT count(*) AS n FROM tasks") or {"n": 0}
    except Exception:  # noqa: BLE001
        tasks = {"n": 0}
    return {"ok": True, "nodes": nodes, "links": links,
            "stats": {"tools": sum(1 for n in nodes if n["kind"] == "tool"), "groups": len(groups),
                      "skills": len(skills), "memories": mem["n"], "tasks": tasks["n"], "actions": sum(uses.values())}}


@route("GET", r"/api/live/screen")
def _live_screen(h, q, b):
    """The real screen right now, as a small JPEG (kept in memory, never saved)."""
    import io
    import sys
    try:
        from PIL import ImageGrab
        if os.name == "nt":
            img = ImageGrab.grab(all_screens=True)
        elif sys.platform == "darwin":
            img = ImageGrab.grab()
        elif os.environ.get("DISPLAY"):
            img = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
        else:
            return {"ok": False, "error": "لا توجد شاشة على هذا الجهاز (بلا عرض رسومي)", "_status": 503}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"تعذّر التقاط الشاشة: {e}", "_status": 503}
    img.thumbnail((1280, 1280))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=70)
    h._send(200, buf.getvalue(), "image/jpeg")
    return None


@route("GET", r"/api/pictures")
def _pictures(h, q, b):
    pics = getattr(h.app, "pictures", None)
    return {"ok": True, "pictures": pics.list() if pics is not None else []}


@route("GET", r"/api/pictures/(?P<pid>[0-9a-f]{6,32})")
def _picture(h, q, b, pid):
    """One picture WONBA showed in the chat (kept in memory on this computer only)."""
    pics = getattr(h.app, "pictures", None)
    got = pics.get(pid) if pics is not None else None
    if not got:
        return {"ok": False, "error": "picture not found (only the newest 40 are kept)", "_status": 404}
    h._send(200, got[0], got[1])
    return None


@route("GET", r"/api/live/browser")
def _live_browser(h, q, b):
    br = getattr(h.app, "browser", None)
    data = br.view() if br is not None else None
    if not data:
        return {"ok": False, "error": "WONBA's browser is not open", "_status": 404}
    h._send(200, data, "image/jpeg")
    return None


@route("GET", r"/api/live/state")
def _live_state(h, q, b):
    app = h.app
    out = {"ok": True, "stopped": app.stop.stopped, "pending_approvals": len(app.approvals.pending())}
    d = getattr(app, "desktop", None)
    if d is not None:
        try:
            out["foreground"] = d.foreground()
        except Exception as e:  # noqa: BLE001
            out["foreground"] = {"error": str(e)[:200]}
        try:
            pg = d._pg()
            pos = pg.position()
            out["mouse"] = {"x": pos[0], "y": pos[1]}
        except Exception:  # noqa: BLE001
            out["mouse"] = None
    br = getattr(app, "browser", None)
    out["browser"] = br.state() if br is not None else {"open": False}
    ag = getattr(app, "agent", None)
    out["task"] = getattr(ag, "current", None) if ag is not None else None
    return out


@route("GET", r"/api/screenshots/([\w.-]+\.(?:png|jpg|jpeg))")
def _screenshot(h, q, b, name):
    f = h.app.data_dir / "screenshots" / name
    if not f.is_file():
        return {"ok": False, "error": "not found", "_status": 404}
    h._send(200, f.read_bytes(), mimetypes.guess_type(name)[0] or "image/png")
    return None


# ---------------------------------------------------------------------- visual computer control
def _cu(h):
    c = getattr(h.app, "computer", None)
    if c is None:
        raise ModuleMissing("screen control is not available on this computer")
    return c


@route("GET", r"/api/computer")
def _computer(h, q, b):
    c = _cu(h)
    return {"ok": True, "runs": c.list(), "capabilities": c.capabilities(),
            "mode": h.app.settings.get("computer.mode", "supervised")}


@route("GET", r"/api/computer/(cu-[\w-]+)")
def _computer_run(h, q, b, rid):
    run = _cu(h).get(rid)
    return {"ok": True, "run": run} if run else {"ok": False, "error": "unknown run", "_status": 404}


@route("POST", r"/api/computer/start")
def _computer_start(h, q, b):
    """Started from the control panel: pressing Start with the mode shown is the user's approval of the run itself.
    Autonomous needs an explicit confirm; sensitive steps still ask one by one in every mode."""
    goal = str(b.get("goal") or "").strip()
    mode = str(b.get("mode") or h.app.settings.get("computer.mode", "supervised")).lower()
    if not goal:
        raise ValueError("write what WONBA should do on the screen")
    if mode == "autonomous" and b.get("confirm") is not True:
        raise ValueError("autonomous mode needs 'confirm': true")
    if mode in ("assist", "supervised", "autonomous"):
        h.app.settings.set("computer.mode", mode)
    if h.app.stop.stopped:
        h.app.stop.reset()
    return _cu(h).start(goal, mode, level=str(b.get("level") or ""), approved=True)


@route("POST", r"/api/computer/(cu-[\w-]+)/(pause|resume|stop)")
def _computer_op(h, q, b, rid, op):
    c = _cu(h)
    res = c.pause(rid) if op == "pause" else c.resume(rid, approved=True) if op == "resume" else c.stop(rid)
    if not res.get("ok"):
        res["_status"] = 409
    return res



# ---------------------------------------------------------------------- workspaces: code, work, design
@route("POST", r"/api/preview")
def _preview_root(h, q, b):
    """Open a folder (or a file's folder) for the preview frame; returns the frame's address."""
    p = _readable(h, str(b.get("path") or ""))
    if not p.exists():
        return {"ok": False, "error": "not found", "_status": 404}
    root = p if p.is_dir() else p.parent
    rel = "" if p.is_dir() else p.name
    rid = hashlib.sha1(str(root).encode("utf-8")).hexdigest()[:12]
    h.ui.preview_roots[rid] = root.resolve()
    return {"ok": True, "url": f"/preview/{h.ui.preview_token}/{rid}/{urllib.parse.quote(rel)}", "root": str(root)}


WORKSPACE_TOOLS = {"fs_write", "fs_read", "fs_list", "fs_mkdir", "project_analyze", "project_test", "project_start",
                   "project_stop", "project_list", "office_open", "show_image", "excel_build", "doc_read", "http_check",
                   "app_open", "design_check", "publish_page",
                   "browser_open", "browser_read", "browser_click", "browser_type", "browser_choose", "browser_back",
                   "browser_close", "browser_screenshot"}


@route("POST", r"/api/tool")
def _tool(h, q, b):
    """One tool run from a workspace button, through the same risk checks, approvals and log as the assistant."""
    from ..agent.tools import ToolContext
    name = str(b.get("name") or "")
    if name not in WORKSPACE_TOOLS:
        raise PermissionError(f"tool '{name}' is not available from the workspaces")
    out = h.app.executor.execute(name, dict(b.get("args") or {}), ToolContext(h.app, task_id="ui-" + secrets.token_hex(4)))
    return {"ok": out.ok, "status": out.status, "error": out.error, "data": out.data}


OFFICE_EXT = (".docx", ".xlsx", ".pptx", ".pdf", ".csv", ".txt", ".md", ".html")


@route("GET", r"/api/recent")
def _recent(h, q, b):
    """Recent documents in the workspace and on the Desktop (two folders deep)."""
    want = tuple("." + e.strip(". ").lower() for e in (q.get("ext") or [",".join(OFFICE_EXT)])[0].split(",") if e.strip())
    roots = [Path(h.app.workspace)]
    try:
        from ..control.computer import desktop_dir
        roots.append(Path(desktop_dir()))
    except Exception:  # noqa: BLE001
        pass
    found = []
    for root in roots:
        if not root.is_dir():
            continue
        for depth, pattern in ((0, "*"), (1, "*/*"), (2, "*/*/*")):
            for f in root.glob(pattern):
                try:
                    if f.is_file() and f.suffix.lower() in want and not any(x.startswith(".") for x in f.relative_to(root).parts):
                        found.append({"path": str(f), "name": f.name, "size": f.stat().st_size, "mtime": f.stat().st_mtime})
                except OSError:
                    continue
    found.sort(key=lambda x: -x["mtime"])
    return {"ok": True, "files": found[:60]}


# ---------------------------------------------------------------------- Genesis: goal -> approved plan -> real work
def _gen(h):
    g = getattr(h.app, "genesis", None)
    if g is None:
        raise ModuleMissing("genesis")
    return g


@route("GET", r"/api/genesis")
def _genesis_list(h, q, b):
    return {"ok": True, "goals": _gen(h).list()}


@route("POST", r"/api/genesis/plan")
def _genesis_plan(h, q, b):
    return _gen(h).preview(str(b.get("goal") or ""), str(b.get("level") or ""))


@route("POST", r"/api/genesis/start")
def _genesis_start(h, q, b):
    """Pressing Start on a plan the user just read is the approval of that plan (sensitive steps still ask)."""
    if h.app.stop.stopped:
        h.app.stop.reset()
    return _gen(h).start(str(b.get("goal") or ""), list(b.get("tasks") or []), float(b.get("budget_min") or 60),
                         str(b.get("autonomy") or "supervised"), str(b.get("outcome") or ""))


@route("GET", r"/api/genesis/([0-9a-f]{6,20})")
def _genesis_get(h, q, b, gid):
    return _gen(h).get(gid)


@route("POST", r"/api/genesis/([0-9a-f]{6,20})/(run|one|pause|stop|improve|add|report)")
def _genesis_op(h, q, b, gid, op):
    g = _gen(h)
    if op in ("run", "one"):
        if h.app.stop.stopped:
            h.app.stop.reset()
        return g.run(gid, one=op == "one")
    if op == "pause":
        return g.pause(gid)
    if op == "stop":
        return g.stop(gid)
    if op == "improve":
        return g.improve(gid, str(b.get("level") or ""))
    if op == "add":
        return g.add(gid, list(b.get("ideas") or []))
    r = g.report(gid)
    return {"ok": True, "path": r.get("path"), "markdown": Path(r["path"]).read_text(encoding="utf-8") if r.get("path") else ""}


# ---------------------------------------------------------------------- Custom Agents: user-defined, tool-restricted
@route("GET", r"/api/custom_agents")
def _ca_list(h, q, b):
    ca = h.mod("custom_agents")
    return {"ok": True, "agents": ca.list(), "available_tools": ca.available_tools()}


@route("POST", r"/api/custom_agents")
def _ca_create(h, q, b):
    return h.mod("custom_agents").create(str(b.get("name") or ""), str(b.get("instructions") or ""),
                                         list(b.get("tools") or []), str(b.get("budget_level") or "normal"),
                                         b.get("hours"))


@route("GET", r"/api/custom_agents/(?P<id>[^/]+)")
def _ca_get(h, q, b, id):
    a = h.mod("custom_agents").get(id)
    return {"ok": True, "agent": a} if a else {"ok": False, "error": "unknown agent"}


@route("POST", r"/api/custom_agents/(?P<id>[^/]+)/update")
def _ca_update(h, q, b, id):
    fields = {k: b[k] for k in ("name", "instructions", "tools", "budget_level", "hours") if k in b}
    return h.mod("custom_agents").update(id, **fields)


@route("POST", r"/api/custom_agents/(?P<id>[^/]+)/delete")
def _ca_delete(h, q, b, id):
    return h.mod("custom_agents").delete(id)


@route("POST", r"/api/custom_agents/(?P<id>[^/]+)/run")
def _ca_run(h, q, b, id):
    return h.mod("custom_agents").run(id, str(b.get("message") or ""))


# ---------------------------------------------------------------------- Evolution lab: measure -> experiment -> approve
def _evo(h):
    e = getattr(h.app, "evolution", None)
    if e is None:
        raise ModuleMissing("evolution")
    return e


def _suites(b):
    v = b.get("suites")
    return [str(x) for x in v] if isinstance(v, list) and v else None


@route("GET", r"/api/evolution")
def _evo_status(h, q, b):
    e = _evo(h)
    return {"ok": True, **e.status(), "versions": e.versions(), "runs": e.runs(20), "datasets": e.datasets(),
            "reports": e.reports(), "jobs": e.job_list(), "checks": e.checks()[:10]}


@route("POST", r"/api/evolution/evaluate")
def _evo_evaluate(h, q, b):
    e = _evo(h)
    vid = str(b.get("version") or e.production().get("id"))
    e.version(vid)
    return {"ok": True, "job": e.start_job("eval", e.evaluate, vid, _suites(b), str(b.get("split") or "test"), int(b.get("limit") or 0))}


@route("GET", r"/api/evolution/run/(run-[0-9a-z-]{8,40})")
def _evo_run(h, q, b, rid):
    e = _evo(h)
    return {"ok": True, "run": e.run(rid), "weaknesses": e.weaknesses(rid)}


@route("POST", r"/api/evolution/propose")
def _evo_propose(h, q, b):
    e = _evo(h)
    rid = str(b.get("run") or "")
    e.run(rid)
    return {"ok": True, "job": e.start_job("propose", lambda job=None: {"candidates": e.propose(rid)})}


@route("POST", r"/api/evolution/experiment")
def _evo_experiment(h, q, b):
    e = _evo(h)
    cand, base = str(b.get("candidate") or ""), str(b.get("baseline") or "")
    e.version(cand)
    if base:
        e.version(base)
    return {"ok": True, "job": e.start_job("experiment", e.experiment, cand, _suites(b), int(b.get("limit") or 0), baseline=base)}


@route("GET", r"/api/evolution/experiment/(exp-[0-9a-z-]{8,40})")
def _evo_exp(h, q, b, eid):
    e = _evo(h)
    exp = json.loads((e.dir / "experiments" / f"{eid}.json").read_text(encoding="utf-8"))
    rp = e.dir / "reports" / f"{eid}.md"
    return {"ok": True, "experiment": exp, "markdown": rp.read_text(encoding="utf-8") if rp.exists() else ""}


@route("POST", r"/api/evolution/(promote|rollback)")
def _evo_deploy(h, q, b, op):
    """Asks for the user's approval (in the approvals card); the job finishes when the user answers."""
    e = _evo(h)
    vid = str(b.get("version") or "")
    e.version(vid)
    if op == "promote":
        return {"ok": True, "job": e.start_job("promote", lambda job=None: e.promote(vid, str(b.get("reason") or "")))}
    return {"ok": True, "job": e.start_job("rollback", lambda job=None: e.rollback(vid))}


@route("POST", r"/api/evolution/check")
def _evo_check(h, q, b):
    e = _evo(h)
    return {"ok": True, "job": e.start_job("check", e.regression_check, _suites(b), int(b.get("limit") or 0))}


@route("POST", r"/api/evolution/knowledge")
def _evo_knowledge(h, q, b):
    return {"ok": True, "version": _evo(h).snapshot_knowledge(str(b.get("note") or ""))}


@route("POST", r"/api/evolution/dataset")
def _evo_dataset(h, q, b):
    src = [x for x in (b.get("sources") or ["synthetic_screen"]) if x in ("synthetic_screen", "proven_steps")]
    return {"ok": True, "dataset": _evo(h).build_dataset(tuple(src), int(b.get("synthetic") or 400))}


@route("POST", r"/api/evolution/dataset/(ds-[0-9a-z-]{8,40})/approve")
def _evo_dataset_ok(h, q, b, did):
    e = _evo(h)
    return {"ok": True, "job": e.start_job("dataset", lambda job=None: e.approve_dataset(did))}


@route("POST", r"/api/evolution/train")
def _evo_train(h, q, b):
    e = _evo(h)
    did = str(b.get("dataset") or "")
    st = e.training_ready()
    if not st["ready"]:
        return {"ok": False, "error": "this computer cannot train yet", **st}
    return {"ok": True, "job": e.start_job("train", e.train, did, str(b.get("base") or "Qwen/Qwen3.5-0.8B"),
                                             float(b.get("epochs") or 1), float(b.get("budget") or 120))}


@route("GET", r"/api/evolution/job/([0-9a-f]{8})")
def _evo_job(h, q, b, jid):
    return {"ok": True, "job": _evo(h).job(jid)}


@route("POST", r"/api/evolution/job/([0-9a-f]{8})/cancel")
def _evo_job_cancel(h, q, b, jid):
    return _evo(h).cancel_job(jid)


@route("GET", r"/api/evolution/report/((?:exp|run)-[0-9a-z-]{8,40})")
def _evo_report(h, q, b, rid):
    p = _evo(h).dir / "reports" / f"{rid}.md"
    return {"ok": True, "markdown": p.read_text(encoding="utf-8") if p.exists() else ""}


@route("POST", r"/api/evolution/options")
def _evo_options(h, q, b):
    return _evo(h).set_options(**{k: b[k] for k in ("auto_restore", "tolerance", "check_hours", "check_limit") if k in b})


from . import skill_routes  # noqa: E402,F401  (skill system routes: /api/skill-engine/*)
