"""Evidence, live status and incidents of skills (SQLite tables in the desktop database).

skill_evidence   every check that ran: format, context, functional, command, monitor checks. One row per run, kept.
skill_status     the live status of each skill: installed | active | failed | update_available | disabled, with reason.
skill_incidents  monitoring incidents: detected problem, evidence, cause, action taken, open/resolved.
Nothing here is computed or estimated: rows are written only by code that ran a check.
"""
from __future__ import annotations

import json
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS skill_evidence(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, kind TEXT, ok INTEGER,
    detail TEXT, model TEXT, commit_sha TEXT, task_id TEXT, at REAL);
CREATE INDEX IF NOT EXISTS skill_evidence_name ON skill_evidence(name, id);
CREATE TABLE IF NOT EXISTS skill_status(name TEXT PRIMARY KEY, status TEXT, reason TEXT, updated_at REAL, last_check REAL,
    upstream_sha TEXT, extra TEXT);
CREATE TABLE IF NOT EXISTS skill_incidents(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, kind TEXT, severity TEXT,
    evidence TEXT, cause TEXT, action TEXT, status TEXT, at REAL, resolved_at REAL);
"""


class SkillEvidence:
    def __init__(self, app):
        self.app, self.db = app, app.db
        with self.db.lock:
            self.db.conn.executescript(SCHEMA)

    # ---- test runs
    def record(self, name: str, kind: str, ok: bool, detail: dict | None = None, model: str = "", commit_sha: str = "",
               task_id: str = "") -> int:
        self.db.execute("INSERT INTO skill_evidence(name,kind,ok,detail,model,commit_sha,task_id,at) VALUES(?,?,?,?,?,?,?,?)",
                        (name, kind, int(bool(ok)), json.dumps(detail or {}, ensure_ascii=False, default=str)[:20000], model,
                         commit_sha, task_id, time.time()))
        row = self.db.one("SELECT max(id) AS id FROM skill_evidence WHERE name=?", (name,))
        return int(row["id"]) if row and row["id"] is not None else 0

    def runs(self, name: str, limit: int = 30) -> list[dict]:
        rows = self.db.query("SELECT * FROM skill_evidence WHERE name=? ORDER BY id DESC LIMIT ?", (name, limit))
        for r in rows:
            r["ok"] = bool(r["ok"])
            try:
                r["detail"] = json.loads(r["detail"] or "{}")
            except ValueError:
                r["detail"] = {}
        return rows

    def latest(self, name: str) -> dict:
        """The newest run of each kind: {kind: row}."""
        out: dict = {}
        for r in self.runs(name, 60):
            out.setdefault(r["kind"], r)
        return out

    def forget(self, name: str):
        self.db.execute("DELETE FROM skill_status WHERE name=?", (name,))

    # ---- status
    def set_status(self, name: str, status: str, reason: str = "", **extra) -> None:
        old = self.status(name) or {}
        ex = {**(old.get("extra") or {}), **extra}
        self.db.execute("INSERT OR REPLACE INTO skill_status(name,status,reason,updated_at,last_check,upstream_sha,extra) "
                        "VALUES(?,?,?,?,?,?,?)", (name, status, reason, time.time(), old.get("last_check"),
                                                  old.get("upstream_sha") or "", json.dumps(ex, ensure_ascii=False)))
        self.app.events.emit("skill_status", name=name, status=status, reason=reason[:300])

    def checked(self, name: str, upstream_sha: str = "") -> None:
        self.db.execute("UPDATE skill_status SET last_check=?, upstream_sha=COALESCE(NULLIF(?, ''), upstream_sha) WHERE name=?",
                        (time.time(), upstream_sha, name))

    def status(self, name: str) -> dict | None:
        r = self.db.one("SELECT * FROM skill_status WHERE name=?", (name,))
        if r:
            try:
                r["extra"] = json.loads(r["extra"] or "{}")
            except ValueError:
                r["extra"] = {}
        return r

    def statuses(self) -> dict:
        out = {}
        for r in self.db.query("SELECT * FROM skill_status"):
            try:
                r["extra"] = json.loads(r["extra"] or "{}")
            except ValueError:
                r["extra"] = {}
            out[r["name"]] = r
        return out

    # ---- incidents
    def incident(self, name: str, kind: str, severity: str, evidence: dict, cause: str, action: str, status: str = "open") -> int:
        dup = self.db.one("SELECT id FROM skill_incidents WHERE name=? AND kind=? AND status='open'", (name, kind))
        if dup:                                   # the same open problem is updated, not repeated
            self.db.execute("UPDATE skill_incidents SET evidence=?, cause=?, action=?, at=? WHERE id=?",
                            (json.dumps(evidence, ensure_ascii=False, default=str)[:8000], cause, action, time.time(), dup["id"]))
            return int(dup["id"])
        self.db.execute("INSERT INTO skill_incidents(name,kind,severity,evidence,cause,action,status,at) VALUES(?,?,?,?,?,?,?,?)",
                        (name, kind, severity, json.dumps(evidence, ensure_ascii=False, default=str)[:8000], cause, action, status,
                         time.time()))
        row = self.db.one("SELECT max(id) AS id FROM skill_incidents")
        self.app.audit.record("skill_incident", skill=name, kind=kind, severity=severity, cause=cause[:300], action=action[:300])
        self.app.events.emit("skill_incident", name=name, kind=kind, severity=severity)
        return int(row["id"])

    def resolve(self, name: str, kind: str, action: str) -> int:
        rows = self.db.query("SELECT id FROM skill_incidents WHERE name=? AND kind=? AND status='open'", (name, kind))
        for r in rows:
            self.db.execute("UPDATE skill_incidents SET status='resolved', action=action || ' | ' || ?, resolved_at=? WHERE id=?",
                            (action, time.time(), r["id"]))
        return len(rows)

    def incidents(self, limit: int = 50, name: str = "", status: str = "") -> list[dict]:
        q, args = "SELECT * FROM skill_incidents WHERE 1=1", []
        if name:
            q += " AND name=?"
            args.append(name)
        if status:
            q += " AND status=?"
            args.append(status)
        rows = self.db.query(q + " ORDER BY id DESC LIMIT ?", (*args, limit))
        for r in rows:
            try:
                r["evidence"] = json.loads(r["evidence"] or "{}")
            except ValueError:
                r["evidence"] = {}
        return rows
