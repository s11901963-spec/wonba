"""Evidence, live status, the acquisition status machine and incidents of skills (SQLite tables in the desktop
database).

skill_evidence       every check that ran: format, context, functional, command, monitor checks. One row per run, kept.
skill_status         the live status of each INSTALLED skill: installed | active | failed | update_available |
                     disabled, with reason. This is the final state of the status machine below.
skill_pipeline_runs  one row per acquisition attempt, updated as it moves through the status machine:
                     DISCOVERED -> UNDER_REVIEW -> APPROVED -> DOWNLOADED -> INTEGRATING -> TESTING -> ACTIVE
                     (or FAILED at any step; a later monitor pass can move an ACTIVE skill to UPDATE_AVAILABLE or
                     DISABLED). This sits above the low/medium/high security vetting in vetting.py, which still
                     decides UNDER_REVIEW -> FAILED on its own (a HIGH-risk candidate never reaches APPROVED) and is
                     shown at every stage, not replaced by it.
skill_incidents      monitoring incidents: detected problem, evidence, cause, action taken, open/resolved.
Nothing here is computed or estimated: rows are written only by code that ran a check or a real pipeline step.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS skill_evidence(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, kind TEXT, ok INTEGER,
    detail TEXT, model TEXT, commit_sha TEXT, task_id TEXT, at REAL);
CREATE INDEX IF NOT EXISTS skill_evidence_name ON skill_evidence(name, id);
CREATE TABLE IF NOT EXISTS skill_status(name TEXT PRIMARY KEY, status TEXT, reason TEXT, updated_at REAL, last_check REAL,
    upstream_sha TEXT, extra TEXT);
CREATE TABLE IF NOT EXISTS skill_incidents(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, kind TEXT, severity TEXT,
    evidence TEXT, cause TEXT, action TEXT, status TEXT, at REAL, resolved_at REAL);
CREATE TABLE IF NOT EXISTS skill_pipeline_runs(id TEXT PRIMARY KEY, name TEXT, repo TEXT, path TEXT, stage TEXT,
    detail TEXT, error TEXT, task_id TEXT, started_at REAL, updated_at REAL);
CREATE INDEX IF NOT EXISTS skill_pipeline_runs_name ON skill_pipeline_runs(name, updated_at);
"""

# the acquisition status machine (System 2 refinement): a candidate moves forward one stage at a time, left to right,
# and can only ever move to FAILED out of turn. Nothing here replaces vetting's low/medium/high risk; UNDER_REVIEW
# is exactly where that risk is computed, and a HIGH risk result ends the run at FAILED instead of reaching APPROVED.
STAGES = ("discovered", "under_review", "approved", "downloaded", "integrating", "testing", "active", "failed",
          "disabled", "update_available")
_ORDER = {s: i for i, s in enumerate(("discovered", "under_review", "approved", "downloaded", "integrating", "testing", "active"))}


class SkillEvidence:
    def __init__(self, app):
        self.app, self.db = app, app.db
        with self.db.lock:
            self.db.conn.executescript(SCHEMA)
            for ddl in ("ALTER TABLE skill_status ADD COLUMN stage TEXT", "ALTER TABLE skill_status ADD COLUMN stage_at REAL"):
                try:
                    self.db.conn.execute(ddl)
                except sqlite3.OperationalError:
                    pass                      # column already added by an earlier run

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

    # ---- status (the final states of the status machine, kept for an installed skill)
    def set_status(self, name: str, status: str, reason: str = "", **extra) -> None:
        old = self.status(name) or {}
        ex = {**(old.get("extra") or {}), **extra}
        stage = status if status in STAGES else old.get("stage") or status
        self.db.execute("INSERT OR REPLACE INTO skill_status(name,status,reason,updated_at,last_check,upstream_sha,extra,stage,stage_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?)", (name, status, reason, time.time(), old.get("last_check"),
                                                      old.get("upstream_sha") or "", json.dumps(ex, ensure_ascii=False),
                                                      stage, time.time()))
        self.app.events.emit("skill_status", name=name, status=status, reason=reason[:300], stage=stage)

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

    # ---- acquisition status machine (one row per attempt; see STAGES above)
    def start_run(self, repo: str, path: str, task_id: str = "", name: str = "") -> str:
        rid = uuid.uuid4().hex[:12]
        now = time.time()
        self.db.execute("INSERT INTO skill_pipeline_runs(id,name,repo,path,stage,detail,error,task_id,started_at,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?)", (rid, name, repo, path, "discovered", "{}", "", task_id, now, now))
        self.app.events.emit("skill_stage", run=rid, name=name, repo=repo, path=path, stage="discovered")
        return rid

    def set_run_stage(self, run_id: str, stage: str, name: str = "", detail: dict | None = None, error: str = "") -> None:
        if stage not in STAGES:
            raise ValueError(f"unknown stage '{stage}'")
        row = self.db.one("SELECT name, stage FROM skill_pipeline_runs WHERE id=?", (run_id,))
        if row is None:
            return
        if stage != "failed" and _ORDER.get(stage, -1) < _ORDER.get(row["stage"], -1):
            raise ValueError(f"stage machine cannot go backwards from '{row['stage']}' to '{stage}'")
        nm = name or row["name"]
        self.db.execute("UPDATE skill_pipeline_runs SET stage=?, detail=?, error=?, name=?, updated_at=? WHERE id=?",
                        (stage, json.dumps(detail or {}, ensure_ascii=False, default=str)[:8000], error[:2000], nm, time.time(), run_id))
        self.app.events.emit("skill_stage", run=run_id, name=nm, stage=stage, error=error[:300] if error else "")

    def run(self, run_id: str) -> dict | None:
        r = self.db.one("SELECT * FROM skill_pipeline_runs WHERE id=?", (run_id,))
        if r:
            try:
                r["detail"] = json.loads(r["detail"] or "{}")
            except ValueError:
                r["detail"] = {}
        return r

    def runs_for(self, name: str, limit: int = 10) -> list[dict]:
        rows = self.db.query("SELECT * FROM skill_pipeline_runs WHERE name=? ORDER BY started_at DESC LIMIT ?", (name, limit))
        for r in rows:
            try:
                r["detail"] = json.loads(r["detail"] or "{}")
            except ValueError:
                r["detail"] = {}
        return rows

    def stage_of(self, name: str) -> str:
        """The furthest stage reached: the persistent status for an installed skill, else its latest acquisition run."""
        st = self.status(name)
        if st and st.get("stage"):
            return st["stage"]
        rows = self.runs_for(name, 1)
        return rows[0]["stage"] if rows else ""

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
