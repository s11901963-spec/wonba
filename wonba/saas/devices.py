"""Device hub: pairs a user's computer with the account and relays tasks to it.

The computer keeps an OUTBOUND connection only (HTTP long-poll); no port is opened on it.
Tokens and pairing codes are stored as SHA-256 hashes. Each user sees only their own devices, tasks and events.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time

from .server import ApiError

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"          # no 0/O/1/I
PAIR_TTL = 600
ONLINE_WINDOW = 60
ACTIVE = ("RUNNING", "AWAITING_APPROVAL", "PAUSED")
FINAL = ("COMPLETED", "FAILED", "CANCELLED")
STATES = ("QUEUED",) + ACTIVE + FINAL
EXTRA = """
CREATE TABLE IF NOT EXISTS device_approvals(id TEXT PRIMARY KEY, task_id TEXT, device_id TEXT, user_id INTEGER,
  request TEXT, status TEXT, created REAL, decided REAL, decided_by TEXT);
CREATE TABLE IF NOT EXISTS device_controls(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, device_id TEXT,
  action TEXT, ts REAL, delivered INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS device_pair_attempts(ip TEXT, ts REAL, ok INTEGER);
CREATE INDEX IF NOT EXISTS ix_dev_events ON device_events(task_id, id);
CREATE INDEX IF NOT EXISTS ix_dev_tasks ON device_tasks(device_id, status);
"""


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _norm_code(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch in ALPHABET)


class DeviceHub:
    def __init__(self, app):
        self.app, self.db = app, app.store
        with self.db.lock:
            self.db.conn.executescript(EXTRA)
        self.cv = threading.Condition()

    def _notify(self):
        with self.cv:
            self.cv.notify_all()

    def _wait(self, check, wait: float):
        """Long-poll helper: call check() until it returns something truthy or `wait` seconds pass."""
        deadline = time.time() + max(0.0, min(float(wait or 0), 30.0))
        while True:
            res = check()
            if res or time.time() >= deadline:
                return res
            with self.cv:
                self.cv.wait(min(1.0, max(0.05, deadline - time.time())))

    # ---------------------------------------------------------------- pairing
    def create_pair_code(self, uid: int) -> dict:
        raw = "".join(secrets.choice(ALPHABET) for _ in range(8))
        self.db.x("INSERT INTO pair_codes(code_hash, user_id, expires) VALUES(?,?,?)", (_h(raw), uid, time.time() + PAIR_TTL))
        return {"code": raw[:4] + "-" + raw[4:], "expires_in": PAIR_TTL}

    def pair(self, code: str, name: str, os_name: str, ip: str = "") -> dict:
        since = time.time() - 900
        fails = self.db.one("SELECT count(*) c FROM device_pair_attempts WHERE ip=? AND ok=0 AND ts>?", (ip, since))["c"]
        if fails >= 10:
            raise ApiError(429, "locked", "محاولات ربط فاشلة كثيرة؛ حاول بعد 15 دقيقة")
        row = self.db.one("SELECT * FROM pair_codes WHERE code_hash=?", (_h(_norm_code(code)),))
        ok = bool(row) and not row["used"] and row["expires"] > time.time()
        self.db.x("INSERT INTO device_pair_attempts(ip, ts, ok) VALUES(?,?,?)", (ip, time.time(), int(ok)))
        if not ok:
            raise ApiError(400, "bad_code", "رمز الربط غير صحيح أو منتهي")
        self.db.x("UPDATE pair_codes SET used=1 WHERE code_hash=?", (row["code_hash"],))
        did, token = "dev_" + secrets.token_hex(8), secrets.token_urlsafe(40)
        self.db.x("INSERT INTO devices(id, user_id, name, os, token_hash, created, last_seen) VALUES(?,?,?,?,?,?,?)",
                  (did, row["user_id"], (name or "computer").strip()[:60], (os_name or "")[:60], _h(token),
                   time.time(), time.time()))
        self.db.admin_log(row["user_id"], "device_paired", did, {"name": name, "os": os_name})
        return {"device_id": did, "token": token}

    def authenticate(self, token: str) -> dict | None:
        if not token:
            return None
        d = self.db.one("SELECT * FROM devices WHERE token_hash=? AND revoked=0", (_h(token),))
        if not d:
            return None
        u = self.app.auth.get_user(d["user_id"])
        if not u or u["status"] != "active":
            return None
        self.db.x("UPDATE devices SET last_seen=? WHERE id=?", (time.time(), d["id"]))
        d.pop("token_hash", None)
        return d

    # ---------------------------------------------------------------- devices (web, per user)
    def _device(self, uid: int, did: str, live: bool = False) -> dict:
        d = self.db.one("SELECT id, user_id, name, os, created, last_seen, revoked FROM devices WHERE id=? AND user_id=?",
                        (did, uid))
        if not d:
            raise ApiError(404, "not_found", "الجهاز غير موجود")
        if live and d["revoked"]:
            raise ApiError(409, "revoked", "تم إلغاء ربط هذا الجهاز")
        return d

    def list_devices(self, uid: int) -> list:
        rows = self.db.q("SELECT id, name, os, created, last_seen, revoked FROM devices WHERE user_id=? ORDER BY created DESC",
                         (uid,))
        now = time.time()
        for r in rows:
            r["online"] = not r["revoked"] and (now - (r["last_seen"] or 0)) < ONLINE_WINDOW
            r["active_task"] = (self.db.one("SELECT id, status FROM device_tasks WHERE device_id=? AND status IN "
                                            "('RUNNING','AWAITING_APPROVAL','PAUSED') ORDER BY created LIMIT 1", (r["id"],)))
        return rows

    def rename(self, uid: int, did: str, name: str) -> dict:
        self._device(uid, did)
        self.db.x("UPDATE devices SET name=? WHERE id=? AND user_id=?", ((name or "").strip()[:60] or "computer", did, uid))
        return self._device(uid, did)

    def revoke(self, uid: int, did: str) -> dict:
        self._device(uid, did)
        self.db.x("UPDATE devices SET revoked=1 WHERE id=? AND user_id=?", (did, uid))
        for t in self.db.q("SELECT id FROM device_tasks WHERE device_id=? AND status NOT IN ('COMPLETED','FAILED','CANCELLED')",
                           (did,)):
            self._set_status(t["id"], "CANCELLED", {"error": "تم إلغاء ربط الجهاز"})
        self.db.admin_log(uid, "device_revoked", did)
        self._notify()
        return {"revoked": did}

    # ---------------------------------------------------------------- tasks (web)
    def enqueue(self, uid: int, did: str, text: str, tier: str = "strong", depth: str = "careful") -> dict:
        text = (text or "").strip()
        if not text:
            raise ApiError(400, "empty", "اكتب المهمة أولاً")
        if len(text) > 20000:
            raise ApiError(413, "too_long", "المهمة طويلة جداً")
        self._device(uid, did, live=True)
        billing = getattr(self.app, "billing", None)
        if billing is not None:
            billing.check_and_count(uid, "task")
        tid, now = "tsk_" + secrets.token_hex(8), time.time()
        kind = "direct" if text.startswith("/") else "agent"
        self.db.x("INSERT INTO device_tasks(id, device_id, user_id, kind, payload, status, created, updated) "
                  "VALUES(?,?,?,?,?,?,?,?)", (tid, did, uid, kind, json.dumps({"text": text, "tier": tier, "depth": depth}, ensure_ascii=False),
                                              "QUEUED", now, now))
        self._event(tid, did, uid, "task_status", {"status": "QUEUED"})
        self._notify()
        return self.task(uid, tid)

    def _task_row(self, tid: str) -> dict | None:
        t = self.db.one("SELECT * FROM device_tasks WHERE id=?", (tid,))
        if t:
            t["payload"] = json.loads(t["payload"] or "{}")
            t["result"] = json.loads(t["result"]) if t["result"] else None
        return t

    def task(self, uid: int, tid: str) -> dict:
        t = self._task_row(tid)
        if not t or t["user_id"] != uid:
            raise ApiError(404, "not_found", "المهمة غير موجودة")
        return t

    def tasks(self, uid: int, did: str, limit: int = 50) -> list:
        self._device(uid, did)
        rows = self.db.q("SELECT id, kind, payload, status, created, updated FROM device_tasks WHERE device_id=? AND user_id=? "
                         "ORDER BY created DESC LIMIT ?", (did, uid, max(1, min(int(limit or 50), 200))))
        for r in rows:
            r["text"] = json.loads(r.pop("payload") or "{}").get("text", "")
        return rows

    def events(self, uid: int, tid: str, after: int = 0, wait: float = 0) -> dict:
        self.task(uid, tid)

        def check():
            return self.db.q("SELECT id, ts, type, data FROM device_events WHERE task_id=? AND user_id=? AND id>? "
                             "ORDER BY id LIMIT 500", (tid, uid, int(after or 0)))
        rows = self._wait(check, wait)
        for r in rows:
            r["data"] = json.loads(r["data"] or "{}")
        t = self.task(uid, tid)
        return {"events": rows, "status": t["status"], "result": t["result"],
                "next": rows[-1]["id"] if rows else int(after or 0)}

    def control(self, uid: int, tid: str, action: str) -> dict:
        if action not in ("stop", "cancel", "pause", "resume"):
            raise ApiError(400, "bad_action", "الإجراء غير معروف")
        t = self.task(uid, tid)
        if t["status"] in FINAL:
            raise ApiError(409, "finished", "المهمة انتهت")
        if t["status"] == "QUEUED" and action in ("stop", "cancel"):
            self._set_status(tid, "CANCELLED", {"error": "أُلغيت قبل التنفيذ"})
            return self.task(uid, tid)
        if action == "pause" and t["status"] == "QUEUED":
            raise ApiError(409, "not_running", "المهمة لم تبدأ بعد")
        self.db.x("INSERT INTO device_controls(task_id, device_id, action, ts) VALUES(?,?,?,?)",
                  (tid, t["device_id"], action, time.time()))
        self._event(tid, t["device_id"], uid, "control_requested", {"action": action})
        self._notify()
        return self.task(uid, tid)

    # ---------------------------------------------------------------- approvals
    def approvals(self, uid: int, did: str | None = None) -> list:
        sql, args = "SELECT * FROM device_approvals WHERE user_id=? AND status='pending'", [uid]
        if did:
            sql += " AND device_id=?"
            args.append(did)
        rows = self.db.q(sql + " ORDER BY created", args)
        for r in rows:
            r["request"] = json.loads(r["request"] or "{}")
        return rows

    def decide(self, uid: int, aid: str, approve: bool, by: str = "web") -> dict:
        a = self.db.one("SELECT * FROM device_approvals WHERE id=? AND user_id=?", (aid, uid))
        if not a:
            raise ApiError(404, "not_found", "طلب الموافقة غير موجود")
        if a["status"] != "pending":
            raise ApiError(409, "decided", "تم اتخاذ القرار مسبقاً")
        status = "approved" if approve else "denied"
        self.db.x("UPDATE device_approvals SET status=?, decided=?, decided_by=? WHERE id=?", (status, time.time(), by, aid))
        t = self._task_row(a["task_id"])
        if t and t["status"] == "AWAITING_APPROVAL":
            self._set_status(t["id"], "RUNNING")
        self._event(a["task_id"], a["device_id"], uid, "approval_resolved", {"approval_id": aid, "status": status, "by": by})
        self._notify()
        return {"id": aid, "status": status}

    # ---------------------------------------------------------------- device side
    def poll(self, dev: dict, wait: float = 25) -> dict:
        did = dev["id"]

        def check():
            ctl = self.db.q("SELECT id, task_id, action FROM device_controls WHERE device_id=? AND delivered=0 ORDER BY id",
                            (did,))
            if ctl:
                self.db.x("UPDATE device_controls SET delivered=1 WHERE id IN (%s)" % ",".join("?" * len(ctl)),
                          [c["id"] for c in ctl])
            tasks = []
            busy = self.db.one("SELECT id FROM device_tasks WHERE device_id=? AND status IN ('RUNNING','AWAITING_APPROVAL','PAUSED')",
                               (did,))
            if not busy:
                t = self.db.one("SELECT id FROM device_tasks WHERE device_id=? AND status='QUEUED' ORDER BY created LIMIT 1",
                                (did,))
                if t:
                    self._set_status(t["id"], "RUNNING")
                    row = self._task_row(t["id"])
                    tasks.append({"id": row["id"], "kind": row["kind"], "text": row["payload"].get("text", ""),
                                  "tier": row["payload"].get("tier", "strong"), "depth": row["payload"].get("depth", "careful")})
            return {"tasks": tasks, "controls": [{"task_id": c["task_id"], "action": c["action"]} for c in ctl]} \
                if (tasks or ctl) else None
        res = self._wait(check, wait)
        self.db.x("UPDATE devices SET last_seen=? WHERE id=?", (time.time(), did))
        return res or {"tasks": [], "controls": []}

    def _own_task(self, dev: dict, tid: str) -> dict:
        t = self._task_row(tid)
        if not t or t["device_id"] != dev["id"]:
            raise ApiError(404, "not_found", "unknown task for this device")
        return t

    def push_events(self, dev: dict, events: list) -> dict:
        n = 0
        for ev in (events or [])[:1000]:
            if not isinstance(ev, dict):
                continue
            t = self._own_task(dev, str(ev.get("task_id", "")))
            data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
            raw = json.dumps(data, ensure_ascii=False, default=str)
            if len(raw) > 32000:
                data = {"truncated": True, "preview": raw[:32000]}
            self._event(t["id"], dev["id"], t["user_id"], str(ev.get("type", "event"))[:40], data)
            n += 1
        self._notify()
        return {"stored": n}

    def report_status(self, dev: dict, tid: str, status: str, result=None) -> dict:
        t = self._own_task(dev, tid)
        if status not in STATES:
            raise ApiError(400, "bad_status", "unknown status")
        if t["status"] in FINAL:
            return {"status": t["status"]}
        self._set_status(tid, status, result)
        return {"status": status}

    def request_approval(self, dev: dict, tid: str, request: dict) -> dict:
        t = self._own_task(dev, tid)
        if t["status"] in FINAL:
            raise ApiError(409, "finished", "task already finished")
        aid = "apr_" + secrets.token_hex(8)
        self.db.x("INSERT INTO device_approvals(id, task_id, device_id, user_id, request, status, created) VALUES(?,?,?,?,?,?,?)",
                  (aid, tid, dev["id"], t["user_id"], json.dumps(request or {}, ensure_ascii=False, default=str),
                   "pending", time.time()))
        self._set_status(tid, "AWAITING_APPROVAL")
        self._event(tid, dev["id"], t["user_id"], "approval_request", {"approval_id": aid, "request": request or {}})
        self._notify()
        return {"id": aid}

    def approval_status(self, dev: dict, aid: str, wait: float = 0) -> dict:
        def check():
            a = self.db.one("SELECT status FROM device_approvals WHERE id=? AND device_id=?", (aid, dev["id"]))
            if not a:
                raise ApiError(404, "not_found", "unknown approval")
            return a if a["status"] != "pending" else None
        a = self._wait(check, wait)
        return {"id": aid, "status": a["status"] if a else "pending"}

    def device_decide(self, dev: dict, aid: str, approve: bool) -> dict:
        a = self.db.one("SELECT user_id FROM device_approvals WHERE id=? AND device_id=?", (aid, dev["id"]))
        if not a:
            raise ApiError(404, "not_found", "unknown approval")
        return self.decide(a["user_id"], aid, approve, by="local")

    def unpair_self(self, dev: dict) -> dict:
        return self.revoke(dev["user_id"], dev["id"])

    # ---------------------------------------------------------------- internals
    def _event(self, tid, did, uid, type_, data):
        self.db.x("INSERT INTO device_events(task_id, device_id, user_id, ts, type, data) VALUES(?,?,?,?,?,?)",
                  (tid, did, uid, time.time(), type_, json.dumps(data or {}, ensure_ascii=False, default=str)))

    def _set_status(self, tid: str, status: str, result=None):
        t = self.db.one("SELECT device_id, user_id FROM device_tasks WHERE id=?", (tid,))
        if not t:
            return
        if result is not None:
            self.db.x("UPDATE device_tasks SET status=?, updated=?, result=? WHERE id=?",
                      (status, time.time(), json.dumps(result, ensure_ascii=False, default=str), tid))
        else:
            self.db.x("UPDATE device_tasks SET status=?, updated=? WHERE id=?", (status, time.time(), tid))
        if status in FINAL:
            self.db.x("UPDATE device_approvals SET status='cancelled', decided=? WHERE task_id=? AND status='pending'",
                      (time.time(), tid))
        self._event(tid, t["device_id"], t["user_id"], "task_status", {"status": status})
        self._notify()
