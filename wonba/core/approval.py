"""Permission & approval engine. Sensitive actions wait for an explicit human decision."""
from __future__ import annotations

import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field, asdict

from ..config import MANDATORY_ALWAYS, clamp_policy
from .risk import Assessment


@dataclass
class ApprovalRequest:
    id: str
    task_id: str
    tool: str
    summary: str
    details: dict
    categories: list
    reasons: list
    level: int
    created: float = field(default_factory=time.time)
    status: str = "pending"          # pending | approved | denied | expired | cancelled
    decided_by: str = ""
    scope: str = "once"              # once | task
    grantable: bool = True

    def to_dict(self):
        return asdict(self)


@dataclass
class Decision:
    approved: bool
    mode: str            # auto | user | blocked | denied | expired | stopped
    reason: str = ""
    request_id: str = ""


class ApprovalEngine:
    def __init__(self, policy: dict, events=None, audit=None, stop=None, timeout: float = 900):
        self.policy = clamp_policy(policy)
        self.events, self.audit, self.stop = events, audit, stop
        self.timeout = timeout
        self._pending: dict[str, ApprovalRequest] = {}
        self._waiters: dict[str, threading.Event] = {}
        self._grants = defaultdict(set)
        self._lock = threading.Lock()
        self.interactive = None    # optional callable(ApprovalRequest) -> (approved: bool, scope: str) for CLI

    def evaluate(self, assessment: Assessment, task_id: str = "") -> tuple[str, list]:
        need, why = "allow", []
        for cat in sorted(assessment.categories):
            mode = self.policy.get(cat, "ask")
            if mode == "block":
                return "block", [f"'{cat}' is blocked by policy"] + assessment.reasons
            if mode == "auto":
                continue
            if mode == "ask" and cat in self._grants[task_id]:
                continue
            need = "ask"
            why.append(cat)
        return need, why

    def request(self, tool: str, assessment: Assessment, summary: str, details: dict | None = None,
                task_id: str = "") -> Decision:
        verdict, why = self.evaluate(assessment, task_id)
        if verdict == "allow":
            return Decision(True, "auto")
        if verdict == "block":
            self._log("approval_blocked", tool=tool, summary=summary, risk=assessment.to_dict())
            return Decision(False, "blocked", "; ".join(why))
        if self.stop is not None and self.stop.stopped:
            return Decision(False, "stopped", "emergency stop is active")
        req = ApprovalRequest(
            id=uuid.uuid4().hex[:12], task_id=task_id, tool=tool, summary=summary, details=details or {},
            categories=sorted(assessment.categories), reasons=assessment.reasons, level=assessment.level,
            grantable=not (set(assessment.categories) & (MANDATORY_ALWAYS | {"credential", "security_tamper"})))
        ev = threading.Event()
        with self._lock:
            self._pending[req.id] = req
            self._waiters[req.id] = ev
        self._log("approval_requested", request=req.to_dict())
        if self.events:
            self.events.emit("approval_request", request=req.to_dict())
        if self.interactive:
            try:
                ok, scope = self.interactive(req)
            except Exception:
                ok, scope = False, "once"
            self.decide(req.id, ok, scope, by="cli")
        deadline = time.time() + self.timeout
        while not ev.wait(0.25):
            if self.stop is not None and self.stop.stopped:
                self._finish(req, "cancelled", "stop")
                return Decision(False, "stopped", "emergency stop", req.id)
            if time.time() > deadline:
                self._finish(req, "expired", "timeout")
                return Decision(False, "expired", "no decision before timeout", req.id)
        if req.status == "approved":
            return Decision(True, "user", "approved", req.id)
        mode = {"cancelled": "stopped", "expired": "expired"}.get(req.status, "denied")
        return Decision(False, mode, req.status, req.id)

    def decide(self, request_id: str, approve: bool, scope: str = "once", by: str = "user") -> dict:
        with self._lock:
            req = self._pending.get(request_id)
            if not req or req.status != "pending":
                return {"ok": False, "error": "unknown or already decided request"}
            if approve and scope == "task" and req.grantable:
                self._grants[req.task_id].update(req.categories)
            req.scope = scope if (approve and req.grantable) else "once"
        self._finish(req, "approved" if approve else "denied", by)
        return {"ok": True, "status": req.status}

    def _finish(self, req: ApprovalRequest, status: str, by: str):
        with self._lock:
            req.status, req.decided_by = status, by
            self._pending.pop(req.id, None)
            ev = self._waiters.pop(req.id, None)
        self._log("approval_decided", request_id=req.id, status=status, by=by, tool=req.tool, summary=req.summary)
        if self.events:
            self.events.emit("approval_resolved", request_id=req.id, status=status, by=by)
        if ev:
            ev.set()

    def grant(self, task_id: str, categories) -> list:
        """Pre-approve 'ask'-level categories for one task (after the user approved the task as a whole).
        Categories that always need their own approval, or are blocked, are never granted this way."""
        ok = [c for c in categories if self.policy.get(c, "ask") == "ask"]
        with self._lock:
            self._grants[task_id].update(ok)
        self._log("approval_granted", task_id=task_id, categories=ok)
        return ok

    def cancel_task(self, task_id: str, reason: str = "stopped"):
        for r in self.pending():
            if r.get("task_id") == task_id:
                req = self._pending.get(r["id"])
                if req is not None:
                    self._finish(req, "cancelled", reason)

    def pending(self) -> list:
        with self._lock:
            return [r.to_dict() for r in self._pending.values()]

    def cancel_all(self, reason="stop"):
        for rid in [r["id"] for r in self.pending()]:
            req = self._pending.get(rid)
            if req:
                self._finish(req, "cancelled", reason)

    def clear_task(self, task_id: str):
        self._grants.pop(task_id, None)

    def _log(self, type_, **kw):
        if self.audit:
            self.audit.record(type_, **kw)
