"""Account routes: register / login / logout / verify / reset, profile, password, sessions, delete."""
from __future__ import annotations

from .server import ApiError, route

COOKIE_DAYS = 30


def _start_session(ctx, res: dict):
    ctx.set_cookie("wonba_sid", res["token"], COOKIE_DAYS * 86400, http_only=True)
    ctx.set_cookie("wonba_csrf", res["csrf"], COOKIE_DAYS * 86400, http_only=False)   # read by api.js (double submit)


def _end_session(ctx):
    ctx.set_cookie("wonba_sid", "", 0, http_only=True)
    ctx.set_cookie("wonba_csrf", "", 0, http_only=False)


def _str(ctx, key: str, limit: int = 300) -> str:
    v = ctx.body.get(key, "")
    if not isinstance(v, str):
        raise ApiError(400, "bad_request", f"'{key}' must be text")
    return v[:limit]


def _public(u: dict | None) -> dict | None:
    if not u:
        return None
    return {k: u.get(k) for k in ("id", "email", "name", "role", "email_verified", "locale", "created", "last_login")}


@route("POST", r"/api/auth/register", auth=None)
def register(ctx):
    email, password = _str(ctx, "email", 254), _str(ctx, "password", 200)
    locale = ctx.body.get("locale") if ctx.body.get("locale") in ("ar", "en") else "ar"
    ctx.app.auth.register(email, password, _str(ctx, "name", 80), locale)
    res = ctx.app.auth.login(email, password, ctx.ip, ctx.ua)            # sign the new user in
    _start_session(ctx, res)
    return {"user": _public(res["user"]), "csrf": res["csrf"], "verify_sent": True}


@route("POST", r"/api/auth/login", auth=None)
def login(ctx):
    res = ctx.app.auth.login(_str(ctx, "email", 254), _str(ctx, "password", 200), ctx.ip, ctx.ua)
    _start_session(ctx, res)
    return {"user": _public(res["user"]), "csrf": res["csrf"]}


@route("POST", r"/api/auth/logout", auth="user")
def logout(ctx):
    ctx.app.auth.logout(ctx.cookies.get("wonba_sid", ""))
    _end_session(ctx)
    return {}


@route("GET", r"/api/auth/me", auth=None)
def me(ctx):
    if not ctx.user:
        return {"user": None}
    return {"user": _public(ctx.user), "csrf": ctx.session["csrf"]}


@route("POST", r"/api/auth/verify", auth=None)
def verify(ctx):
    u = ctx.app.auth.verify_email(_str(ctx, "token", 200))
    return {"user": {"email": u["email"], "email_verified": u["email_verified"]}}


@route("POST", r"/api/auth/resend", auth="user")
def resend(ctx):
    if ctx.user["email_verified"]:
        return {"already_verified": True}
    ctx.app.auth.resend_verification(ctx.user["id"])
    return {"sent": True}


@route("POST", r"/api/auth/forgot", auth=None)
def forgot(ctx):
    ctx.app.auth.request_reset(_str(ctx, "email", 254))
    return {"message": "if_account_exists"}            # same answer either way: no account enumeration


@route("POST", r"/api/auth/reset", auth=None)
def reset(ctx):
    ctx.app.auth.reset_password(_str(ctx, "token", 200), _str(ctx, "password", 200))
    _end_session(ctx)
    return {}


@route("POST", r"/api/account/profile", auth="user")
def profile(ctx):
    name = ctx.body.get("name")
    locale = ctx.body.get("locale")
    if name is not None and not isinstance(name, str):
        raise ApiError(400, "bad_request", "'name' must be text")
    u = ctx.app.auth.update_profile(ctx.user["id"], name, locale)
    return {"user": _public(u)}


@route("POST", r"/api/account/password", auth="user")
def password(ctx):
    ctx.app.auth.change_password(ctx.user["id"], _str(ctx, "old", 200), _str(ctx, "new", 200),
                                 keep_session=ctx.cookies.get("wonba_sid", ""))
    return {"other_sessions_revoked": True}


@route("POST", r"/api/account/delete", auth="user")
def delete(ctx):
    ctx.app.auth.delete_account(ctx.user["id"], _str(ctx, "password", 200))
    _end_session(ctx)
    return {"deleted": True}


@route("GET", r"/api/account/sessions", auth="user")
def sessions(ctx):
    return {"sessions": ctx.app.auth.sessions(ctx.user["id"], ctx.cookies.get("wonba_sid", ""))}


@route("POST", r"/api/account/sessions/revoke", auth="user")
def revoke(ctx):
    sid = _str(ctx, "id", 32)
    if not ctx.app.auth.revoke_session(ctx.user["id"], sid):
        raise ApiError(404, "not_found", "الجلسة غير موجودة")
    return {"revoked": sid}
