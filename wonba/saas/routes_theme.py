"""Site look endpoints: public CSS/logo for every page, owner/admin editing with versions and model drafts."""
from wonba.saas.server import ApiError, route
from wonba.saas.theme import ThemeError, ThemeStore, render_css


def _store(ctx) -> ThemeStore:
    st = getattr(ctx.app, "_theme_store", None)
    if st is None:
        st = ctx.app._theme_store = ThemeStore(ctx.app)
    return st


def _guard(fn):
    try:
        return fn()
    except ThemeError as e:
        raise ApiError(400, "theme", str(e)) from None


@route("GET", r"/api/theme", auth=None)
def theme_get(ctx):
    return _store(ctx).current()


@route("GET", r"/api/theme\.css", auth=None)
def theme_css(ctx):
    ctx.h._send(200, render_css(_store(ctx).current()["data"]).encode("utf-8"), "text/css; charset=utf-8")
    return None


@route("GET", r"/api/logo\.svg", auth=None)
def theme_logo(ctx):
    ctx.h._send(200, _store(ctx).logo().encode("utf-8"), "image/svg+xml; charset=utf-8")
    return None


@route("POST", r"/api/admin/theme/suggest", auth="admin")
def theme_suggest(ctx):
    req = str(ctx.body.get("request") or "").strip()
    if not req:
        raise ApiError(400, "request", "اكتب ما تريد تغييره في المظهر")
    return _guard(lambda: _store(ctx).suggest(req))


@route("POST", r"/api/admin/theme", auth="admin")
def theme_save(ctx):
    vid = _guard(lambda: _store(ctx).save(ctx.body.get("data") or {}, ctx.body.get("note", ""), ctx.user["id"]))
    ctx.app.store.admin_log(ctx.user["id"], "theme_save", str(vid), {"note": str(ctx.body.get("note", ""))[:200]})
    return {"version": vid}


@route("GET", r"/api/admin/theme/history", auth="admin")
def theme_history(ctx):
    return {"versions": _store(ctx).history()}


@route("POST", r"/api/admin/theme/rollback", auth="admin")
def theme_rollback(ctx):
    try:
        version = int(ctx.body.get("version"))
    except (TypeError, ValueError):
        raise ApiError(400, "version", "رقم النسخة مطلوب") from None
    vid = _guard(lambda: _store(ctx).rollback(version, ctx.user["id"]))
    ctx.app.store.admin_log(ctx.user["id"], "theme_rollback", str(vid), {"from": version})
    return {"version": vid}
