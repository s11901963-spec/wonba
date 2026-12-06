"""WONBA SaaS server: multi-user platform (accounts, billing, admin, device relay). Standard library only.

Route modules register handlers with @route(method, regex, auth=...). Handler: fn(ctx, *groups) -> dict | (status, dict).
auth: None (public) | "user" | "admin" | "owner" (role rank) | "device" (Authorization: Device <token>).
Browser sessions: HttpOnly cookie `wonba_sid` + double-submit CSRF (`wonba_csrf` cookie == X-CSRF header) on writes.
"""
from __future__ import annotations

import importlib
import json
import mimetypes
import os
import re
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .auth import Auth, AuthError
from .store import Store

ROUTES: list = []
ROLE_RANK = {"user": 1, "admin": 2, "owner": 3}
ROUTE_MODULES = ["wonba.saas.routes_auth", "wonba.saas.routes_billing", "wonba.saas.routes_admin",
                 "wonba.saas.routes_devices", "wonba.saas.routes_ai", "wonba.saas.routes_inventory", "wonba.saas.routes_theme"]
STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 2 * 1024 * 1024
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'self'; form-action 'self'")


def route(method: str, pattern: str, auth: str | None = "user"):
    def deco(fn):
        ROUTES.append((method, re.compile(pattern), auth, fn))
        return fn
    return deco


class ApiError(Exception):
    def __init__(self, status: int, code: str, msg: str):
        super().__init__(msg)
        self.status, self.code = status, code


class SaasApp:
    def __init__(self, data_dir: str | Path, base_url: str = "http://127.0.0.1:8800"):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.base_url = base_url.rstrip("/")
        self.secure_cookies = self.base_url.startswith("https://")
        self.store = Store(self.data_dir / "saas.db")
        self.config_path = self.data_dir / "saas_config.json"
        self.secrets_path = self.data_dir / "saas_secrets.json"
        self.module_errors: dict[str, str] = {}
        self.mailer = self._optional("wonba.saas.mailer", "Mailer")
        self.auth = Auth(self.store, self.mailer, self.base_url)
        self.billing = self._optional("wonba.saas.billing", "Billing")
        self.devices = self._optional("wonba.saas.devices", "DeviceHub")
        for mod in ROUTE_MODULES:
            try:
                importlib.import_module(mod)
            except ModuleNotFoundError as e:
                if e.name != mod:
                    self.module_errors[mod] = f"{type(e).__name__}: {e}"
            except Exception as e:  # noqa: BLE001
                self.module_errors[mod] = f"{type(e).__name__}: {e}"
        oe, op = os.environ.get("WONBA_OWNER_EMAIL"), os.environ.get("WONBA_OWNER_PASSWORD")
        if oe and op:
            self.auth.ensure_owner(oe, op)

    @property
    def embedded(self):
        """The built-in model (llama.cpp + GGUF files in <data_dir>/models) serving the platform tiers on this server."""
        if getattr(self, "_embedded", None) is None:
            from ..llm.embedded import EmbeddedModels
            self._embedded = EmbeddedModels(self.data_dir)      # owner actions only: the owner's click/CLI is the approval
        return self._embedded

    def close(self):
        if getattr(self, "_embedded", None) is not None:
            self._embedded.close()

    def _optional(self, mod: str, cls: str):
        try:
            return getattr(importlib.import_module(mod), cls)(self)
        except ModuleNotFoundError as e:
            if e.name != mod:
                self.module_errors[mod] = f"{type(e).__name__}: {e}"
        except Exception as e:  # noqa: BLE001
            self.module_errors[mod] = f"{type(e).__name__}: {e}"
        return None

    # ---- settings: non-secret JSON + secrets from env (WONBA_<NAME>) or an owner-only local file
    def config(self) -> dict:
        try:
            return json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def set_config(self, patch: dict):
        cfg = {**self.config(), **patch}
        self.config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        return cfg

    def secret(self, name: str) -> str:
        env = os.environ.get("WONBA_" + name.upper())
        if env:
            return env
        try:
            return json.loads(self.secrets_path.read_text(encoding="utf-8")).get(name, "")
        except Exception:
            return ""

    def set_secret(self, name: str, value: str):
        try:
            sec = json.loads(self.secrets_path.read_text(encoding="utf-8"))
        except Exception:
            sec = {}
        sec[name] = value
        tmp = self.secrets_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(sec), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
        os.replace(tmp, self.secrets_path)


class Ctx:
    def __init__(self, h, app):
        self.h, self.app = h, app
        self.user = self.session = self.device = None
        self.body, self.query, self.cookies_out = {}, {}, []
        self.ip = h.client_address[0]
        self.ua = h.headers.get("User-Agent", "")
        self.headers = h.headers
        self.cookies = {}
        for part in (h.headers.get("Cookie") or "").split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                self.cookies[k] = urllib.parse.unquote(v)

    def set_cookie(self, name: str, value: str, max_age: int = 30 * 86400, http_only: bool = True):
        c = f"{name}={urllib.parse.quote(value)}; Path=/; Max-Age={max_age}; SameSite=Lax"
        if http_only:
            c += "; HttpOnly"
        if self.app.secure_cookies:
            c += "; Secure"
        self.cookies_out.append(c)

    def require(self, role: str = "user"):
        if not self.user:
            raise ApiError(401, "login_required", "سجّل الدخول أولاً")
        if ROLE_RANK.get(self.user["role"], 0) < ROLE_RANK[role]:
            raise ApiError(403, "forbidden", "لا تملك صلاحية لهذا الإجراء")
        return self.user


class Handler(BaseHTTPRequestHandler):
    server_version = "WONBA"
    app: SaasApp = None

    def log_message(self, *a):
        pass

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _send(self, status: int, body: bytes, ctype: str, cookies=()):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", CSP)
        for c in cookies:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj, cookies=()):
        self._send(status, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8", cookies)

    def _static(self, path: str):
        name = path.strip("/") or "index"
        if "/" not in name and "." not in name:
            name += ".html"
        f = (STATIC / name).resolve()
        status = 200
        if not str(f).startswith(str(STATIC.resolve())) or not f.is_file():
            f, status = STATIC / "404.html", 404
            if not f.is_file():
                return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(status, f.read_bytes(), ctype)

    def _dispatch(self, method: str):
        app = self.app
        parts = urllib.parse.urlsplit(self.path)
        path = parts.path
        if not path.startswith("/api/"):
            return self._static(path) if method == "GET" else self._send(405, b"", "text/plain")
        ctx = Ctx(self, app)
        ctx.query = {k: v[-1] for k, v in urllib.parse.parse_qs(parts.query).items()}
        try:
            if method in ("POST", "DELETE"):
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_BODY:
                    raise ApiError(413, "too_large", "الطلب كبير جداً")
                raw = self.rfile.read(n) if n else b""
                ctx.body = json.loads(raw.decode("utf-8")) if raw else {}
                if not isinstance(ctx.body, dict):
                    raise ApiError(400, "bad_json", "JSON object expected")
            sess = app.auth.session(ctx.cookies.get("wonba_sid", ""))
            if sess:
                ctx.user, ctx.session = sess["user"], sess
            authz = self.headers.get("Authorization", "")
            if authz.startswith("Device ") and app.devices is not None:
                ctx.device = app.devices.authenticate(authz[7:].strip())
            for m, rx, auth, fn in ROUTES:
                if m != method:
                    continue
                mm = rx.fullmatch(path)
                if not mm:
                    continue
                if auth == "device":
                    if not ctx.device:
                        raise ApiError(401, "device_auth", "device token missing or revoked")
                elif auth:
                    ctx.require(auth)
                    if method in ("POST", "DELETE") and self.headers.get("X-CSRF", "") != (ctx.session or {}).get("csrf"):
                        raise ApiError(403, "csrf", "رمز الحماية (CSRF) غير صحيح؛ حدّث الصفحة")
                elif method == "POST":
                    origin = self.headers.get("Origin")
                    if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
                        raise ApiError(403, "origin", "cross-origin request refused")
                res = fn(ctx, *mm.groups())
                if res is None:                      # handler wrote its own response (e.g. a stream)
                    return None
                status, obj = res if isinstance(res, tuple) else (200, res)
                if isinstance(obj, dict) and "ok" not in obj:
                    obj = {"ok": True, **obj}
                return self._json(status, obj, ctx.cookies_out)
            raise ApiError(404, "not_found", "unknown endpoint")
        except ApiError as e:
            self._json(e.status, {"ok": False, "code": e.code, "error": str(e)}, ctx.cookies_out)
        except AuthError as e:
            self._json(401 if e.code in ("bad_credentials", "locked", "suspended") else 400,
                       {"ok": False, "code": e.code, "error": str(e)}, ctx.cookies_out)
        except PermissionError as e:
            self._json(403, {"ok": False, "code": "forbidden", "error": str(e)})
        except (ValueError, KeyError, TypeError) as e:
            self._json(400, {"ok": False, "code": "bad_request", "error": f"{type(e).__name__}: {e}"})
        except Exception as e:  # noqa: BLE001
            app.store.admin_log(None, "server_error", path, {"error": str(e), "trace": traceback.format_exc(limit=3)})
            self._json(500, {"ok": False, "code": "server_error", "error": "خطأ داخلي؛ سُجّل للمالك"})


def serve(data_dir, host: str = "127.0.0.1", port: int = 8800, base_url: str | None = None):
    app = SaasApp(data_dir, base_url or f"http://{host}:{port}")
    handler = type("H", (Handler,), {"app": app})
    srv = ThreadingHTTPServer((host, port), handler)
    srv.daemon_threads = True
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return app, srv
