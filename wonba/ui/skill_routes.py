"""HTTP routes of the skill system (desktop engine): the tree, evidence, growth, acquisition, checks and monitoring.

Registered on the UI server's route table (imported at the end of server.py). Same token, host and origin rules as
every /api route. Long steps (acquisition waits for the user's approval) run in a background thread; the page follows
them through the event stream (skill_pipeline, skill_status, approval_request) and GET /api/skill-engine/jobs/<id>.
Provider model ids are never returned here: a functional check names only its model kind ("real" or "stand-in").
"""
from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path

from .server import route

_JOBS: dict[str, dict] = {}
_JLOCK = threading.Lock()


def _job(kind: str, fn, *args) -> dict:
    jid = uuid.uuid4().hex[:10]
    with _JLOCK:
        _JOBS[jid] = {"id": jid, "kind": kind, "status": "running", "started": time.time()}
        for old in sorted(_JOBS, key=lambda k: _JOBS[k]["started"])[:-50]:
            _JOBS.pop(old, None)

    def run():
        try:
            res = fn(*args)
            st = "done"
        except PermissionError as e:
            res, st = {"ok": False, "error": f"not approved: {e}"}, "denied"
        except Exception as e:  # noqa: BLE001
            res, st = {"ok": False, "error": f"{type(e).__name__}: {e}"}, "failed"
        with _JLOCK:
            _JOBS[jid].update(status=st, result=res, ended=time.time())
    threading.Thread(target=run, daemon=True, name=f"wonba-skill-{kind}").start()
    return {"ok": True, "job": jid, "status": "running"}


def _goal(q, b) -> str:
    return str(b.get("goal") or (q.get("goal") or [""])[0] or "").strip()[:2000]


@route("GET", r"/api/skill-engine/tree")
def _tree(h, q, b):
    g = _goal(q, b)
    return h.mod("skills").tree([g] if g else None)


@route("GET", r"/api/skill-engine/evidence/([\w.-]+)")
def _evidence(h, q, b, name):
    sk = h.mod("skills")
    s = sk.discover().get(name)
    if not s:
        return {"ok": False, "error": "unknown skill", "_status": 404}
    notice = Path(s["path"], "NOTICE.md")
    return {"ok": True, "name": name, "manifest": sk.manifest(name), "status": sk.status_of(name),
            "status_row": sk.evidence.status(name), "registry": sk.registry.get(name), "versions": sk.registry.history(name),
            "runs": sk.evidence.runs(name, 30), "incidents": sk.evidence.incidents(30, name),
            "dependencies": sk.dependencies(name), "notice": notice.read_text(encoding="utf-8")[:4000] if notice.is_file() else ""}


@route("POST", r"/api/skill-engine/plan")
def _plan(h, q, b):
    g = _goal(q, b)
    if not g:
        raise ValueError("goal is required")
    return h.mod("skills").plan_growth(g, search=bool(b.get("search", True)))


@route("POST", r"/api/skill-engine/grow")
def _grow(h, q, b):
    g = _goal(q, b)
    if not g:
        raise ValueError("goal is required")
    return _job("grow", h.mod("skills").grow, g)


@route("POST", r"/api/skill-engine/acquire")
def _acquire(h, q, b):
    sk = h.mod("skills")
    repo = str(b.get("repo") or "").strip()
    if not repo or "/" not in repo:
        raise ValueError("repo (owner/name) is required")
    from ..skills import capabilities
    cap = capabilities.BY_ID.get(str(b.get("capability") or ""))
    return _job("acquire", lambda: sk.pipeline.acquire(repo, str(b.get("path") or ""), str(b.get("ref") or ""),
                                                       str(b.get("name") or ""), request=_goal(q, b), capability=cap))


@route("GET", r"/api/skill-engine/jobs/([\w]+)")
def _jobs(h, q, b, jid):
    with _JLOCK:
        j = _JOBS.get(jid)
        return dict(j) if j else {"ok": False, "error": "unknown job", "_status": 404}


@route("POST", r"/api/skill-engine/verify/([\w.-]+)")
def _verify(h, q, b, name):
    sk = h.mod("skills")
    if name not in sk.discover():
        return {"ok": False, "error": "unknown skill", "_status": 404}
    return sk.pipeline.verify(name, functional=bool(b.get("functional", True)), task=str(b.get("task") or ""))


@route("POST", r"/api/skill-engine/monitor")
def _monitor(h, q, b):
    return h.mod("skills").monitor.check(str(b.get("name") or ""), network=bool(b.get("network", True)))


@route("GET", r"/api/skill-engine/incidents")
def _incidents(h, q, b):
    sk = h.mod("skills")
    return {"ok": True, "incidents": sk.evidence.incidents(100, (q.get("name") or [""])[0], (q.get("status") or [""])[0]),
            "last_check": sk.app.db.kv_get("skills_monitor_last", None)}


@route("POST", r"/api/skill-engine/update/([\w.-]+)")
def _update(h, q, b, name):
    return _job("update", h.mod("skills").update_remote, name)


@route("POST", r"/api/skill-engine/rollback/([\w.-]+)")
def _rollback(h, q, b, name):
    return h.mod("skills").rollback(name, str(b.get("commit_sha") or ""))
