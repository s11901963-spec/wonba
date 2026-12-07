"""WONBA Genesis: describe a goal -> a plan with a proof for every task -> the user approves it -> WONBA works
through it on its own within a time budget (pausable, resumable after a restart) -> a report built only from what
really happened -> improvements proposed, run when the user picks them.

It drives the persistent Project Engine (pm): every task goes through UNDERSTAND ... EXECUTE ... TEST ... VERIFY
there, and the orchestrator does the real work (files, code, screen, office, design, web). Approvals for sensitive
steps are asked one by one in every mode; nothing here turns them off.

Autonomy:
  assisted    plan only; the user runs tasks one at a time
  supervised  runs task after task, stops at the first task that fails, so the user can look
  autonomous  runs all it can within the budget; a failed task does not stop the others that do not depend on it
"""
from __future__ import annotations

import json
import re
import threading
import time

from .tools import Tool

AUTONOMY = ("assisted", "supervised", "autonomous")
PLAN_PROMPT = """You plan real work for WONBA, an agent that acts on the user's computer (files, code projects, terminal,
browser, the screen, Word/Excel/PowerPoint, designs, publishing pages). Turn the goal into 3-10 ordered tasks that
together achieve it. Each task must be something WONBA can do with its tools and must say how to PROVE it is done.
Reply with ONLY a JSON object:
{"outcome": "<the measurable end result>", "assumptions": ["<anything you assumed>"],
 "tasks": [{"title": "<short>", "detail": "<what exactly to do>", "done_when": "<the check that proves it>",
            "minutes": <estimate>, "depends_on": [<1-based task numbers>]}],
 "risks": ["<what could block it>"]}
Write in the same language as the goal.

Goal:
"""
IMPROVE_PROMPT = """Here is what WONBA did for a goal (real results). Propose up to 5 concrete improvements that would
make the result clearly better (missing features, quality, design, performance, security, tests). Reply with ONLY a
JSON array: [{"title": "...", "detail": "...", "done_when": "...", "why": "..."}]. Same language as the goal.

Goal: {goal}
Results:
{results}
"""


def _json(text: str):
    m = re.search(r"(\{.*\}|\[.*\])", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


class Genesis:
    def __init__(self, app):
        self.app = app
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()
        for g in self.list():                       # a run that was cut by a restart is resumable, not lost
            if g.get("state") in ("running", "pausing"):
                self._meta(g["id"], state="interrupted")

    # ------------------------------------------------------------------ storage (alongside the pm project)
    def _key(self, pid):
        return f"genesis:{pid}"

    def _meta(self, pid: str, **upd) -> dict:
        m = self.app.db.kv_get(self._key(pid), {}) or {}
        if upd:
            m.update(upd)
            m["updated"] = time.time()
            self.app.db.kv_set(self._key(pid), m)
            idx = self.app.db.kv_get("genesis:index", []) or []
            if pid not in idx:
                self.app.db.kv_set("genesis:index", [pid] + idx[:199])
            self.app.events.emit("genesis", id=pid, state=m.get("state"))
        return m

    def list(self) -> list:
        out = []
        for pid in self.app.db.kv_get("genesis:index", []) or []:
            m = self.app.db.kv_get(self._key(pid), {}) or {}
            if m:
                out.append({"id": pid, **{k: m.get(k) for k in ("goal", "state", "autonomy", "budget_min", "created", "updated")}})
        return out

    def _llm(self, level: str = ""):
        models = getattr(self.app, "models", None)
        if level and models is not None and models.level_map():   # only when real providers serve the levels
            try:
                cl = models.client("chat", level=level)
                if cl is not None:
                    return cl
            except Exception:  # noqa: BLE001
                pass
        return getattr(self.app, "llm", None)

    # ------------------------------------------------------------------ 1. understand and plan
    def preview(self, goal: str, level: str = "") -> dict:
        goal = (goal or "").strip()
        if not goal:
            return {"ok": False, "error": "write the goal"}
        llm = self._llm(level or "strong")
        plan = None
        if llm is not None and not self.app.offline:
            try:
                res = llm.chat([{"role": "user", "content": PLAN_PROMPT + goal}], temperature=0.2, max_tokens=2500)
                plan = _json(res.content)
            except Exception as e:  # noqa: BLE001
                plan = {"error": str(e)[:200]}
        if not isinstance(plan, dict) or not plan.get("tasks"):
            tasks, src = self.app.pm.plan(goal)
            return {"ok": True, "source": src, "outcome": goal, "assumptions": [], "risks": [],
                    "tasks": [{"title": t["title"], "detail": t["detail"], "done_when": "", "minutes": 0, "depends_on": t["deps"]}
                              for t in tasks], "note": "no model plan: split by the words of the request"}
        tasks = []
        for t in plan["tasks"][:12]:
            if isinstance(t, dict) and str(t.get("title", "")).strip():
                tasks.append({"title": str(t["title"])[:200], "detail": str(t.get("detail") or t["title"])[:2000],
                              "done_when": str(t.get("done_when") or "")[:400], "minutes": int(t.get("minutes") or 0),
                              "depends_on": [int(d) for d in (t.get("depends_on") or []) if str(d).isdigit()]})
        return {"ok": True, "source": "model plan", "outcome": str(plan.get("outcome") or goal)[:500],
                "assumptions": [str(x)[:300] for x in (plan.get("assumptions") or [])][:8],
                "risks": [str(x)[:300] for x in (plan.get("risks") or [])][:8], "tasks": tasks,
                "estimate_min": sum(t["minutes"] for t in tasks)}

    # ------------------------------------------------------------------ 2. approve and run
    def start(self, goal: str, tasks: list, budget_min: float = 60, autonomy: str = "supervised", outcome: str = "",
              run: bool = True) -> dict:
        if autonomy not in AUTONOMY:
            return {"ok": False, "error": f"autonomy must be one of {', '.join(AUTONOMY)}"}
        if not tasks:
            return {"ok": False, "error": "the plan has no tasks"}
        plan = [{"title": t["title"], "detail": (t.get("detail") or t["title"]) +
                 (f"\n\nDONE WHEN (prove it with a real check before finishing): {t['done_when']}" if t.get("done_when") else ""),
                 "deps": t.get("depends_on") or []} for t in tasks if str(t.get("title", "")).strip()]
        p = self.app.pm.new_project(goal, plan=plan)
        pid = p["project_id"]
        for t in self.app.pm.tasks(pid):            # every task works in the goal's own folder
            self.app.pm.update_task(t["id"], detail=f"[Work folder: {p['workspace']} — put this goal's files there]\n"
                                                   f"Goal: {goal}\nTask: {t['detail']}")
        self._meta(pid, goal=goal, outcome=outcome or goal, autonomy=autonomy, budget_min=float(budget_min),
                   used_s=0.0, state="ready", created=time.time(), workspace=p["workspace"], log=[])
        self.app.audit.record("genesis_start", id=pid, autonomy=autonomy, budget_min=budget_min, tasks=len(plan))
        if run and autonomy != "assisted":
            self.run(pid)
        return {"ok": True, "id": pid, "workspace": p["workspace"], "tasks": len(plan)}

    def run(self, pid: str, one: bool = False) -> dict:
        with self._lock:
            th = self._threads.get(pid)
            if th is not None and th.is_alive():
                return {"ok": False, "error": "already running"}
            m = self._meta(pid)
            if not m:
                return {"ok": False, "error": "unknown goal"}
            if self.app.stop.stopped:
                return {"ok": False, "error": "emergency stop is active: resume first"}
            self.app.pm.resume(pid, run=False)          # interrupted tasks continue from their last stage
            self._meta(pid, state="running")
            th = threading.Thread(target=self._loop, args=(pid, one), daemon=True, name=f"genesis-{pid}")
            self._threads[pid] = th
            th.start()
        return {"ok": True, "id": pid, "state": "running"}

    def pause(self, pid: str) -> dict:
        m = self._meta(pid)
        if m.get("state") != "running":
            return {"ok": False, "error": "not running"}
        self._meta(pid, state="pausing")                # stops after the current task (never in the middle of one)
        return {"ok": True, "state": "pausing"}

    def stop(self, pid: str) -> dict:
        self._meta(pid, state="stopping")
        return {"ok": True, "state": "stopping", "note": "stops after the current task; the emergency stop ends it now"}

    def _loop(self, pid: str, one: bool):
        pm = self.app.pm
        t0 = time.time()
        m = self._meta(pid)
        used0 = float(m.get("used_s") or 0)
        try:
            while True:
                m = self._meta(pid)
                if m.get("state") in ("pausing", "stopping"):
                    self._meta(pid, state="paused" if m["state"] == "pausing" else "stopped", used_s=used0 + time.time() - t0)
                    return
                used = used0 + time.time() - t0
                if used > float(m.get("budget_min") or 60) * 60:
                    self._log(pid, "⏱ انتهت الميزانية الزمنية: وقفت، والباقي محفوظ تقدر تكمله.")
                    self._meta(pid, state="budget_used", used_s=used)
                    return
                r = pm.run_next(pid)
                if not r.get("ran"):
                    st = pm._derive_status(pid)
                    self._meta(pid, state="done" if st == "done" else "blocked", used_s=used0 + time.time() - t0,
                               reason=r.get("reason", ""))
                    self._log(pid, ("✅ تحقق الهدف: كل المهام انتهت وتأكدت." if st == "done" else "⛔ توقفت: " + r.get("reason", "")))
                    pm.report(pid)
                    return
                self._log(pid, f"{'✓' if r['status'] == 'DONE' else '✗'} {r['title']} — {r['status']}" +
                          (f": {r['last_error'][:200]}" if r.get("last_error") else ""))
                if r["status"] != "DONE" and m.get("autonomy") == "supervised":
                    self._meta(pid, state="needs_you", used_s=used0 + time.time() - t0,
                               reason=f"task failed: {r['title']}: {r.get('last_error', '')[:300]}")
                    return
                if one:
                    self._meta(pid, state="paused", used_s=used0 + time.time() - t0)
                    return
        except Exception as e:  # noqa: BLE001
            self._meta(pid, state="blocked", reason=f"{type(e).__name__}: {e}", used_s=used0 + time.time() - t0)

    def _log(self, pid: str, line: str):
        m = self._meta(pid)
        log = (m.get("log") or []) + [{"t": time.time(), "text": line}]
        self._meta(pid, log=log[-200:])

    # ------------------------------------------------------------------ 3. watch, report, improve
    def get(self, pid: str) -> dict:
        m = self._meta(pid)
        if not m:
            return {"ok": False, "error": "unknown goal"}
        s = self.app.pm.summary(pid)
        running = m.get("state") == "running"
        used = float(m.get("used_s") or 0)
        if running and pid in self._threads:
            used = used + 0  # the loop updates used_s when it stops; the UI adds the live clock
        tasks = s["tasks"]
        for t in tasks:
            full = self.app.pm._task(t["id"]) or {}
            ex = (full.get("result") or {}).get("exec", {})
            t["detail"] = full.get("detail", "")
            t["evidence"] = ex.get("evidence", [])[-3:]
            t["files"] = ex.get("modifications", [])[-6:]
        return {"ok": True, "id": pid, **{k: m.get(k) for k in ("goal", "outcome", "autonomy", "budget_min", "state",
                                                                  "reason", "created", "updated", "workspace")},
                "used_min": round(used / 60, 1), "progress": s["progress"], "counts": s["counts"], "tasks": tasks,
                "log": (m.get("log") or [])[-40:], "approvals": len(self.app.approvals.pending())}

    def report(self, pid: str) -> dict:
        return self.app.pm.report(pid)

    def improve(self, pid: str, level: str = "") -> dict:
        rep = self.app.pm.report(pid)
        llm = self._llm(level or "strong")
        if llm is None:
            return {"ok": False, "error": "no model connected"}
        results = "\n".join(f"- {t['title']}: {t['status']}" + (f" (evidence: {'; '.join(map(str, t['evidence'][:2]))})" if t["evidence"] else "")
                            for t in rep["tasks"])
        res = llm.chat([{"role": "user", "content": IMPROVE_PROMPT.format(goal=rep["goal"], results=results)}],
                       temperature=0.3, max_tokens=1500)
        ideas = _json(res.content)
        if not isinstance(ideas, list):
            return {"ok": False, "error": "the model did not answer with a list"}
        return {"ok": True, "ideas": [{k: str(i.get(k, ""))[:600] for k in ("title", "detail", "done_when", "why")}
                                      for i in ideas if isinstance(i, dict) and i.get("title")][:5]}

    def add(self, pid: str, ideas: list, run: bool = True) -> dict:
        added = []
        for i in ideas:
            t = self.app.pm.add_task(pid, i["title"], (i.get("detail") or i["title"]) +
                                     (f"\n\nDONE WHEN: {i['done_when']}" if i.get("done_when") else ""))
            added.append(t.get("id") or t.get("task_id"))
        self._meta(pid, state="ready")
        if run and self._meta(pid).get("autonomy") != "assisted":
            self.run(pid)
        return {"ok": True, "added": len(added)}

    # ------------------------------------------------------------------ tools for the chat
    def register_tools(self, reg):
        S = {"type": "string"}
        reg.register(Tool(
            "genesis_plan", "For a big goal (a whole project, many steps): make a plan where every task has a proof of "
            "done, for the user to approve in the 🚀 Genesis tab. Returns the plan; does not run anything.",
            {"type": "object", "properties": {"goal": S}, "required": ["goal"]},
            lambda a, c: self.preview(a["goal"]), group="control", summary=lambda a: f"plan goal {a.get('goal', '')[:80]}"))
        reg.register(Tool(
            "genesis_status", "Progress of the user's Genesis goals (or one goal by id): state, tasks, evidence, time used.",
            {"type": "object", "properties": {"id": S}},
            lambda a, c: self.get(a["id"]) if a.get("id") else {"goals": self.list()}, group="control"))
