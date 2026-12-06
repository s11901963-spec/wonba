"""Owner / admin dashboard API. Every figure is computed from real rows; every admin action is logged;
secrets are write-only (stored with app.set_secret, never returned)."""
from __future__ import annotations

import json
import re
import time

from .server import ApiError, route

EMAIL_RX = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")
ID_RX = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
CONFIG_FIELDS = ("smtp_host", "smtp_port", "smtp_user", "smtp_from", "smtp_security", "owner_email",
                 "support_email", "site_name", "payment_provider")
SECRET_FIELDS = ("smtp_password", "payment_secret_key", "payment_webhook_secret")


def _model_kinds() -> list:
    try:
        from ..llm.providers import PRESETS
        return sorted(k for k in PRESETS if k not in ("ondevice-ios", "embedded"))
    except Exception:
        return ["ollama", "llamacpp", "lmstudio", "openai", "deepseek", "gemini", "custom"]


def _month_start() -> float:
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, 1, 0, 0, 0, 0, 0, -1))


def _log(ctx, action: str, target="", detail=None):
    ctx.app.store.admin_log(ctx.user["id"], action, target, detail or {})


def _int(v, name, lo=0, hi=10 ** 9):
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ApiError(400, "bad_value", f"{name} must be an integer")
    if not lo <= n <= hi:
        raise ApiError(400, "bad_value", f"{name} out of range")
    return n


# ---------------------------------------------------------------- who am I / capabilities
@route("GET", r"/api/admin/me", auth="admin")
def me(ctx):
    a = ctx.app
    return {"user": ctx.user, "owner": ctx.user["role"] == "owner",
            "modules": {"billing": a.billing is not None, "mailer": a.mailer is not None, "devices": a.devices is not None},
            "mail_configured": bool(a.mailer and a.mailer.configured)}


# ---------------------------------------------------------------- statistics
@route("GET", r"/api/admin/stats", auth="admin")
def stats(ctx):
    db, now, ms = ctx.app.store, time.time(), _month_start()
    c = lambda sql, p=(): (db.one(sql, p) or {}).get("c") or 0  # noqa: E731
    total = c("SELECT count(*) c FROM users WHERE status != 'deleted'")
    paid = c("""SELECT count(DISTINCT s.user_id) c FROM subscriptions s JOIN plans p ON p.id=s.plan_id
                JOIN users u ON u.id=s.user_id WHERE u.status != 'deleted' AND s.status='active'
                AND p.price_halalas > 0 AND (s.period_end IS NULL OR s.period_end > ?)""", (now,))
    revenue = c("SELECT COALESCE(SUM(amount_halalas),0) c FROM payments WHERE status='paid' AND paid_at >= ?", (ms,))
    return {
        "users_total": total,
        "users_active_30d": c("SELECT count(*) c FROM users WHERE status='active' AND last_login > ?", (now - 30 * 86400,)),
        "users_suspended": c("SELECT count(*) c FROM users WHERE status='suspended'"),
        "users_registered_month": c("SELECT count(*) c FROM users WHERE status != 'deleted' AND created >= ?", (ms,)),
        "paid_users": paid, "free_users": max(total - paid, 0),
        "revenue_month_halalas": revenue, "revenue_month_sar": round(revenue / 100, 2), "currency": "SAR",
        "new_subscriptions_month": c("""SELECT count(*) c FROM (SELECT user_id, min(paid_at) first FROM payments
                                        WHERE status='paid' GROUP BY user_id) WHERE first >= ?""", (ms,)),
        "canceled_subscriptions_month": c("""SELECT count(*) c FROM subscriptions WHERE (status='canceled'
                                             OR cancel_at_period_end=1) AND updated >= ?""", (ms,)),
        "failed_payments_month": c("SELECT count(*) c FROM payments WHERE status='failed' AND created >= ?", (ms,)),
        "devices_active": c("SELECT count(*) c FROM devices WHERE revoked=0"),
        "emails_failed_month": c("SELECT count(*) c FROM outbox WHERE status != 'sent' AND ts >= ?", (ms,)),
        "month_start": ms, "computed_at": now,
    }


# ---------------------------------------------------------------- users
@route("GET", r"/api/admin/users", auth="admin")
def users(ctx):
    q = (ctx.query.get("q") or "").strip()
    page = _int(ctx.query.get("page", 1), "page", 1, 10 ** 6)
    per = _int(ctx.query.get("per", 25), "per", 1, 200)
    status = ctx.query.get("status") or ""
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    where = "u.status != 'deleted' AND (?='' OR u.email LIKE ? ESCAPE '\\' OR u.name LIKE ? ESCAPE '\\')"
    params = [q, like, like]
    if status in ("active", "suspended"):
        where += " AND u.status=?"
        params.append(status)
    total = ctx.app.store.one(f"SELECT count(*) c FROM users u WHERE {where}", params)["c"]
    rows = ctx.app.store.q(f"""SELECT u.id, u.email, u.name, u.role, u.status, u.email_verified, u.created, u.last_login,
        s.plan_id, s.status AS sub_status, s.period_end, COALESCE(p.price_halalas, 0) AS price_halalas
        FROM users u LEFT JOIN subscriptions s ON s.user_id=u.id LEFT JOIN plans p ON p.id=s.plan_id
        WHERE {where} ORDER BY u.id DESC LIMIT ? OFFSET ?""", params + [per, (page - 1) * per])
    return {"users": rows, "total": total, "page": page, "per": per}


def _target(ctx, uid):
    t = ctx.app.store.one("SELECT id, email, role, status FROM users WHERE id=? AND status != 'deleted'", (int(uid),))
    if not t:
        raise ApiError(404, "not_found", "المستخدم غير موجود")
    if t["id"] == ctx.user["id"]:
        raise ApiError(400, "self", "لا يمكنك تنفيذ هذا الإجراء على حسابك")
    if t["role"] == "owner":
        raise ApiError(403, "owner", "لا يمكن تعديل حساب المالك")
    if t["role"] == "admin" and ctx.user["role"] != "owner":
        raise ApiError(403, "forbidden", "تعديل المشرفين للمالك فقط")
    return t


@route("POST", r"/api/admin/users/(\d+)/(suspend|unsuspend)", auth="admin")
def suspend(ctx, uid, action):
    t = _target(ctx, uid)
    db = ctx.app.store
    if action == "suspend":
        db.x("UPDATE users SET status='suspended' WHERE id=?", (t["id"],))
        db.x("UPDATE sessions SET revoked=1 WHERE user_id=?", (t["id"],))
        if ctx.app.mailer:
            ctx.app.mailer.send_template(t["email"], "security", {"event": "تم إيقاف الحساب من الإدارة"})
    else:
        db.x("UPDATE users SET status='active' WHERE id=? AND status='suspended'", (t["id"],))
    _log(ctx, "user_" + action, t["id"], {"email": t["email"], "reason": str(ctx.body.get("reason", ""))[:300]})
    return {"user_id": t["id"], "status": "suspended" if action == "suspend" else "active"}


@route("POST", r"/api/admin/users/(\d+)/role", auth="owner")
def set_role(ctx, uid):
    role = ctx.body.get("role")
    if role not in ("user", "admin"):
        raise ApiError(400, "bad_role", "role must be 'user' or 'admin'")
    t = _target(ctx, uid)
    ctx.app.store.x("UPDATE users SET role=? WHERE id=?", (role, t["id"]))
    _log(ctx, "user_role", t["id"], {"from": t["role"], "to": role})
    return {"user_id": t["id"], "role": role}


# ---------------------------------------------------------------- plans & payments (through billing)
def _billing(ctx):
    if ctx.app.billing is None:
        raise ApiError(503, "billing_unavailable", "نظام الباقات والدفع غير مفعّل على هذا الخادم")
    return ctx.app.billing


@route("GET", r"/api/admin/plans", auth="admin")
def plans(ctx):
    b = _billing(ctx)
    try:
        rows = b.plans(include_inactive=True)
    except TypeError:
        rows = b.plans()
    return {"plans": rows}


@route("POST", r"/api/admin/plans", auth="admin")
def plan_upsert(ctx):
    b, body = _billing(ctx), ctx.body
    pid = str(body.get("id", "")).strip()
    if not ID_RX.match(pid):
        raise ApiError(400, "bad_id", "plan id: lowercase letters, digits, - and _")
    price = body.get("price_halalas")
    if price is None and body.get("price_sar") is not None:
        price = round(float(body["price_sar"]) * 100)
    limits = body.get("limits", {})
    if not isinstance(limits, dict) or not all(isinstance(v, int) and v >= -1 for v in limits.values()):
        raise ApiError(400, "bad_limits", "limits must be an object of integers (-1 = unlimited)")
    features = body.get("features", [])
    if not isinstance(features, list) or not all(isinstance(f, str) for f in features):
        raise ApiError(400, "bad_features", "features must be a list of strings")
    fields = {"id": pid, "name_ar": str(body.get("name_ar", ""))[:80], "name_en": str(body.get("name_en", ""))[:80],
              "price_halalas": _int(price if price is not None else 0, "price_halalas", 0, 10 ** 8),
              "limits": limits, "features": features, "active": bool(body.get("active", True)),
              "sort": _int(body.get("sort", 0), "sort", -1000, 1000)}
    fn = getattr(b, "upsert_plan", None)
    res = None
    if callable(fn):
        try:
            res = fn(**fields)
        except TypeError:
            try:
                res = fn(fields)
            except TypeError:
                res = None
    if res is None:      # billing without a compatible upsert: write the shared plans table directly
        ctx.app.store.x("""INSERT INTO plans(id, name_ar, name_en, price_halalas, limits, features, active, sort)
            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name_ar=excluded.name_ar, name_en=excluded.name_en,
            price_halalas=excluded.price_halalas, limits=excluded.limits, features=excluded.features,
            active=excluded.active, sort=excluded.sort""",
                        (pid, fields["name_ar"], fields["name_en"], fields["price_halalas"], json.dumps(limits),
                         json.dumps(features, ensure_ascii=False), int(fields["active"]), fields["sort"]))
        res = {"id": pid}
    _log(ctx, "plan_upsert", pid, {"price_halalas": fields["price_halalas"], "active": fields["active"], "limits": limits})
    return {"plan": res}


@route("GET", r"/api/admin/payments", auth="admin")
def payments(ctx):
    status = ctx.query.get("status") or ""
    limit = _int(ctx.query.get("limit", 100), "limit", 1, 1000)
    rows = ctx.app.store.q("""SELECT p.id, p.user_id, u.email, p.plan_id, p.amount_halalas, p.currency, p.status,
        p.provider, p.provider_ref, p.created, p.paid_at, p.failure, p.invoice_no FROM payments p
        LEFT JOIN users u ON u.id=p.user_id WHERE (?='' OR p.status=?) ORDER BY p.created DESC LIMIT ?""",
                           (status, status, limit))
    return {"payments": rows}


@route("POST", r"/api/admin/payments/([\w-]+)/confirm", auth="admin")
def payment_confirm(ctx, pid):
    b = _billing(ctx)
    for name in ("confirm_manual_payment", "confirm_payment", "mark_paid", "confirm_manual"):
        fn = getattr(b, name, None)
        if callable(fn):
            try:
                res = fn(pid, actor_id=ctx.user["id"])
            except TypeError:
                res = fn(pid)
            _log(ctx, "payment_confirm", pid, {"via": name, "reference": str(ctx.body.get("reference", ""))[:120]})
            return {"result": res}
    raise ApiError(501, "not_supported", "نظام الدفع لا يدعم تأكيد الدفع اليدوي")


# ---------------------------------------------------------------- owner settings (secrets are write-only)
def _settings_view(app) -> dict:
    cfg = app.config()
    return {"settings": {k: cfg.get(k, "") for k in CONFIG_FIELDS},
            "secrets_set": {k: bool(app.secret(k)) for k in SECRET_FIELDS}}


@route("GET", r"/api/admin/settings", auth="owner")
def settings_get(ctx):
    return _settings_view(ctx.app)


@route("POST", r"/api/admin/settings", auth="owner")
def settings_set(ctx):
    patch, secrets_done = {}, []
    for k, v in ctx.body.items():
        if k in SECRET_FIELDS:
            if isinstance(v, str) and v:
                ctx.app.set_secret(k, v)
                secrets_done.append(k)
            continue
        if k not in CONFIG_FIELDS:
            raise ApiError(400, "unknown_field", f"unknown setting '{k}'")
        if k == "smtp_port":
            v = _int(v, k, 1, 65535) if v not in ("", None) else ""
        elif k == "smtp_security":
            if v not in ("starttls", "ssl", "none"):
                raise ApiError(400, "bad_value", "smtp_security: starttls | ssl | none")
        elif k in ("owner_email", "support_email") and v and not EMAIL_RX.match(str(v)):
            raise ApiError(400, "bad_email", f"{k} is not a valid email")
        elif k == "payment_provider" and v and not ID_RX.match(str(v)):
            raise ApiError(400, "bad_value", "payment_provider: lowercase id")
        elif isinstance(v, str) and any(ch in v for ch in "\r\n"):
            raise ApiError(400, "bad_value", f"{k} cannot contain line breaks")
        patch[k] = v.strip() if isinstance(v, str) else v
    if patch:
        ctx.app.set_config(patch)
    _log(ctx, "settings_update", "", {"fields": sorted(patch), "secrets_updated": secrets_done})
    return _settings_view(ctx.app)


@route("POST", r"/api/admin/test-email", auth="owner")
def test_email(ctx):
    m = ctx.app.mailer
    if m is None:
        raise ApiError(503, "mailer_unavailable", "نظام البريد غير مفعّل")
    to = str(ctx.body.get("to") or ctx.user["email"]).strip()
    res = m.send(to, "WONBA: رسالة اختبار / test message",
                 "هذه رسالة اختبار من لوحة المالك؛ إعدادات SMTP تعمل.\nThis is a test message from the owner dashboard; SMTP works.",
                 None, template="test")
    _log(ctx, "test_email", to, {"status": res["status"]})
    return {"result": res}


# ---------------------------------------------------------------- platform model providers (owner)
def _models(app) -> list:
    return list((app.config().get("platform_models") or {}).get("items", []))


def _models_view(app) -> dict:
    items = [{**m, "key_set": bool(app.secret(f"model_key_{m['id']}"))} for m in _models(app)]
    return {"models": items, "kinds": _model_kinds()}


@route("GET", r"/api/admin/models", auth="owner")
def models_get(ctx):
    return _models_view(ctx.app)


def _embedded_view(app) -> dict:
    st = app.embedded.status()
    items = [m for m in _models(app) if m.get("kind") == "embedded"]
    st["enabled_tiers"] = [m["tier"] for m in items]
    return st


@route("GET", r"/api/admin/models/embedded", auth="owner")
def embedded_get(ctx):
    return _embedded_view(ctx.app)


_EMB_JOB: dict = {"running": False, "error": "", "steps": []}


@route("POST", r"/api/admin/models/embedded/install", auth="owner")
def embedded_install(ctx):
    """Owner-initiated download of the llama.cpp runtime and/or a GGUF tier (the owner's click is the approval)."""
    import threading
    tier = str(ctx.body.get("tier") or "")
    if tier and tier not in ("strong", "medium", "light"):
        raise ApiError(400, "bad_tier", "tier must be strong, medium or light")
    if _EMB_JOB["running"]:
        raise ApiError(409, "busy", "تنزيل آخر قيد التنفيذ")
    emb = ctx.app.embedded
    tier = tier or emb.status()["recommended_tier"]
    _EMB_JOB.update(running=True, error="", steps=[])

    def work():
        try:
            if emb.runtime_binary() is None:
                r = emb.install_runtime()
                _EMB_JOB["steps"].append({"step": "runtime", "ok": r.get("ok"), "error": r.get("error", "")})
                if not r.get("ok"):
                    _EMB_JOB["error"] = r.get("error", "")
                    return
            r = emb.install_model(tier)
            _EMB_JOB["steps"].append({"step": tier, "ok": r.get("ok"), "error": r.get("error", "")})
            if not r.get("ok"):
                _EMB_JOB["error"] = r.get("error", "")
        finally:
            _EMB_JOB["running"] = False
    threading.Thread(target=work, daemon=True, name="wonba-embedded-install").start()
    _log(ctx, "embedded_install", tier, {})
    return {"started": True, "tier": tier}


@route("GET", r"/api/admin/models/embedded/job", auth="owner")
def embedded_job(ctx):
    return {**_EMB_JOB, "progress": ctx.app.embedded.progress}


@route("POST", r"/api/admin/models/embedded/enable", auth="owner")
def embedded_enable(ctx):
    """Serve the platform tiers (قوي/متوسط/خفيف) from the built-in model: one platform item per installed tier."""
    emb = ctx.app.embedded
    if emb.runtime_binary() is None or not emb.installed():
        raise ApiError(409, "not_ready", "ثبّت المحرك وملف نموذج واحد على الأقل أولاً")
    if ctx.body.get("enabled") is False:
        items = [m for m in _models(ctx.app) if m.get("kind") != "embedded"]
    else:
        items = [m for m in _models(ctx.app) if m.get("kind") != "embedded"]
        has_default = any(m.get("default") for m in items)
        order = ("strong", "medium", "light")
        first = True
        for t in order:
            if t in emb.installed():
                mk_default = first and not has_default
                items.append({"id": f"embedded-{t}", "kind": "embedded", "base_url": "embedded://local", "model": "",
                              "label": "النموذج المدمج", "tier": t, "default": mk_default})
                first = False
    ctx.app.set_config({"platform_models": {"items": items}})
    _log(ctx, "embedded_enable", "", {"enabled": ctx.body.get("enabled") is not False})
    return _embedded_view(ctx.app)


@route("POST", r"/api/admin/models", auth="owner")
def models_upsert(ctx):
    b = ctx.body
    mid, kind = str(b.get("id", "")).strip(), str(b.get("kind", "custom"))
    if kind == "embedded":
        raise ApiError(400, "use_embedded", "النموذج المدمج يُفعَّل من قسم «النموذج المدمج» لا بإضافة رابط")
    base = str(b.get("base_url", "")).strip().rstrip("/")
    if not ID_RX.match(mid):
        raise ApiError(400, "bad_id", "id: lowercase letters, digits, - and _")
    if kind not in _model_kinds():
        raise ApiError(400, "bad_kind", f"kind must be one of {_model_kinds()}")
    if not re.match(r"^https?://[^\s]+$", base):
        raise ApiError(400, "bad_url", "base_url must start with http:// or https://")
    item = {"id": mid, "kind": kind, "base_url": base, "model": str(b.get("model", "")).strip()[:120],
            "label": str(b.get("label", "")).strip()[:60], "default": bool(b.get("default", False)),
            "tier": b.get("tier") if b.get("tier") in ("strong", "medium", "light") else "medium"}
    items = [m for m in _models(ctx.app) if m["id"] != mid]
    if item["default"]:
        items = [{**m, "default": False} for m in items]
    items.append(item)
    ctx.app.set_config({"platform_models": {"items": items}})
    if isinstance(b.get("api_key"), str) and b["api_key"]:
        ctx.app.set_secret(f"model_key_{mid}", b["api_key"])
    _log(ctx, "model_upsert", mid, {"kind": kind, "base_url": base, "model": item["model"],
                                    "key_updated": bool(b.get("api_key"))})
    return _models_view(ctx.app)


@route("POST", r"/api/admin/models/([a-z0-9_-]+)/delete", auth="owner")
def models_delete(ctx, mid):
    items = _models(ctx.app)
    if not any(m["id"] == mid for m in items):
        raise ApiError(404, "not_found", "unknown model")
    ctx.app.set_config({"platform_models": {"items": [m for m in items if m["id"] != mid]}})
    ctx.app.set_secret(f"model_key_{mid}", "")
    _log(ctx, "model_delete", mid)
    return _models_view(ctx.app)


@route("POST", r"/api/admin/models/([a-z0-9_-]+)/test", auth="owner")
def models_test(ctx, mid):
    m = next((x for x in _models(ctx.app) if x["id"] == mid), None)
    if not m:
        raise ApiError(404, "not_found", "unknown model")
    from ..llm.client import LLMClient
    if m.get("kind") == "embedded":
        r = ctx.app.embedded.start(m["tier"] if m["tier"] in ctx.app.embedded.installed() else "")
        _log(ctx, "model_test", mid, {"ok": r["ok"]})
        return {"reachable": r["ok"], "error": r.get("error", ""), "models": ["wonba-" + m["tier"]] if r["ok"] else []}
    try:
        cl = LLMClient(m["base_url"], m.get("model", ""), ctx.app.secret(f"model_key_{mid}"), timeout=20)
        cl.v1 = m["base_url"]
        h = cl.health(refresh=True)
        models = cl.list_models() if h.get("ok") else []
    except Exception as e:  # noqa: BLE001
        h, models = {"ok": False, "error": f"{type(e).__name__}: {e}"}, []
    _log(ctx, "model_test", mid, {"ok": bool(h.get("ok"))})
    names = [x.get("id") or x.get("name") for x in models if isinstance(x, dict)] if isinstance(models, list) else []
    return {"reachable": bool(h.get("ok")), "error": h.get("error", ""), "models": names[:50]}


# ---------------------------------------------------------------- logs
@route("GET", r"/api/admin/logs", auth="admin")
def logs(ctx):
    limit = _int(ctx.query.get("limit", 200), "limit", 1, 2000)
    action = ctx.query.get("action") or ""
    rows = ctx.app.store.q("""SELECT l.id, l.ts, l.actor_id, u.email AS actor, l.action, l.target, l.detail FROM admin_log l
        LEFT JOIN users u ON u.id=l.actor_id WHERE (?='' OR l.action=?) ORDER BY l.id DESC LIMIT ?""", (action, action, limit))
    for r in rows:
        try:
            r["detail"] = json.loads(r["detail"] or "{}")
        except Exception:
            pass
    return {"logs": rows}


@route("GET", r"/api/admin/outbox", auth="admin")
def outbox(ctx):
    limit = _int(ctx.query.get("limit", 100), "limit", 1, 1000)
    return {"outbox": ctx.app.store.q("SELECT * FROM outbox ORDER BY id DESC LIMIT ?", (limit,))}
