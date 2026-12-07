"""Project Execution Engine: turns a request into a persistent, resumable project of staged tasks.

Everything is recorded in SQLite (pm_projects, pm_tasks, pm_events). Each task walks the pipeline
UNDERSTAND -> ANALYZE -> PLAN -> SEARCH_TOOLS -> SEARCH_SKILLS -> PREPARE_ENVIRONMENT -> EXECUTE -> OBSERVE -> TEST
-> (FIX) -> VERIFY -> SAVE -> REPORT and is persisted after every stage. EXECUTE delegates to the orchestrator
(app.agent.run); TEST/VERIFY read the orchestrator's verification gate and result status. Nothing is invented:
stages with nothing real to do are recorded as `skipped` with a reason, and REPORT.md is built only from events.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

from .tools import Tool

STAGES = ["UNDERSTAND", "ANALYZE", "PLAN", "SEARCH_TOOLS", "SEARCH_SKILLS", "PREPARE_ENVIRONMENT", "EXECUTE",
          "OBSERVE", "TEST", "FIX", "VERIFY", "SAVE", "REPORT"]
RETRY_STAGES = ("EXECUTE", "OBSERVE", "TEST", "FIX", "VERIFY")
# orchestrator statuses that retrying cannot fix (need a human, a model or an approval)
NO_RETRY = {"denied": "approval denied", "blocked": "blocked by policy", "stopped": "stopped",
            "needs_model": "needs a language model for this request"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS pm_projects(id TEXT PRIMARY KEY, name TEXT, goal TEXT, status TEXT, priority INTEGER DEFAULT 50,
    created REAL, updated REAL, workspace TEXT);
CREATE TABLE IF NOT EXISTS pm_tasks(id TEXT PRIMARY KEY, project_id TEXT, seq INTEGER, title TEXT, detail TEXT,
    priority INTEGER DEFAULT 50, depends_on TEXT DEFAULT '[]', stage TEXT DEFAULT '', status TEXT DEFAULT 'PENDING',
    attempts INTEGER DEFAULT 0, last_error TEXT DEFAULT '', heartbeat_at REAL, result TEXT DEFAULT '{}',
    started REAL, finished REAL);
CREATE TABLE IF NOT EXISTS pm_events(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, project_id TEXT, task_id TEXT,
    stage TEXT, from_status TEXT, to_status TEXT, outcome TEXT, message TEXT, evidence TEXT DEFAULT '{}');
CREATE INDEX IF NOT EXISTS pm_tasks_project ON pm_tasks(project_id);
CREATE INDEX IF NOT EXISTS pm_events_task ON pm_events(task_id);
"""

_SPLIT = re.compile(r"\s+(?:ثم|then|and then|بعدها|بعد ذلك|afterwards|after that)\s+|\s*[،,]\s*و(?=[^\s\d])|;\s*|\s+،\s+",
                    re.I)
_LIST_LINE = re.compile(r"^\s*(?:\d+\s*[\.\)\-:–]|[٠-٩]+\s*[\.\)\-:–]|[-*•●▪]\s+)\s*(.+\S)\s*$")


def _slug(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", (name or "").strip(), flags=re.U).strip("-_")
    return (s[:48] or "project")


def heuristic_split(text: str) -> list[str]:
    """Deterministic split: numbered/bulleted lines, else 'ثم'/'then'/'، و' separators, else one task."""
    text = (text or "").strip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    items = [m.group(1).strip() for m in (_LIST_LINE.match(ln) for ln in lines) if m]
    if len(items) >= 2:
        return items
    flat = " ".join(lines) if lines else text
    flat = re.sub(r"^(?:أولا|أولاً|اولا|first(?:ly)?)\s*[:،,]?\s*", "", flat, flags=re.I)
    parts = [p.strip(" .،,؛;") for p in _SPLIT.split(flat) if p and p.strip(" .،,؛;")]
    return parts if len(parts) >= 2 else [flat or text]


class ProjectEngine:
    def __init__(self, app):
        self.app = app
        self.db = app.db
        self.db.conn.executescript(SCHEMA)
        self.interrupted = self._interrupt_stale()

    # ------------------------------------------------------------------ settings
    @property
    def max_attempts(self) -> int:
        try:
            return max(1, int(self.app.settings.get("pm.max_attempts", 3)))
        except (TypeError, ValueError):
            return 3

    @property
    def stuck_minutes(self) -> float:
        try:
            return float(self.app.settings.get("pm.stuck_minutes", 15))
        except (TypeError, ValueError):
            return 15.0

    # ------------------------------------------------------------------ low-level records
    def _event(self, project_id, task_id, stage, from_status, to_status, outcome, message, evidence=None):
        self.db.execute("INSERT INTO pm_events(ts,project_id,task_id,stage,from_status,to_status,outcome,message,evidence) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (time.time(), project_id, task_id, stage, from_status, to_status, outcome, message,
                         json.dumps(evidence or {}, ensure_ascii=False, default=str)))

    def _interrupt_stale(self) -> list[str]:
        ids = []
        for t in self.db.query("SELECT id, project_id, stage FROM pm_tasks WHERE status='RUNNING'"):
            self.db.execute("UPDATE pm_tasks SET status='INTERRUPTED', last_error=? WHERE id=?",
                            ("process ended while task was running (stage %s)" % (t["stage"] or "-"), t["id"]))
            self._event(t["project_id"], t["id"], t["stage"], "RUNNING", "INTERRUPTED", "interrupted",
                        "task was RUNNING when a previous process ended", {"last_stage": t["stage"]})
            ids.append(t["id"])
        return ids

    def _task(self, task_id) -> dict | None:
        r = self.db.one("SELECT * FROM pm_tasks WHERE id=?", (task_id,))
        return self._decode(r) if r else None

    @staticmethod
    def _decode(r: dict) -> dict:
        r = dict(r)
        r["depends_on"] = json.loads(r.get("depends_on") or "[]")
        r["result"] = json.loads(r.get("result") or "{}")
        return r

    def _project(self, project_id) -> dict:
        p = self.db.one("SELECT * FROM pm_projects WHERE id=?", (project_id,))
        if not p:
            raise KeyError(f"unknown project {project_id}")
        return p

    def _save_task(self, t: dict, **fields):
        t.update(fields)
        self.db.execute("UPDATE pm_tasks SET stage=?, status=?, attempts=?, last_error=?, heartbeat_at=?, result=?, "
                        "started=?, finished=?, title=?, detail=?, priority=?, depends_on=? WHERE id=?",
                        (t["stage"], t["status"], t["attempts"], t["last_error"], time.time(),
                         json.dumps(t["result"], ensure_ascii=False, default=str), t["started"], t["finished"],
                         t["title"], t["detail"], t["priority"], json.dumps(t["depends_on"]), t["id"]))

    # ------------------------------------------------------------------ planning
    def _model_plan(self, goal: str) -> tuple[list[dict] | None, str]:
        app = self.app
        if app.offline:
            return None, "offline: heuristic planning"
        llm = getattr(app, "llm", None)
        try:
            if llm is None or not llm.available:
                return None, "no model available: heuristic planning"
        except Exception:
            return None, "no model available: heuristic planning"
        prompt = ("Break the request into an ordered list of concrete tasks. Reply with ONLY a JSON array of objects "
                  '{"title": str, "detail": str, "depends_on": [1-based task numbers]}. Max 12 tasks. Same language '
                  "as the request.\n\nRequest:\n" + goal)
        try:
            res = llm.chat([{"role": "user", "content": prompt}], stream=False)
            m = re.search(r"\[.*\]", res.content or "", re.S)
            data = json.loads(m.group(0)) if m else None
            if not isinstance(data, list) or not data:
                return None, "model reply was not a JSON task list: heuristic planning"
            out = []
            for d in data[:12]:
                if not isinstance(d, dict) or not str(d.get("title", "")).strip():
                    return None, "model task list malformed: heuristic planning"
                deps = [int(x) for x in (d.get("depends_on") or []) if str(x).isdigit()]
                out.append({"title": str(d["title"]).strip()[:200], "detail": str(d.get("detail") or d["title"]).strip(),
                            "deps": deps})
            return out, "model plan"
        except Exception as e:  # noqa: BLE001
            return None, f"model planning failed ({type(e).__name__}): heuristic planning"

    def plan(self, goal: str) -> tuple[list[dict], str]:
        """Return ([{title, detail, deps(1-based indices)}], source)."""
        tasks, src = self._model_plan(goal)
        if tasks:
            return tasks, src
        parts = heuristic_split(goal)
        return [{"title": p[:120], "detail": p, "deps": [i] if i else []} for i, p in enumerate(parts)], src

    def new_project(self, goal: str, name: str = "", priority: int = 50, plan: list | None = None) -> dict:
        goal = (goal or "").strip()
        if not goal:
            raise ValueError("goal is empty")
        now = time.time()
        pid = uuid.uuid4().hex[:10]
        name = (name or goal.splitlines()[0])[:60].strip() or "project"
        folder = self.app.workspace / _slug(name)
        if folder.exists() and self.db.one("SELECT id FROM pm_projects WHERE workspace=?", (str(folder),)):
            folder = self.app.workspace / f"{_slug(name)}-{pid[:4]}"
        folder.mkdir(parents=True, exist_ok=True)
        self.db.execute("INSERT INTO pm_projects(id,name,goal,status,priority,created,updated,workspace) VALUES(?,?,?,?,?,?,?,?)",
                        (pid, name, goal, "active", int(priority), now, now, str(folder)))
        if plan:                                   # a plan the user already saw and approved (Genesis)
            src = "approved plan"
            plan = [{"title": str(p.get("title", ""))[:200], "detail": str(p.get("detail") or p.get("title", "")),
                     "deps": [int(d) for d in (p.get("deps") or []) if str(d).isdigit()]} for p in plan if p.get("title")]
        else:
            plan, src = self.plan(goal)
        ids = []
        n = len(plan)
        for i, p in enumerate(plan):
            tid = uuid.uuid4().hex[:10]
            deps = [ids[d - 1] for d in p["deps"] if 1 <= d <= len(ids)]
            self.db.execute("INSERT INTO pm_tasks(id,project_id,seq,title,detail,priority,depends_on,heartbeat_at) "
                            "VALUES(?,?,?,?,?,?,?,?)",
                            (tid, pid, i + 1, p["title"], p["detail"], 10 * (n - i), json.dumps(deps), now))
            ids.append(tid)
            self._event(pid, tid, "PLAN", "", "PENDING", "created", f"task {i + 1}/{n}: {p['title']}",
                        {"depends_on": deps, "source": src})
        self._event(pid, "", "PLAN", "", "active", "created", f"project created with {n} task(s) via {src}",
                    {"goal": goal, "workspace": str(folder)})
        return {"project_id": pid, "name": name, "workspace": str(folder), "plan_source": src, "tasks": self.tasks(pid)}

    def add_task(self, project_id: str, title: str, detail: str = "", priority: int | None = None,
                 depends_on: list | None = None) -> dict:
        self._project(project_id)
        deps = [d for d in (depends_on or []) if self._task(d) and self._task(d)["project_id"] == project_id]
        seq = (self.db.one("SELECT COALESCE(MAX(seq),0) AS m FROM pm_tasks WHERE project_id=?", (project_id,)) or {"m": 0})["m"] + 1
        tid = uuid.uuid4().hex[:10]
        self.db.execute("INSERT INTO pm_tasks(id,project_id,seq,title,detail,priority,depends_on,heartbeat_at) VALUES(?,?,?,?,?,?,?,?)",
                        (tid, project_id, seq, title[:200], detail or title, 50 if priority is None else int(priority),
                         json.dumps(deps), time.time()))
        self._set_project_status(project_id, "active")
        self._event(project_id, tid, "PLAN", "", "PENDING", "created", f"task added: {title}", {"depends_on": deps})
        return self._task(tid)

    def update_task(self, task_id: str, **f) -> dict:
        t = self._task(task_id)
        if not t:
            raise KeyError(task_id)
        if t["status"] == "RUNNING":
            raise ValueError("task is RUNNING; wait for it to finish or check_stuck")
        old = t["status"]
        for k in ("title", "detail"):
            if f.get(k) is not None:
                t[k] = str(f[k])
        if f.get("priority") is not None:
            t["priority"] = int(f["priority"])
        if f.get("depends_on") is not None:
            t["depends_on"] = [d for d in f["depends_on"] if d != task_id and self._task(d)]
        st = f.get("status")
        if st:
            st = st.upper()
            if st not in ("PENDING", "SKIPPED", "BLOCKED"):
                raise ValueError("status can only be set to PENDING (retry), SKIPPED or BLOCKED")
            t["status"] = st
            if st == "PENDING":                     # explicit retry: fresh attempts, keep nothing stale
                t.update(attempts=0, stage="", last_error="", finished=None)
                t["result"] = {"done_stages": [], "stages": {}, "history": t["result"].get("history", [])}
        self._save_task(t)
        self._event(t["project_id"], task_id, t["stage"], old, t["status"], "updated", "task updated by request",
                    {k: v for k, v in f.items() if v is not None})
        self._set_project_status(t["project_id"], self._derive_status(t["project_id"]))
        return self._task(task_id)

    def _set_project_status(self, pid, status):
        self.db.execute("UPDATE pm_projects SET status=?, updated=? WHERE id=?", (status, time.time(), pid))

    def _derive_status(self, pid) -> str:
        ts = self.tasks(pid)
        sts = {t["status"] for t in ts}
        if not ts:
            return "active"
        if sts <= {"DONE", "SKIPPED"}:
            return "done"
        finished = {t["id"] for t in ts if t["status"] in ("DONE", "SKIPPED")}
        ready = any(t["status"] == "PENDING" and all(d in finished for d in t["depends_on"]) for t in ts)
        if ready or sts & {"RUNNING", "INTERRUPTED", "STUCK"}:
            return "active"
        return "failed" if "FAILED" in sts else "blocked"

    # ------------------------------------------------------------------ queries
    def tasks(self, project_id: str) -> list[dict]:
        return [self._decode(r) for r in self.db.query("SELECT * FROM pm_tasks WHERE project_id=? ORDER BY seq", (project_id,))]

    def projects(self) -> list[dict]:
        return self.db.query("SELECT * FROM pm_projects ORDER BY updated DESC")

    def events(self, project_id: str, task_id: str | None = None) -> list[dict]:
        sql, p = "SELECT * FROM pm_events WHERE project_id=?", [project_id]
        if task_id:
            sql, p = sql + " AND task_id=?", p + [task_id]
        rows = self.db.query(sql + " ORDER BY id", p)
        for r in rows:
            r["evidence"] = json.loads(r["evidence"] or "{}")
        return rows

    def summary(self, project_id: str) -> dict:
        p = self._project(project_id)
        ts = self.tasks(project_id)
        counts: dict = {}
        for t in ts:
            counts[t["status"]] = counts.get(t["status"], 0) + 1
        done = counts.get("DONE", 0) + counts.get("SKIPPED", 0)
        return {"project_id": p["id"], "name": p["name"], "goal": p["goal"], "status": p["status"],
                "workspace": p["workspace"], "counts": counts, "total": len(ts),
                "progress": round(done / len(ts), 3) if ts else 0.0,
                "tasks": [{"id": t["id"], "seq": t["seq"], "title": t["title"], "status": t["status"], "stage": t["stage"],
                           "priority": t["priority"], "attempts": t["attempts"], "depends_on": t["depends_on"],
                           "last_error": t["last_error"]} for t in ts]}

    def inventory(self, limit: int = 20) -> dict:
        """Compact snapshot for the device inventory sync (latest projects and their tasks)."""
        projects, tasks = [], []
        for pr in self.projects()[:limit]:
            sm = self.summary(pr["id"])
            projects.append({k: sm[k] for k in ("project_id", "name", "goal", "status", "counts", "total", "progress")})
            tasks += [{**t, "project_id": sm["project_id"]} for t in sm["tasks"][:50]]
        return {"projects": projects, "tasks": tasks}

    # ------------------------------------------------------------------ scheduling
    def next_task(self, project_id: str) -> dict | None:
        ts = self.tasks(project_id)
        done = {t["id"] for t in ts if t["status"] in ("DONE", "SKIPPED")}
        ready = [t for t in ts if t["status"] == "PENDING" and all(d in done for d in t["depends_on"])]
        return sorted(ready, key=lambda t: (-t["priority"], t["seq"]))[0] if ready else None

    def run_next(self, project_id: str) -> dict:
        self._project(project_id)
        if self.app.stop.stopped:
            return {"ran": False, "reason": "emergency stop is active"}
        t = self.next_task(project_id)
        if not t:
            return {"ran": False, "reason": self._idle_reason(project_id)}
        res = self._run_task(t)
        self._set_project_status(project_id, self._derive_status(project_id))
        return {"ran": True, "task_id": t["id"], "title": t["title"], "status": res["status"],
                "last_error": res["last_error"]}

    def _idle_reason(self, pid) -> str:
        st = self._derive_status(pid)
        if st == "done":
            return "all tasks are done"
        ts = self.tasks(pid)
        bad = [t for t in ts if t["status"] in ("FAILED", "BLOCKED")]
        if bad:
            return "no runnable task; %s: %s" % (st, "; ".join(f"{t['title'][:40]} [{t['status']}]" for t in bad))
        stale = [t for t in ts if t["status"] in ("INTERRUPTED", "STUCK")]
        if stale:
            return "tasks need resume: " + ", ".join(t["id"] for t in stale)
        return "no runnable task (waiting on dependencies)"

    def run_project(self, project_id: str) -> dict:
        self._project(project_id)
        ran = []
        for _ in range(1000):
            r = self.run_next(project_id)
            if not r["ran"]:
                break
            ran.append(r)
            if self.app.stop.stopped:
                break
        status = self._derive_status(project_id)
        self._set_project_status(project_id, status)
        rep = self.report(project_id)
        return {"project_id": project_id, "status": status, "ran": ran, "reason": self._idle_reason(project_id),
                "report_path": rep["path"], "summary": self.summary(project_id)}

    def resume(self, project_id: str, run: bool = True) -> dict:
        """INTERRUPTED/STUCK tasks go back to PENDING and continue from their last completed stage."""
        self._project(project_id)
        resumed = []
        for t in self.tasks(project_id):
            if t["status"] in ("INTERRUPTED", "STUCK"):
                self.db.execute("UPDATE pm_tasks SET status='PENDING' WHERE id=?", (t["id"],))
                self._event(project_id, t["id"], t["stage"], t["status"], "PENDING", "resumed",
                            "resuming after the last completed stage",
                            {"done_stages": t["result"].get("done_stages", [])})
                resumed.append(t["id"])
        self._set_project_status(project_id, self._derive_status(project_id))
        out = {"project_id": project_id, "resumed": resumed}
        if run:
            out.update(self.run_project(project_id))
        return out

    def check_stuck(self, project_id: str | None = None) -> list[dict]:
        cutoff = time.time() - self.stuck_minutes * 60
        sql = "SELECT * FROM pm_tasks WHERE status='RUNNING' AND COALESCE(heartbeat_at,0) < ?"
        p = [cutoff]
        if project_id:
            sql, p = sql + " AND project_id=?", p + [project_id]
        out = []
        for r in self.db.query(sql, p):
            age = round((time.time() - (r["heartbeat_at"] or 0)) / 60, 1)
            msg = f"no heartbeat for {age} min (limit {self.stuck_minutes:g}) at stage {r['stage'] or '-'}"
            self.db.execute("UPDATE pm_tasks SET status='STUCK', last_error=? WHERE id=?", (msg, r["id"]))
            self._event(r["project_id"], r["id"], r["stage"], "RUNNING", "STUCK", "stuck", msg, {"minutes": age})
            out.append({"task_id": r["id"], "project_id": r["project_id"], "title": r["title"], "stage": r["stage"],
                        "minutes_silent": age})
        return out

    # ------------------------------------------------------------------ pipeline
    def _run_task(self, t: dict) -> dict:
        pid, res = t["project_id"], t["result"]
        res.setdefault("done_stages", [])
        res.setdefault("stages", {})
        res.setdefault("history", [])
        old = t["status"]
        self._save_task(t, status="RUNNING", started=t["started"] or time.time(), finished=None)
        self._event(pid, t["id"], t["stage"], old, "RUNNING", "started", f"task started: {t['title']}",
                    {"resume_from": next((s for s in STAGES if s not in res["done_stages"]), "")})
        try:
            while True:
                stage = next((s for s in STAGES if s not in res["done_stages"]), None)
                if stage is None:
                    break
                if self.app.stop.stopped:
                    self._save_task(t, status="BLOCKED", last_error="emergency stop is active")
                    self._event(pid, t["id"], stage, "RUNNING", "BLOCKED", "stopped", "emergency stop is active")
                    return t
                outcome, message, evidence = self._stage(stage, t)
                res["done_stages"].append(stage)
                if res.pop("_retry", False):          # FIX decided to loop back: FIX must run again next time
                    res["done_stages"].remove("FIX")
                res["stages"][stage] = {"outcome": outcome, "message": message, "ts": time.time()}
                self._save_task(t, stage=stage)
                self._event(pid, t["id"], stage, "RUNNING", "RUNNING", outcome, message, evidence)
                if t["status"] in ("FAILED", "BLOCKED"):
                    return t
            self._save_task(t, status="DONE", finished=time.time(), last_error="")
            self._event(pid, t["id"], "", "RUNNING", "DONE", "done", "task completed",
                        {"attempts": t["attempts"]})
        except Exception as e:  # noqa: BLE001 - never lose the task: record and fail it
            self._fail(t, f"{type(e).__name__}: {e}", t["stage"])
        return t

    def _fail(self, t, err, stage, status="FAILED"):
        self._save_task(t, status=status, last_error=err[:1500], finished=time.time())
        self._event(t["project_id"], t["id"], stage, "RUNNING", status, status.lower(), err[:1500],
                    {"attempts": t["attempts"]})

    def _stage(self, stage: str, t: dict):
        """Run one stage. Returns (outcome 'done'|'skipped'|'failed', message, evidence). May set t status."""
        fn = getattr(self, "_s_" + stage.lower())
        return fn(t)

    # --- stage implementations
    def _s_understand(self, t):
        from .prompts import is_arabic
        ar = is_arabic(t["detail"])
        words = len(t["detail"].split())
        t["result"]["understanding"] = {"language": "ar" if ar else "en", "words": words, "goal": t["detail"]}
        return "done", f"request read ({'Arabic' if ar else 'English'}, {words} words)", t["result"]["understanding"]

    def _s_analyze(self, t):
        info = {"model_available": False, "route": "orchestrator"}
        detail = t["detail"].strip()
        try:
            info["model_available"] = bool(self.app.agent and self.app.agent._llm_ready())
        except Exception:
            pass
        if detail.startswith("/"):
            info["route"] = "direct_command"
        else:
            try:
                from . import intents
                it = intents.parse(detail, self.app)
                if it is not None:
                    info.update(route="offline_intent", intent_tool=it.tool)
            except Exception as e:  # noqa: BLE001
                info["intent_error"] = str(e)[:200]
        if info["route"] == "orchestrator" and not info["model_available"]:
            info["route"] = "needs_model"
        t["result"]["analysis"] = info
        return "done", f"execution route: {info['route']}", info

    def _s_plan(self, t):
        return "skipped", "task is already atomic; the project plan was fixed when the project was created", {}

    def _s_search_tools(self, t):
        from . import intents
        g = intents.fold(t["detail"])
        words = {w for w in re.findall(r"\w{3,}", g)}
        scored = []
        for tool in self.app.tools.list(platform=self.app.platform, offline=self.app.offline):
            hay = intents.fold(tool.name.replace("_", " ") + " " + tool.description)
            sc = sum(1 for w in words if w in hay)
            if sc and not tool.name.startswith("pm_"):
                scored.append((sc, tool.name))
        scored.sort(key=lambda x: (-x[0], x[1]))
        names = [n for _, n in scored[:8]]
        t["result"]["tools"] = names
        if not names:
            return "skipped", "no registered tool matches the task wording", {}
        return "done", "relevant tools: " + ", ".join(names), {"tools": names}

    def _s_search_skills(self, t):
        sk = getattr(self.app, "skills", None)
        if sk is None:
            return "skipped", "skills module is not available", {}
        found, created = [], []
        try:
            if getattr(sk, "triggered", None):
                found = list(sk.triggered(t["detail"]))
            if getattr(sk, "ensure_for", None):
                created = list(sk.ensure_for(t["detail"], t["id"]) or [])
        except Exception as e:  # noqa: BLE001
            return "skipped", f"skill discovery failed: {type(e).__name__}: {e}", {}
        t["result"]["skills"] = {"matched": found, "created": created}
        if not found and not created:
            return "skipped", "no skill matches this task", {}
        return "done", f"skills matched={found} created={created}", t["result"]["skills"]

    def _s_prepare_environment(self, t):
        p = self._project(t["project_id"])
        folder = Path(p["workspace"])
        folder.mkdir(parents=True, exist_ok=True)
        ev = {"workspace": str(folder), "exists": folder.is_dir(), "offline": bool(self.app.offline)}
        return "done", f"workspace ready: {folder}", ev

    def _s_execute(self, t):
        agent = getattr(self.app, "agent", None)
        t["attempts"] += 1
        if agent is None:
            self._fail(t, "orchestrator (app.agent) is not available", "EXECUTE")
            return "failed", "orchestrator not available", {}
        goal = t["detail"]
        prev = t["result"].get("history") or []
        if prev and prev[-1].get("error") and agent._llm_ready() and not goal.startswith("/"):
            goal += "\n\n(Previous attempt failed: %s. Fix the cause and complete the task.)" % prev[-1]["error"][:500]
        self._save_task(t)           # attempts counter is durable before the long call
        r = agent.run(goal)
        rep = r.get("report") or {}
        ex = {"orchestrator_task_id": r.get("task_id"), "status": r.get("status"), "verified": bool(r.get("verified")),
              "message": (r.get("message") or "")[:2000], "counts": rep.get("counts", {}),
              "evidence": rep.get("evidence", []), "modifications": rep.get("modifications", []),
              "steps": rep.get("steps", [])}
        t["result"]["exec"] = ex
        return "done" if ex["status"] in ("completed", "unverified") else "failed", \
            f"orchestrator status={ex['status']} verified={ex['verified']}", \
            {k: ex[k] for k in ("orchestrator_task_id", "status", "verified", "counts")}

    def _s_observe(self, t):
        ex = t["result"].get("exec", {})
        obs = {"status": ex.get("status"), "steps": len(ex.get("steps", [])), "evidence": ex.get("evidence", []),
               "modifications": ex.get("modifications", []), "message": (ex.get("message") or "")[:400]}
        t["result"]["observation"] = obs
        return "done", f"observed {obs['steps']} step(s), {len(obs['evidence'])} evidence item(s)", obs

    def _s_test(self, t):
        ex = t["result"].get("exec", {})
        passed = ex.get("status") == "completed" and bool(ex.get("verified"))
        reason = "" if passed else self._why_failed(ex)
        t["result"]["test"] = {"passed": passed, "reason": reason}
        return ("done" if passed else "failed"), ("verification gate passed" if passed else reason), \
            {"passed": passed, "evidence": ex.get("evidence", []), "reason": reason}

    @staticmethod
    def _why_failed(ex) -> str:
        st = ex.get("status") or "no result"
        msg = (ex.get("message") or "").strip().splitlines()
        return f"orchestrator status '{st}'" + (f": {msg[0][:300]}" if msg else "")

    def _s_fix(self, t):
        res = t["result"]
        test = res.get("test", {})
        if test.get("passed"):
            return "skipped", "tests passed; nothing to fix", {}
        ex = res.get("exec", {})
        st = ex.get("status")
        res.setdefault("history", []).append({"attempt": t["attempts"], "status": st, "error": test.get("reason", "")})
        if st in NO_RETRY:
            self._fail(t, f"{test.get('reason')} ({NO_RETRY[st]}); retry will not help",
                       "FIX", status="BLOCKED" if st != "failed" else "FAILED")
            return "failed", f"not retryable: {NO_RETRY[st]}", {"status": st}
        if t["attempts"] >= self.max_attempts:
            self._fail(t, f"{test.get('reason')} (gave up after {t['attempts']} attempt(s))", "FIX")
            return "failed", f"attempts exhausted ({t['attempts']}/{self.max_attempts})", {"attempts": t["attempts"]}
        for s in RETRY_STAGES:                         # loop back: EXECUTE..VERIFY run again
            if s != "FIX" and s in res["done_stages"]:
                res["done_stages"].remove(s)
        res["stages"].pop("EXECUTE", None)
        res["_retry"] = True
        self._save_task(t, last_error=test.get("reason", ""))
        return "done", f"retrying (attempt {t['attempts'] + 1}/{self.max_attempts}): {test.get('reason')}", \
            {"attempt": t["attempts"], "reason": test.get("reason")}

    def _s_verify(self, t):
        res = t["result"]
        ok = bool(res.get("test", {}).get("passed")) and res.get("exec", {}).get("status") == "completed"
        if not ok:
            self._fail(t, res.get("test", {}).get("reason") or "verification failed", "VERIFY")
            return "failed", "verification failed", {}
        res["verified"] = True
        return "done", "verified by the orchestrator's gate (status completed, evidence after last change)", \
            {"evidence": res.get("exec", {}).get("evidence", [])}

    def _s_save(self, t):
        p = self._project(t["project_id"])
        out = Path(p["workspace"]) / "results"
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{t['seq']:02d}-{t['id']}.json"
        data = {"task": {k: t[k] for k in ("id", "title", "detail", "attempts")}, "result": t["result"]}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        t["result"]["saved_to"] = str(path)
        ev = {"path": str(path), "exists": path.is_file()}
        mem = getattr(self.app, "memory", None)
        if mem is not None:
            try:
                ev["memory_id"] = mem.remember(f"[{p['name']}] {t['title']}: done", "project", "pm", p["name"])
            except Exception as e:  # noqa: BLE001
                ev["memory_error"] = str(e)[:200]
        return "done", f"result saved to {path}", ev

    def _s_report(self, t):
        # the task is not DONE yet; the project report is regenerated from events right after
        return "done", "task recorded for the project report", {"task": t["id"]}

    # ------------------------------------------------------------------ report
    def report(self, project_id: str) -> dict:
        p = self._project(project_id)
        ts = self.tasks(project_id)
        evs = self.events(project_id)
        by_task: dict = {}
        for e in evs:
            by_task.setdefault(e["task_id"], []).append(e)
        rows = []
        for t in ts:
            te = by_task.get(t["id"], [])
            stages = [{"stage": e["stage"], "outcome": e["outcome"], "message": e["message"]}
                      for e in te if e["stage"] in STAGES and e["outcome"] in ("done", "skipped", "failed")]
            ex = t["result"].get("exec", {})
            rows.append({"id": t["id"], "seq": t["seq"], "title": t["title"], "status": t["status"],
                         "attempts": t["attempts"], "last_error": t["last_error"], "stages": stages,
                         "evidence": ex.get("evidence", []), "files": ex.get("modifications", []),
                         "saved_to": t["result"].get("saved_to", ""), "orchestrator_status": ex.get("status", ""),
                         "errors": [e["message"] for e in te if e["outcome"] in ("failed", "stuck", "interrupted")]})
        status = self._derive_status(project_id)
        counts: dict = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        data = {"project_id": p["id"], "name": p["name"], "goal": p["goal"], "status": status, "counts": counts,
                "workspace": p["workspace"], "events": len(evs), "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
                "tasks": rows}
        folder = Path(p["workspace"])
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "REPORT.md"
        path.write_text(self._markdown(data), encoding="utf-8")
        data["path"] = str(path)
        return data

    @staticmethod
    def _markdown(d: dict) -> str:
        L = [f"# تقرير المشروع / Project report: {d['name']}", "",
             f"- الهدف / Goal: {d['goal']}", f"- الحالة / Status: **{d['status']}**",
             f"- المهام / Tasks: " + (", ".join(f"{k}={v}" for k, v in sorted(d["counts"].items())) or "none"),
             f"- الأحداث المسجلة / Recorded events: {d['events']}", f"- Generated: {d['generated']}", ""]
        done = [t for t in d["tasks"] if t["status"] in ("DONE", "SKIPPED")]
        bad = [t for t in d["tasks"] if t["status"] not in ("DONE", "SKIPPED")]
        L.append("## المهام المكتملة / Completed tasks")
        L += [""] + ([f"- [{t['status']}] {t['seq']}. {t['title']} (attempts: {t['attempts']})" for t in done] or ["None."])
        L += ["", "## المهام غير المكتملة أو الفاشلة / Failed or open tasks", ""]
        L += [f"- [{t['status']}] {t['seq']}. {t['title']}" + (f" - error: {t['last_error']}" if t["last_error"] else "")
              for t in bad] or ["None."]
        L += ["", "## الأدلة / Evidence", ""]
        ev = [f"- {t['title']}: {x}" for t in d["tasks"] for x in t["evidence"]]
        L += ev or ["No verified evidence recorded."]
        L += ["", "## الملفات / Files", ""]
        fl = [f"- {t['title']}: {x}" for t in d["tasks"] for x in t["files"]] + \
             [f"- {t['title']}: result saved at {t['saved_to']}" for t in d["tasks"] if t["saved_to"]]
        L += fl or ["No files recorded."]
        L += ["", "## الأخطاء / Errors", ""]
        er = [f"- {t['title']}: {x}" for t in d["tasks"] for x in t["errors"]]
        L += er or ["No errors recorded."]
        L += ["", "## المراحل / Stages per task", ""]
        for t in d["tasks"]:
            L.append(f"### {t['seq']}. {t['title']} [{t['status']}]")
            L += [f"- {s['stage']}: {s['outcome']} - {s['message']}" for s in t["stages"]] or ["- no stage recorded"]
            L.append("")
        return "\n".join(L) + "\n"

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S = {"type": "string"}
        pid = {"type": "object", "properties": {"project_id": S}, "required": ["project_id"]}

        def guarded(fn):
            def h(a, ctx):
                try:
                    return fn(a, ctx)
                except (KeyError, ValueError) as e:
                    return {"ok": False, "error": str(e)}
            return h

        def _run(a, c):
            if a.get("all", True):
                return {"ok": True, **self.run_project(a["project_id"])}
            return {"ok": True, **self.run_next(a["project_id"])}

        reg.register(Tool("pm_new_project", "Create a persistent project from a goal: plans it into ordered tasks "
                          "(model if available, otherwise deterministic heuristics) and creates its workspace folder.",
                          {"type": "object", "properties": {"goal": S, "name": S, "priority": {"type": "integer"}},
                           "required": ["goal"]},
                          guarded(lambda a, c: {"ok": True, **self.new_project(a["goal"], a.get("name", ""),
                                                                              int(a.get("priority", 50)))}),
                          categories=("write",), group="project",
                          summary=lambda a: "new project: " + a.get("goal", "")[:80]))
        reg.register(Tool("pm_status", "Show a project's tasks, stages and progress (or list all projects).",
                          {"type": "object", "properties": {"project_id": S}},
                          guarded(lambda a, c: {"ok": True, **self.summary(a["project_id"])} if a.get("project_id")
                                  else {"ok": True, "projects": [{k: p[k] for k in ("id", "name", "status", "updated")}
                                                                 for p in self.projects()]}),
                          categories=("read",), group="project"))
        reg.register(Tool("pm_run", "Run the next ready task of a project, or all tasks until done/blocked/failed.",
                          {"type": "object", "properties": {"project_id": S, "all": {"type": "boolean"}},
                           "required": ["project_id"]},
                          guarded(_run), categories=("write",), group="project",
                          summary=lambda a: ("run project " if a.get("all", True) else "run next task of ") + a.get("project_id", "")))
        reg.register(Tool("pm_resume", "Resume interrupted/stuck tasks of a project from their last completed stage.",
                          pid, guarded(lambda a, c: {"ok": True, **self.resume(a["project_id"])}),
                          categories=("write",), group="project", summary=lambda a: "resume project " + a.get("project_id", "")))
        reg.register(Tool("pm_add_task", "Add a task to an existing project.",
                          {"type": "object", "properties": {"project_id": S, "title": S, "detail": S,
                                                            "priority": {"type": "integer"},
                                                            "depends_on": {"type": "array", "items": S}},
                           "required": ["project_id", "title"]},
                          guarded(lambda a, c: {"ok": True, "task": self.add_task(
                              a["project_id"], a["title"], a.get("detail", ""), a.get("priority"), a.get("depends_on"))}),
                          categories=("write",), group="project", summary=lambda a: "add task: " + a.get("title", "")[:80]))
        reg.register(Tool("pm_update_task", "Update a task (title, detail, priority, depends_on) or set its status to "
                          "PENDING (retry), SKIPPED or BLOCKED.",
                          {"type": "object", "properties": {"task_id": S, "title": S, "detail": S, "priority": {"type": "integer"},
                                                            "depends_on": {"type": "array", "items": S}, "status": S},
                           "required": ["task_id"]},
                          guarded(lambda a, c: {"ok": True, "task": self.update_task(
                              a["task_id"], **{k: v for k, v in a.items() if k != "task_id"})}),
                          categories=("write",), group="project", summary=lambda a: "update task " + a.get("task_id", "")))
        reg.register(Tool("pm_check_stuck", "Flag RUNNING tasks without a heartbeat for pm.stuck_minutes as STUCK.",
                          {"type": "object", "properties": {"project_id": S}},
                          lambda a, c: {"ok": True, "stuck": self.check_stuck(a.get("project_id"))},
                          categories=("write",), group="project"))
        reg.register(Tool("pm_report", "Write <workspace>/<project>/REPORT.md from recorded events and return the data.",
                          pid, guarded(lambda a, c: {"ok": True, **self.report(a["project_id"])}),
                          categories=("write",), group="project", summary=lambda a: "report " + a.get("project_id", "")))
