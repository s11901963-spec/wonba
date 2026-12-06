"""Platform AI gateway: an OpenAI-compatible endpoint on YOUR server.

Clients (the web workspace, paired computers running the WONBA engine) ask for a tier - wonba-strong, wonba-medium,
wonba-light - and the server forwards to the model the owner configured for that tier (admin -> models). Provider keys
never leave the server and real model names are never returned to clients.
Auth: browser session, `Authorization: Device <token>` or `Authorization: Bearer <device token>`.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .server import ApiError, route

TIERS = ("strong", "medium", "light")
AI_SQL = """CREATE TABLE IF NOT EXISTS ai_usage(user_id INTEGER, day TEXT, tier TEXT, calls INTEGER DEFAULT 0,
  prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0, PRIMARY KEY(user_id, day, tier))"""


def _caller(ctx) -> int:
    if ctx.user:
        return ctx.user["id"]
    dev = ctx.device
    authz = ctx.headers.get("Authorization", "")
    if dev is None and authz.startswith("Bearer ") and ctx.app.devices is not None:
        dev = ctx.app.devices.authenticate(authz[7:].strip())
    if not dev:
        raise ApiError(401, "auth", "sign in or use a paired device token")
    return dev["user_id"]


def _models(app) -> list:
    items = list((app.config().get("platform_models") or {}).get("items", []))
    for m in items:
        m.setdefault("tier", "strong" if m.get("default") else "medium")
    return items


def _pick(app, tier: str) -> dict:
    items = _models(app)
    chosen = next((m for m in items if m.get("tier") == tier and m.get("default")), None) \
        or next((m for m in items if m.get("tier") == tier), None) \
        or next((m for m in items if m.get("default")), None)
    if not chosen:
        raise ApiError(503, "no_model", "لم يربط مالك المنصة أي نموذج بعد (لوحة المالك ← النماذج)")
    return chosen


def _tier_of(name: str) -> str:
    t = (name or "wonba-strong").replace("wonba-", "")
    return t if t in TIERS else "strong"


@route("GET", r"/api/ai/v1/models", auth=None)
def models(ctx):
    _caller(ctx)
    if not _models(ctx.app):
        raise ApiError(503, "no_model", "لم يربط مالك المنصة أي نموذج بعد")
    have = {m["tier"] for m in _models(ctx.app)}
    if any(m.get("default") for m in _models(ctx.app)):
        have |= set(TIERS)
    return {"object": "list", "data": [{"id": f"wonba-{t}", "object": "model", "owned_by": "wonba"} for t in TIERS if t in have]}


@route("POST", r"/api/ai/v1/chat/completions", auth=None)
def chat(ctx):
    uid = _caller(ctx)
    app, b = ctx.app, ctx.body
    tier = _tier_of(str(b.get("model", "")))
    if not isinstance(b.get("messages"), list) or not b["messages"]:
        raise ApiError(400, "messages", "messages must be a non-empty list")
    if app.billing is not None:
        app.billing.check_and_count(uid, "message")          # enforced when the plan sets messages_per_day/month
    m = _pick(app, tier)
    body = {k: b[k] for k in ("messages", "tools", "tool_choice", "temperature", "max_tokens", "response_format", "top_p")
            if k in b}
    body["model"] = m.get("model") or ""
    body["stream"] = False
    base = m.get("base_url", "")
    if m.get("kind") == "embedded":                       # built-in model: llama-server on this very server, no key, no cost
        from ..llm.embedded import EmbeddedError
        try:
            e = app.embedded
            base = e.ensure_running(m["tier"] if m["tier"] in e.installed() else e.default_tier())
        except EmbeddedError as ex:
            app.store.admin_log(None, "ai_upstream_error", m["id"], {"error": str(ex)})
            raise ApiError(503, "no_model", "النموذج المدمج غير جاهز على الخادم؛ التفاصيل في سجل المالك")
        body["model"] = ""
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", method="POST",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    key = app.secret(f"model_key_{m['id']}")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    host = req.host.split(":")[0]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if host in ("127.0.0.1", "localhost") \
        else urllib.request.build_opener()
    t0 = time.time()
    try:
        with opener.open(req, timeout=600) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:800]
        app.store.admin_log(None, "ai_upstream_error", m["id"], {"status": e.code, "detail": detail})
        raise ApiError(502, "upstream", f"مزود النموذج رفض الطلب (HTTP {e.code}); التفاصيل في سجل المالك")
    except Exception as e:  # noqa: BLE001
        app.store.admin_log(None, "ai_upstream_error", m["id"], {"error": str(e)})
        raise ApiError(502, "upstream", "تعذر الوصول لمزود النموذج; التفاصيل في سجل المالك")
    u = data.get("usage") or {}
    app.store.x(AI_SQL)
    app.store.x("INSERT INTO ai_usage(user_id, day, tier, calls, prompt_tokens, completion_tokens) VALUES(?,?,?,1,?,?) "
                "ON CONFLICT(user_id, day, tier) DO UPDATE SET calls=calls+1, prompt_tokens=prompt_tokens+excluded.prompt_tokens, "
                "completion_tokens=completion_tokens+excluded.completion_tokens",
                (uid, time.strftime("%Y-%m-%d"), tier, int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)))
    data["model"] = f"wonba-{tier}"                       # real model names stay on the server
    data.pop("system_fingerprint", None)
    data["x_wonba_ms"] = int((time.time() - t0) * 1000)
    if not b.get("stream"):
        return data
    # stream requested: emit the complete answer as one OpenAI-style chunk, then [DONE]
    msg = (data.get("choices") or [{}])[0].get("message") or {}
    delta = {"role": "assistant", "content": msg.get("content") or ""}
    if msg.get("tool_calls"):
        delta["tool_calls"] = [{**tc, "index": i} for i, tc in enumerate(msg["tool_calls"])]
    chunk = {"id": data.get("id", "wonba"), "object": "chat.completion.chunk", "model": data["model"],
             "choices": [{"index": 0, "delta": delta, "finish_reason": (data.get("choices") or [{}])[0].get("finish_reason", "stop")}],
             "usage": u}
    payload = f"data: {json.dumps(chunk, ensure_ascii=False)}\n\ndata: [DONE]\n\n".encode("utf-8")
    h = ctx.h
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream; charset=utf-8")
    h.send_header("Content-Length", str(len(payload)))
    h.send_header("Cache-Control", "no-store")
    h.end_headers()
    h.wfile.write(payload)
    return None


@route("GET", r"/api/ai/usage", auth="user")
def my_usage(ctx):
    ctx.app.store.x(AI_SQL)
    return {"usage": ctx.app.store.q("SELECT day, tier, calls, prompt_tokens, completion_tokens FROM ai_usage "
                                     "WHERE user_id=? ORDER BY day DESC LIMIT 60", (ctx.user["id"],))}
