"""Device inventory sync: the paired computer pushes a snapshot of what really exists on it (skills, projects,
model providers - never keys); the owner reads the latest snapshot per device. Own devices only."""
from __future__ import annotations

import json
import time

from .server import ApiError, route

MAX_BYTES = 256 * 1024
SQL = """CREATE TABLE IF NOT EXISTS device_inventory(device_id TEXT PRIMARY KEY, user_id INTEGER, updated REAL,
  size INTEGER, data TEXT)"""
LIMITS = {"skills": 500, "projects": 500, "models": 50}
SKILL_KEYS = ("name", "title", "enabled", "source", "builtin", "description")
PROJECT_KEYS = ("name", "path", "kind", "description", "status", "updated")
MODEL_KEYS = ("id", "kind", "local", "tier", "default", "enabled", "health", "key_set")
TIERS = ("strong", "medium", "light")


def _ready(app):
    if not getattr(app, "_inventory_ready", False):
        app.store.x(SQL)
        app._inventory_ready = True


def _pick(rows, keys, limit):
    out = []
    for r in (rows if isinstance(rows, list) else [])[:limit]:
        if isinstance(r, dict):
            out.append({k: r[k] for k in keys if k in r and isinstance(r[k], (str, int, float, bool, type(None)))})
    return out


def clean(body: dict) -> dict:
    """Keep only known, plain fields (defence in depth: even a buggy device cannot store arbitrary blobs)."""
    inv = {"engine": str(body.get("engine", ""))[:40], "os": str(body.get("os", ""))[:120],
           "skills": _pick(body.get("skills"), SKILL_KEYS, LIMITS["skills"]),
           "projects": _pick(body.get("projects"), PROJECT_KEYS, LIMITS["projects"]),
           "models": _pick(body.get("models"), MODEL_KEYS, LIMITS["models"])}
    for m in inv["models"]:
        if m.get("tier") not in TIERS:
            m["tier"] = None
    pm = body.get("pm")
    if isinstance(pm, dict):
        inv["pm"] = {"projects": _pick(pm.get("projects"), ("id", "name", "status", "progress", "open_tasks", "done_tasks",
                                                            "total_tasks"), 200),
                     "tasks": _pick(pm.get("tasks"), ("id", "project", "title", "status", "priority", "due"), 500)}
    return inv


@route("POST", r"/api/devices/inventory", auth="device")
def push(ctx):
    raw = json.dumps(ctx.body, ensure_ascii=False)
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise ApiError(413, "too_large", "inventory snapshot is larger than 256 KB")
    inv = clean(ctx.body)
    data = json.dumps(inv, ensure_ascii=False)
    _ready(ctx.app)
    now = time.time()
    ctx.app.store.x("INSERT INTO device_inventory(device_id, user_id, updated, size, data) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(device_id) DO UPDATE SET user_id=excluded.user_id, updated=excluded.updated, "
                    "size=excluded.size, data=excluded.data",
                    (ctx.device["id"], ctx.device["user_id"], now, len(data), data))
    return {"stored": True, "updated": now, "size": len(data)}


@route("GET", r"/api/inventory", auth="user")
def read(ctx):
    did = ctx.query.get("device", "")
    if not did:
        raise ApiError(400, "bad_request", "'device' is required")
    _ready(ctx.app)
    dev = ctx.app.store.one("SELECT id, name, os, last_seen, revoked FROM devices WHERE id=? AND user_id=?",
                            (did, ctx.user["id"]))
    if not dev:
        raise ApiError(404, "not_found", "الجهاز غير موجود")
    row = ctx.app.store.one("SELECT updated, data FROM device_inventory WHERE device_id=? AND user_id=?",
                            (did, ctx.user["id"]))
    return {"device": {"id": dev["id"], "name": dev["name"], "os": dev["os"], "revoked": bool(dev["revoked"]),
                       "online": not dev["revoked"] and (time.time() - (dev["last_seen"] or 0)) < 60},
            "inventory": json.loads(row["data"]) if row else None, "updated": row["updated"] if row else None}
