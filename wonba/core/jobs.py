"""System 5: a real, persistent background job queue (SQLite-backed, not a browser timer).

Jobs survive a server restart: everything is re-read from SQLite on start; anything left ``running`` from a
previous process is requeued (up to its retry limit) or marked ``failed`` -- never silently dropped. One worker
thread drains ``queued`` jobs (sequential, to respect a shared 2-CPU box); one idle-scanner thread watches
per-conversation activity and enqueues "idle conversation analysis" jobs after the conversation has been quiet
for ``memory.idle_seconds`` (default 90s, override per test/config). A new message from the user cancels/postpones
the pending idle job for that conversation instead of letting it race the new message.
"""
from __future__ import annotations

import json
import threading
import time
import uuid

STATUSES = ("queued", "running", "done", "failed", "cancelled")

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
    id TEXT PRIMARY KEY, type TEXT, status TEXT,
    payload TEXT, checkpoint TEXT, conversation_id TEXT,
    retry_count INTEGER DEFAULT 0, max_retries INTEGER DEFAULT 2, timeout REAL DEFAULT 60,
    created REAL, started REAL, finished REAL, error TEXT);
CREATE TABLE IF NOT EXISTS conversation_activity(
    conversation_id TEXT PRIMARY KEY, last_message REAL, last_analyzed REAL, pending_job TEXT);
"""


class Job:
    """Thin view over one `jobs` row, passed to handlers."""

    def __init__(self, queue: "JobQueue", row: dict):
        self.queue = queue
        self.id = row["id"]
        self.type = row["type"]
        self.payload = json.loads(row["payload"] or "{}")
        self.checkpoint = json.loads(row["checkpoint"] or "{}")
        self.conversation_id = row.get("conversation_id") or ""
        self.retry_count = row.get("retry_count", 0)

    def checkpoint_save(self, data: dict):
        self.checkpoint = data
        self.queue.db.execute("UPDATE jobs SET checkpoint=? WHERE id=?", (json.dumps(data, ensure_ascii=False), self.id))

    def cancelled(self) -> bool:
        row = self.queue.db.one("SELECT status FROM jobs WHERE id=?", (self.id,))
        return bool(row) and row["status"] == "cancelled"


class JobQueue:
    """App module ``jobs``. ``register_handler(type, fn)`` from any other module; ``fn(app, Job) -> dict|None``."""

    def __init__(self, app):
        self.app = app
        self.db = app.db
        self.db.execute(SCHEMA.split(";")[0])
        for stmt in SCHEMA.split(";"):
            s = stmt.strip()
            if s:
                self.db.execute(s)
        self._handlers: dict[str, callable] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self.idle_seconds = float(app.settings.get("memory.idle_seconds", 90))
        self._recover_on_startup()
        self._worker = threading.Thread(target=self._worker_loop, daemon=True, name="wonba-jobs")
        self._idle = threading.Thread(target=self._idle_loop, daemon=True, name="wonba-idle")
        self._worker.start()
        self._idle.start()

    # ------------------------------------------------------------------ handlers
    def register_handler(self, job_type: str, fn):
        self._handlers[job_type] = fn

    # ------------------------------------------------------------------ lifecycle
    def _recover_on_startup(self):
        for row in self.db.query("SELECT * FROM jobs WHERE status='running'"):
            if row["retry_count"] >= row["max_retries"]:
                self.db.execute("UPDATE jobs SET status='failed', finished=?, error=? WHERE id=?",
                                (time.time(), "interrupted (restart) and out of retries", row["id"]))
            else:
                self.db.execute("UPDATE jobs SET status='queued', retry_count=retry_count+1, started=NULL WHERE id=?",
                                (row["id"],))
        self.app.audit.record("jobs_recovered")

    def stop(self):
        self._stop.set()

    # ------------------------------------------------------------------ enqueue / cancel / query
    def enqueue(self, job_type: str, payload: dict | None = None, conversation_id: str = "",
                max_retries: int = 2, timeout: float = 60.0, dedupe: bool = True) -> str | None:
        """Create a job; returns None (no job made) if an identical queued/running job already exists."""
        with self._lock:
            if dedupe:
                existing = self.db.one(
                    "SELECT id FROM jobs WHERE type=? AND conversation_id=? AND status IN ('queued','running')",
                    (job_type, conversation_id))
                if existing:
                    return None
            jid = uuid.uuid4().hex[:16]
            self.db.execute(
                "INSERT INTO jobs(id,type,status,payload,checkpoint,conversation_id,retry_count,max_retries,timeout,created)"
                " VALUES(?,?,?,?,?,?,0,?,?,?)",
                (jid, job_type, "queued", json.dumps(payload or {}, ensure_ascii=False), "{}", conversation_id,
                 max_retries, timeout, time.time()))
            self.app.events.emit("job_queued", id=jid, type=job_type, conversation_id=conversation_id)
            return jid

    def cancel(self, job_id: str) -> bool:
        row = self.db.one("SELECT status FROM jobs WHERE id=?", (job_id,))
        if not row or row["status"] not in ("queued", "running"):
            return False
        self.db.execute("UPDATE jobs SET status='cancelled', finished=? WHERE id=?", (time.time(), job_id))
        self.app.events.emit("job_cancelled", id=job_id)
        return True

    def get(self, job_id: str) -> dict | None:
        return self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))

    def list(self, status: str | None = None, limit: int = 50) -> list[dict]:
        if status:
            return self.db.query("SELECT * FROM jobs WHERE status=? ORDER BY created DESC LIMIT ?", (status, limit))
        return self.db.query("SELECT * FROM jobs ORDER BY created DESC LIMIT ?", (limit,))

    # ------------------------------------------------------------------ idle-conversation helpers
    def touch_conversation(self, conversation_id: str):
        """Record new activity; cancel/postpone that conversation's pending idle-analysis job."""
        now = time.time()
        row = self.db.one("SELECT pending_job FROM conversation_activity WHERE conversation_id=?", (conversation_id,))
        if row and row.get("pending_job"):
            self.cancel(row["pending_job"])
        if row:
            self.db.execute("UPDATE conversation_activity SET last_message=?, pending_job=NULL WHERE conversation_id=?",
                            (now, conversation_id))
        else:
            self.db.execute("INSERT INTO conversation_activity(conversation_id,last_message,last_analyzed,pending_job)"
                            " VALUES(?,?,0,NULL)", (conversation_id, now))

    def mark_analyzed(self, conversation_id: str):
        self.db.execute("UPDATE conversation_activity SET last_analyzed=? WHERE conversation_id=?",
                        (time.time(), conversation_id))

    # ------------------------------------------------------------------ worker threads
    def _idle_loop(self):
        while not self._stop.is_set():
            try:
                self._scan_idle()
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(1.0)

    def _scan_idle(self):
        if not bool(self.app.settings.get("memory.auto_collect", True)):
            return
        now = time.time()
        for row in self.db.query("SELECT * FROM conversation_activity"):
            cid = row["conversation_id"]
            if row.get("pending_job"):
                continue
            if now - (row["last_message"] or 0) < self.idle_seconds:
                continue
            if (row["last_analyzed"] or 0) >= (row["last_message"] or 0):
                continue  # nothing new since last analysis
            jid = self.enqueue("idle_conversation_analysis", {"conversation_id": cid}, conversation_id=cid)
            if jid:
                self.db.execute("UPDATE conversation_activity SET pending_job=? WHERE conversation_id=?", (jid, cid))

    def _worker_loop(self):
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(0.3)

    def _tick(self):
        # timeout watchdog for anything running too long
        for row in self.db.query("SELECT * FROM jobs WHERE status='running'"):
            if row["started"] and time.time() - row["started"] > (row["timeout"] or 60):
                self.db.execute("UPDATE jobs SET status='failed', finished=?, error='timeout' WHERE id=?",
                                (time.time(), row["id"]))
                self.app.events.emit("job_failed", id=row["id"], type=row["type"], error="timeout")
        row = self.db.one("SELECT * FROM jobs WHERE status='queued' ORDER BY created ASC LIMIT 1")
        if not row:
            return
        handler = self._handlers.get(row["type"])
        if not handler:
            return  # not registered yet (module still loading) -- try again next tick
        self.db.execute("UPDATE jobs SET status='running', started=? WHERE id=?", (time.time(), row["id"]))
        self.app.events.emit("job_started", id=row["id"], type=row["type"])
        job = Job(self, self.db.one("SELECT * FROM jobs WHERE id=?", (row["id"],)))
        try:
            result = handler(self.app, job) or {}
            cur = self.db.one("SELECT status FROM jobs WHERE id=?", (job.id,))
            if cur and cur["status"] == "cancelled":
                return
            self.db.execute("UPDATE jobs SET status='done', finished=?, checkpoint=? WHERE id=?",
                            (time.time(), json.dumps(result, ensure_ascii=False), job.id))
            self.app.events.emit("job_done", id=job.id, type=row["type"], result=result)
        except Exception as e:  # noqa: BLE001
            retry = row["retry_count"] + 1
            if retry < row["max_retries"]:
                self.db.execute("UPDATE jobs SET status='queued', retry_count=?, error=? WHERE id=?",
                                (retry, f"{type(e).__name__}: {e}", job.id))
            else:
                self.db.execute("UPDATE jobs SET status='failed', finished=?, retry_count=?, error=? WHERE id=?",
                                (time.time(), retry, f"{type(e).__name__}: {e}", job.id))
            self.app.events.emit("job_failed", id=job.id, type=row["type"], error=str(e))
        finally:
            if row["conversation_id"]:
                self.db.execute("UPDATE conversation_activity SET pending_job=NULL WHERE conversation_id=? AND pending_job=?",
                                (row["conversation_id"], job.id))

    def register_tools(self, reg):
        from ..agent.tools import Tool
        reg.register(Tool("jobs_list", "List recent background jobs and their status.",
                          {"type": "object", "properties": {"status": {"type": "string"}, "limit": {"type": "integer"}}},
                          lambda a, c: {"jobs": self.list(a.get("status"), int(a.get("limit", 20)))},
                          categories=("read",), group="jobs"))
