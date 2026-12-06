"""HTTP routes for device pairing and the task relay (web side: session auth; device side: device token)."""
from __future__ import annotations

from .server import ApiError, route

ID = r"([\w-]{1,64})"


def _hub(ctx):
    hub = ctx.app.devices
    if hub is None:
        raise ApiError(503, "unavailable", "خدمة الأجهزة غير متاحة")
    return hub


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    raise ApiError(400, "bad_request", "'approve' must be true or false")


# ------------------------------------------------------------------ web (signed-in user)
@route("POST", r"/api/devices/pair-code")
def pair_code(ctx):
    return _hub(ctx).create_pair_code(ctx.user["id"])


@route("GET", r"/api/devices")
def list_devices(ctx):
    return {"devices": _hub(ctx).list_devices(ctx.user["id"])}


@route("POST", rf"/api/devices/{ID}/rename")
def rename(ctx, did):
    return {"device": _hub(ctx).rename(ctx.user["id"], did, str(ctx.body.get("name", "")))}


@route("POST", rf"/api/devices/{ID}/revoke")
def revoke(ctx, did):
    return _hub(ctx).revoke(ctx.user["id"], did)


@route("POST", rf"/api/devices/{ID}/tasks")
def create_task(ctx, did):
    tier = ctx.body.get("tier") if ctx.body.get("tier") in ("strong", "medium", "light") else "strong"
    depth = ctx.body.get("depth") if ctx.body.get("depth") in ("fast", "careful", "deep") else "careful"
    return {"task": _hub(ctx).enqueue(ctx.user["id"], did, str(ctx.body.get("text", "")), tier, depth)}


@route("GET", rf"/api/devices/{ID}/tasks")
def task_history(ctx, did):
    return {"tasks": _hub(ctx).tasks(ctx.user["id"], did, int(ctx.query.get("limit", 50)))}


@route("GET", rf"/api/devices/tasks/{ID}")
def task_get(ctx, tid):
    return {"task": _hub(ctx).task(ctx.user["id"], tid)}


@route("GET", rf"/api/devices/tasks/{ID}/events")
def task_events(ctx, tid):
    return _hub(ctx).events(ctx.user["id"], tid, int(ctx.query.get("after", 0)), float(ctx.query.get("wait", 0)))


@route("POST", rf"/api/devices/tasks/{ID}/control")
def task_control(ctx, tid):
    return {"task": _hub(ctx).control(ctx.user["id"], tid, str(ctx.body.get("action", "")))}


@route("GET", r"/api/devices/approvals")
def approvals(ctx):
    return {"approvals": _hub(ctx).approvals(ctx.user["id"], ctx.query.get("device"))}


@route("POST", rf"/api/devices/approvals/{ID}")
def decide(ctx, aid):
    return _hub(ctx).decide(ctx.user["id"], aid, _bool(ctx.body.get("approve")))


# ------------------------------------------------------------------ device side (Authorization: Device <token>)
@route("POST", r"/api/device/pair", auth=None)
def pair(ctx):
    b = ctx.body
    return _hub(ctx).pair(str(b.get("code", "")), str(b.get("name", "")), str(b.get("os", "")), ctx.ip)


@route("GET", r"/api/device/me", auth="device")
def me(ctx):
    return {"device": {k: ctx.device[k] for k in ("id", "name", "os", "created", "last_seen")}}


@route("GET", r"/api/device/poll", auth="device")
def poll(ctx):
    return _hub(ctx).poll(ctx.device, float(ctx.query.get("wait", 25)))


@route("POST", r"/api/device/events", auth="device")
def push_events(ctx):
    ev = ctx.body.get("events")
    if not isinstance(ev, list):
        raise ApiError(400, "bad_request", "'events' must be a list")
    return _hub(ctx).push_events(ctx.device, ev)


@route("POST", rf"/api/device/tasks/{ID}/status", auth="device")
def task_status(ctx, tid):
    return _hub(ctx).report_status(ctx.device, tid, str(ctx.body.get("status", "")), ctx.body.get("result"))


@route("POST", r"/api/device/approvals", auth="device")
def approval_request(ctx):
    return _hub(ctx).request_approval(ctx.device, str(ctx.body.get("task_id", "")), ctx.body.get("request") or {})


@route("GET", rf"/api/device/approvals/{ID}", auth="device")
def approval_wait(ctx, aid):
    return _hub(ctx).approval_status(ctx.device, aid, float(ctx.query.get("wait", 0)))


@route("POST", rf"/api/device/approvals/{ID}", auth="device")
def approval_local(ctx, aid):
    return _hub(ctx).device_decide(ctx.device, aid, _bool(ctx.body.get("approve")))


@route("POST", r"/api/device/unpair", auth="device")
def unpair(ctx):
    return _hub(ctx).unpair_self(ctx.device)
