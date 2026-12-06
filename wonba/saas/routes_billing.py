"""Billing HTTP API (customer + owner endpoints)."""
from __future__ import annotations

from .server import ApiError, route


def _b(ctx):
    if ctx.app.billing is None:
        raise ApiError(503, "billing_unavailable", "نظام الاشتراكات غير متاح")
    return ctx.app.billing


# ---------------------------------------------------------------- public / customer
@route("GET", r"/api/billing/plans", auth=None)
def plans(ctx):
    return {"plans": _b(ctx).plans(), "currency": "SAR", "provider": _b(ctx).app.config().get("payment_provider", "manual")}


@route("GET", r"/api/billing/me")
def me(ctx):
    b, uid = _b(ctx), ctx.user["id"]
    sub = b.subscription(uid)
    pending = [p for p in b.payments(uid, status="pending", limit=5)]
    return {"subscription": sub, "usage": b.usage(uid), "limits": sub["plan"]["limits"], "pending_payments": pending}


@route("POST", r"/api/billing/checkout")
def checkout(ctx):
    return _b(ctx).checkout(ctx.user["id"], str(ctx.body.get("plan_id", "")))


@route("POST", r"/api/billing/cancel")
def cancel(ctx):
    return {"subscription": _b(ctx).cancel(ctx.user["id"])}


@route("POST", r"/api/billing/resume")
def resume(ctx):
    return {"subscription": _b(ctx).resume(ctx.user["id"])}


@route("GET", r"/api/billing/payments")
def payments(ctx):
    return {"payments": _b(ctx).payments(ctx.user["id"])}


@route("GET", r"/api/billing/return")
def payment_return(ctx):
    """The customer came back from the payment page: re-check the real status with the provider."""
    b = _b(ctx)
    pid = ctx.query.get("payment", "")
    pay = b.payment(pid)
    if not pay or pay["user_id"] != ctx.user["id"]:
        raise ApiError(404, "no_payment", "عملية الدفع غير موجودة")
    return b.sync_payment(pid)


@route("GET", r"/api/billing/invoices")
def invoices(ctx):
    return {"invoices": _b(ctx).invoices(ctx.user["id"])}


@route("GET", r"/api/billing/invoices/(INV-\d{4}-\d{6})")
def invoice(ctx, no):
    admin = ctx.user["role"] in ("admin", "owner")
    return {"invoice": _b(ctx).invoice(no, None if admin else ctx.user["id"])}


@route("POST", r"/api/billing/webhook/moyasar", auth=None)
def moyasar_webhook(ctx):
    return _b(ctx).handle_moyasar_webhook(ctx.body)


# ---------------------------------------------------------------- owner / admin
@route("GET", r"/api/billing/owner/payments", auth="admin")
def all_payments(ctx):
    return {"payments": _b(ctx).payments(status=ctx.query.get("status") or None, limit=int(ctx.query.get("limit", 200)))}


@route("POST", r"/api/billing/owner/payments/(pay_[0-9a-f]+)/confirm", auth="owner")
def confirm(ctx, pid):
    return _b(ctx).confirm_manual_payment(pid, ctx.user["id"], str(ctx.body.get("reference", ""))[:120])


@route("POST", r"/api/billing/owner/payments/(pay_[0-9a-f]+)/fail", auth="owner")
def fail(ctx, pid):
    return _b(ctx).fail_payment(pid, str(ctx.body.get("reason", "rejected by owner"))[:300], ctx.user["id"])


@route("GET", r"/api/billing/owner/plans", auth="admin")
def all_plans(ctx):
    return {"plans": _b(ctx).plans(include_inactive=True)}


@route("POST", r"/api/billing/owner/plans", auth="owner")
def upsert_plan(ctx):
    b = ctx.body
    price = b.get("price_halalas")
    if price is None and b.get("price_sar") is not None:
        price = round(float(b["price_sar"]) * 100)
    return {"plan": _b(ctx).upsert_plan(str(b.get("id", "")), b.get("name_ar"), b.get("name_en"), price,
                                        b.get("limits"), b.get("features"), b.get("active"), b.get("sort"),
                                        actor_id=ctx.user["id"])}


@route("POST", r"/api/billing/owner/maintenance", auth="admin")
def maintenance(ctx):
    return _b(ctx).maintenance()


@route("GET", r"/api/billing/owner/stats", auth="admin")
def stats(ctx):
    return _b(ctx).stats()
