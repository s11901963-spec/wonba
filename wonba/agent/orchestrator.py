"""Task orchestrator: model-driven tool loop, offline intents, direct commands, verification gate, real reports."""
from __future__ import annotations

import json
import queue
import re
import threading
import time
import uuid

from . import intents
from .prompts import VERIFY_NUDGE, VERIFY_NUDGE_AR, is_arabic, report_text, system_prompt
from .tools import Tool, ToolContext
from .budget import over as budget_over, plan as task_budget

MODIFY_CATS = {"write", "write_outside", "delete", "install", "install_project", "system_change", "privileged",
               "persistence", "destructive", "service_control", "download"}
EVIDENCE_TOOLS = {"project_test", "http_check", "fs_read", "fs_info", "fs_list", "terminal_read", "health_check",
                  "screen_observe", "screen_find_text", "excel_read", "tool_check", "project_analyze", "system_info"}
ALWAYS_GROUPS = {"files", "exec", "control", "memory", "core", "media"}
GROUP_HINTS = {
    "dev": ["موقع", "مشروع", "تطبيق", "برمج", "كود", "github", "مستودع", "استنسخ", "ثبت", "تثبيت", "اختبر", "site", "web",
            "project", "app", "code", "repo", "clone", "install", "test", "build", "npm", "node", "python", "git", "vite", "react"],
    "system": ["عمليه", "عمليات", "خدمه", "خدمات", "افتح", "شغل", "برنامج", "اعدادات", "نظام", "جهاز", "معالج", "رام", "قرص",
               "اداء", "process", "service", "open", "launch", "setting", "system", "cpu", "ram", "disk", "performance", "kill"],
    "desktop": ["شاشه", "نافذه", "اضغط", "انقر", "ماوس", "كيبورد", "لوحه المفاتيح", "لقطه", "screen", "window", "click",
                "mouse", "keyboard", "type", "screenshot", "notepad", "ui"],
    "twin": ["صحه", "جرد", "تاثير", "مراقبه", "health", "inventory", "impact", "snapshot", "monitor", "diagnos"],
    "skills": ["excel", "اكسل", "xlsx", "blender", "بلندر", "3d"],
    # intents.fold() normalizes the text (no hamza/ta marbuta forms), so the Arabic words are written folded
    "browser": ["متصفح", "موقع", "صفحه", "رابط", "ابحث", "بحث", "نموذج", "عبي", "حمل", "تحميل", "انترنت", "قوقل",
                "http", "www", "browser", "website", "web", "page", "search", "google", "form", "download", "upload"],
}


class Orchestrator:
    def __init__(self, app):
        self.app = app
        self._q: queue.Queue = queue.Queue()
        self._worker = None
        self._wlock = threading.Lock()
        self.current = None
        if getattr(app, "llm", None) is not None and hasattr(app.llm, "attach"):
            app.llm.attach(app)

    # ------------------------------------------------------------------ tools owned here
    def register_tools(self, reg):
        reg.register(Tool(
            "task_done", "Finish the task: summary of what was REALLY done and how it was verified.",
            {"type": "object", "properties": {"summary": {"type": "string"},
                                              "evidence": {"type": "array", "items": {"type": "string"}}},
             "required": ["summary"]},
            lambda a, c: {"ok": True, "summary": a.get("summary", "")}, categories=("read",), group="control",
            summary=lambda a: "finish task"))
        reg.register(Tool(
            "undo_last", "Undo the last N reversible changes WONBA made (files, settings).",
            {"type": "object", "properties": {"n": {"type": "integer"}, "id": {"type": "string"}}},
            self._t_undo, categories=("write",), group="control",
            summary=lambda a: f"undo {a.get('id') or a.get('n', 1)}"))
        reg.register(Tool(
            "undo_list", "List reversible changes that can be undone.",
            {"type": "object", "properties": {"limit": {"type": "integer"}}},
            lambda a, c: {"items": [{k: r[k] for k in ("id", "kind", "description", "status")}
                                    for r in self.app.undo.list(int(a.get("limit", 20)))]},
            categories=("read",), group="control"))

    def _t_undo(self, a, ctx):
        if a.get("id"):
            return self.app.undo.undo(a["id"])
        res = self.app.undo.undo_last(int(a.get("n", 1)))
        return {"ok": bool(res) and all(r.get("ok") for r in res), "results": res}

    # ------------------------------------------------------------------ public API
    def submit(self, goal: str, task_id: str | None = None, level: str = "") -> str:
        task = self._new_task(goal, task_id, level)
        self._emit_status(task, "queued")
        self._q.put((task, False))
        self._ensure_worker()
        return task["id"]

    def chat(self, message: str) -> dict:
        return {"task_id": self.submit(message), "mode": "direct" if message.strip().startswith("/") else "task"}

    def run(self, goal: str, task_id: str | None = None, level: str = "") -> dict:
        return self._execute(self._new_task(goal, task_id, level), False)

    def direct(self, line: str, task_id: str | None = None) -> dict:
        return self.run(line if line.strip().startswith("/") else "/" + line, task_id)

    def run_custom(self, agent: dict, allowed_tools: list, message: str, task_id: str | None = None) -> dict:
        """Run one message through a Custom Agent (wonba/agent/custom_agents.py): the SAME task loop as any other
        WONBA task (same model loop, same ToolExecutor, same approvals/risk/audit/undo), except the tool schemas
        offered to the model and the tools ToolExecutor will actually run are both restricted to `allowed_tools`
        (enforced in tools.py itself, not just by not offering the schema)."""
        task = self._new_task(message, task_id)
        allowed_tools = sorted(set(allowed_tools))
        task["custom_agent"] = {"name": agent.get("name", ""), "tools": allowed_tools}
        if agent.get("budget_level") == "long":
            hours = float(agent.get("hours") or self.app.settings.get("agent.long_hours", 8))
            hours = max(0.05, min(hours, float(self.app.settings.get("agent.max_hours", 72))))
            task["budget"] = {"long": True, "hours": hours,
                              "max_steps": max(int(self.app.settings.get("agent.max_steps", 40)),
                                               int(self.app.settings.get("agent.long_max_steps", 5000))),
                              "deadline": time.time() + hours * 3600}
        ar = is_arabic((agent.get("instructions") or "") + " " + message)
        block = (f"أنت الوكيل المخصص الذي أنشأه المستخدم باسم «{agent.get('name', '')}». هذه تعليماته لك:\n"
                 f"{agent.get('instructions', '')}\n\nمسموح لك فقط باستخدام هذه الأدوات: "
                 f"{', '.join(allowed_tools) or '(لا شيء)'}. أي أداة غير هذه سترفض تلقائياً." if ar else
                 f"You are the Custom Agent the user named \"{agent.get('name', '')}\". Their instructions for you:\n"
                 f"{agent.get('instructions', '')}\n\nYou may use ONLY these tools: "
                 f"{', '.join(allowed_tools) or '(none)'}. Any other tool will be refused automatically.")
        task["messages"] = [{"role": "system", "content": system_prompt(self.app, [block])},
                            {"role": "user", "content": message}]
        return self._execute(task, False)

    def resume(self, task_id: str, wait: bool = False):
        task = self._load(task_id)
        if not task:
            raise KeyError(task_id)
        if wait:
            return self._execute(task, True)
        self._emit_status(task, "queued")
        self._q.put((task, True))
        self._ensure_worker()
        return task_id

    def tasks(self, limit: int = 50) -> list:
        return self.app.db.query("SELECT id, goal, status, created, updated, verified FROM tasks ORDER BY updated DESC "
                                 "LIMIT ?", (limit,))

    def get(self, task_id: str) -> dict | None:
        t = self._load(task_id)
        if t:
            t.pop("messages", None)
        return t

    def on_stop(self, reason):
        while True:
            try:
                task, _ = self._q.get_nowait()
            except queue.Empty:
                break
            self._finalize(task, "stopped", f"stopped before start ({reason})")

    # ------------------------------------------------------------------ worker
    def _ensure_worker(self):
        with self._wlock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._loop, daemon=True, name="wonba-agent")
                self._worker.start()

    def _loop(self):
        while True:
            try:
                task, resume = self._q.get(timeout=30)
            except queue.Empty:
                return
            try:
                self._execute(task, resume)
            except Exception as e:  # noqa: BLE001
                self._finalize(task, "failed", f"internal error: {type(e).__name__}: {e}")

    # ------------------------------------------------------------------ task records
    def _new_task(self, goal, task_id=None, level: str = "") -> dict:
        from ..llm.levels import normalize
        now = time.time()
        t = {"id": task_id or uuid.uuid4().hex[:12], "goal": goal, "status": "new", "created": now, "updated": now,
             "messages": [], "outcomes": [], "verified": False, "final": "", "report": {}, "level": normalize(level)}
        self._save(t)
        self.app.audit.record("task_start", task_id=t["id"], goal=goal, level=t["level"])
        return t

    def _llm_for(self, task):
        """The model client for this task: the chosen level's model (hidden behind the level), else the default."""
        lv = task.get("level") or ""
        models = getattr(self.app, "models", None)
        if lv and models is not None:
            try:
                cl = models.client("chat", level=lv)
                if cl is not None:
                    return cl
            except Exception:  # noqa: BLE001
                pass
        return self.app.llm

    def _cloud_instead(self, llm, err, task):
        """A model on this computer that cannot answer (it did not load, ran out of memory, is not running): the task
        continues on the WONBA server's level instead, once per task, and the user is told. The server's levels are
        WONBA's own (no paid key of the user's is used); the user can switch back on the models page."""
        if task.get("_cloud_tried"):
            return None
        task["_cloud_tried"] = True
        app, models = self.app, getattr(self.app, "models", None)
        inner = getattr(llm, "_c", llm)
        base = str(getattr(inner, "v1", "") or getattr(inner, "base_url", "") or "")
        if models is None or not re.match(r"^https?://(127\.0\.0\.1|localhost|\[::1\])", base):
            return None
        try:
            if not models.cloud_status()["connected"]:
                if not models.connect_cloud().get("ok"):
                    return None
            else:
                models.set_default("wonba-medium")
            app.llm = models.client("chat")
            cl = models.client("chat", level=task.get("level") or "medium")
        except Exception:  # noqa: BLE001
            return None
        if cl is None:
            return None
        ar = is_arabic(task["goal"])
        note = ("النموذج المحلي على جهازك ما قدر يشتغل (غالباً الذاكرة ما تكفي)، فكمّلت على سيرفر WONBA. "
                "تقدر ترجع للمحلي من صفحة النماذج." if ar else
                "The model on this computer could not run (most likely not enough memory), so WONBA continued on the "
                "WONBA server. You can switch back on the models page.")
        app.events.emit("model_fallback", role="chat", wanted="local", used="wonba-cloud", task_id=task["id"], note=note)
        app.events.emit("task_step", task_id=task["id"], step="model", status="running", title=note)
        app.audit.record("model_fallback", wanted=base, used="wonba-cloud", reason=str(err)[:200])
        return cl

    def _save(self, t):
        t["updated"] = time.time()
        self.app.db.execute(
            "INSERT OR REPLACE INTO tasks(id,goal,status,created,updated,project,plan,messages,result,verified) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (t["id"], t["goal"], t["status"], t["created"], t["updated"], t.get("project", ""), "",
             json.dumps(t["messages"], ensure_ascii=False, default=str),
             json.dumps({"outcomes": t["outcomes"], "final": t["final"], "report": t["report"]}, ensure_ascii=False,
                        default=str), int(bool(t["verified"]))))

    def _load(self, task_id) -> dict | None:
        r = self.app.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        if not r:
            return None
        res = json.loads(r["result"] or "{}")
        return {"id": r["id"], "goal": r["goal"], "status": r["status"], "created": r["created"], "updated": r["updated"],
                "messages": json.loads(r["messages"] or "[]"), "outcomes": res.get("outcomes", []),
                "final": res.get("final", ""), "report": res.get("report", {}), "verified": bool(r["verified"])}

    def _emit_status(self, t, status):
        t["status"] = status
        self._save(t)
        self.app.events.emit("task_status", task_id=t["id"], status=status, verified=bool(t["verified"]), goal=t["goal"][:200])

    # ------------------------------------------------------------------ execution
    def _llm_ready(self) -> bool:
        llm = getattr(self.app, "llm", None)
        try:
            return llm is not None and bool(llm.available)
        except Exception:
            return False

    def _execute(self, task, resume=False) -> dict:
        app = self.app
        if app.stop.stopped:
            return self._finalize(task, "stopped", "emergency stop is active - press resume first")
        self.current = task["id"]
        self._emit_status(task, "running")
        try:
            goal = task["goal"].strip()
            if goal.startswith("/"):
                return self._direct(goal, task)
            if self._llm_ready():
                return self._llm_loop(task, resume)
            return self._offline(task)
        except Exception as e:  # noqa: BLE001
            return self._finalize(task, "failed", f"{type(e).__name__}: {e}")
        finally:
            self.current = None

    def _call(self, task, name, args, call_id="") -> dict:
        app = self.app
        tool = app.tools.get(name)
        try:
            summary = tool.summary(args) if tool and tool.summary else f"{name} {json.dumps(args, ensure_ascii=False)[:160]}"
        except Exception:
            summary = name
        step = len(task["outcomes"]) + 1
        app.events.emit("task_step", task_id=task["id"], step=step, title=summary, status="running", tool=name)
        ca = task.get("custom_agent")
        extra = {"allowed_tools": set(ca["tools"]) | {"task_done"}} if ca else {}
        out = app.executor.execute(name, args, ToolContext(app, task_id=task["id"], step=step, extra=extra), call_id)
        data = out.data if isinstance(out.data, dict) else {"value": out.data}
        o = {"call_id": out.call_id, "tool": name, "ok": out.ok, "status": out.status, "summary": summary,
             "error": out.error, "categories": out.risk.get("categories", []), "approval": out.approval,
             "duration": round(out.duration, 3), "exit_code": data.get("exit_code") if isinstance(data, dict) else None,
             "preview": json.dumps(out.data, ensure_ascii=False, default=str)[:600]}
        o["evidence"] = self._is_evidence(o, data)
        task["outcomes"].append(o)
        app.events.emit("task_step", task_id=task["id"], step=step, title=summary, status=out.status, tool=name)
        o["_out"] = out            # transient (not persisted: removed before save)
        return o

    @staticmethod
    def _is_evidence(o, data) -> bool:
        if not o["ok"]:
            return False
        if o["tool"] in {"run_command", "code_run"}:
            return o["exit_code"] == 0
        if o["tool"] == "project_test":
            return isinstance(data, dict) and data.get("passed", data.get("ok", True)) is not False
        return o["tool"] in EVIDENCE_TOOLS

    @staticmethod
    def _is_modification(o) -> bool:
        # undo_last restores a recorded state and the journal itself checks it (conflict detection)
        return o["ok"] and bool(set(o["categories"]) & MODIFY_CATS) and o["tool"] not in EVIDENCE_TOOLS | {"undo_last"}

    def _needs_verification(self, task) -> bool:
        if not self.app.settings.get("agent.require_verification", True):
            return False
        mods = [i for i, o in enumerate(task["outcomes"]) if self._is_modification(o)]
        if not mods:
            return False
        ev = [i for i, o in enumerate(task["outcomes"]) if o.get("evidence")]
        return not ev or max(ev) < max(mods)

    def _strip(self, task):
        for o in task["outcomes"]:
            o.pop("_out", None)

    # ---- model loop
    def _select_tools(self, goal):
        tools = self.app.tools.list(platform=self.app.platform, offline=self.app.offline)
        if len(tools) <= 24:
            return tools
        g = intents.fold(goal)
        groups = set(ALWAYS_GROUPS)
        for grp, kws in GROUP_HINTS.items():
            if any(k in g for k in kws):
                groups.add(grp)
        sk = getattr(self.app, "skills", None)
        if sk is not None and getattr(sk, "triggered", None) and sk.triggered(goal):
            groups.add("skills")
        return [t for t in tools if t.group in groups or t.name == "task_done"]

    def _custom_tools(self, allowed):
        allowed = set(allowed)
        tools = self.app.tools.list(platform=self.app.platform, offline=self.app.offline)
        return [t for t in tools if t.name in allowed or t.name == "task_done"]

    def _context(self, goal) -> list[str]:
        out = []
        sk = getattr(self.app, "skills", None)
        if sk is not None:
            try:
                made = sk.ensure_for(goal)
                if made:
                    self.app.events.emit("assistant_message", task_id="", text="أضفت مهارات تلقائياً: " + "، ".join(made), final=False)
                out.append(sk.instructions_for(goal))
            except Exception:
                pass
        mem = getattr(self.app, "memory", None)
        if mem is not None:
            try:
                k = int(((self.app.settings.get("evolution.active", {}) or {}).get("memory_k")) or 4)
                hits = mem.search(goal, limit=k)
                if hits:
                    out.append("Relevant notes from memory:\n" + "\n".join(f"- {h['content'][:300]}" for h in hits))
            except Exception:
                pass
        try:
            rows = self.app.db.query("SELECT name, path, kind, commands FROM projects")
            known = [r for r in rows if r["name"] and r["name"].lower() in goal.lower()]
            if known:
                out.append("Known projects:\n" + "\n".join(f"- {r['name']} ({r['kind']}) at {r['path']} commands={r['commands']}"
                                                         for r in known))
        except Exception:
            pass
        return out

    def _trim(self, msgs):
        budget = int(self.app.settings.get("llm.context_chars", 28000))
        size = lambda ms: sum(len(json.dumps(m, ensure_ascii=False)) for m in ms)  # noqa: E731
        if size(msgs) <= budget:
            return msgs
        out = [dict(m) for m in msgs]
        for m in out[:-6]:
            if m.get("role") == "tool" and len(m.get("content") or "") > 400:
                m["content"] = m["content"][:300] + " …[trimmed]"
        while size(out) > budget and len(out) > 8:
            out.pop(2)
            while len(out) > 2 and out[2].get("role") == "tool":
                out.pop(2)
        return out

    def _llm_loop(self, task, resume) -> dict:
        app, tid, goal = self.app, task["id"], task["goal"]
        ar = is_arabic(goal)
        if not task["messages"]:
            task["messages"] = [{"role": "system", "content": system_prompt(app, self._context(goal))},
                                {"role": "user", "content": goal}]
        elif resume:
            task["messages"].append({"role": "user", "content": "تابع المهمة من حيث توقفت؛ افحص الوضع الحالي أولاً." if ar
                                     else "Continue the task from where it stopped; check the current state first."})
        ca = task.get("custom_agent")
        schemas = [t.schema() for t in (self._custom_tools(ca["tools"]) if ca else self._select_tools(goal))]
        limit = int(app.settings.get("agent.tool_output_chars", 6000))
        nudges, final = 0, ""
        llm = self._llm_for(task)
        if not task.get("budget"):
            task["budget"] = task_budget(goal, app.settings)
            if task["budget"]["long"]:
                app.events.emit("task_step", task_id=tid, step="budget", status="running",
                                title=(f"مهمة طويلة: حتى {task['budget']['hours']:g} ساعة (زر الإيقاف يعمل في أي لحظة)" if ar else
                                       f"Long task: up to {task['budget']['hours']:g} hours (Stop works at any moment)"))
        for _ in range(int(task["budget"]["max_steps"])):
            if app.stop.stopped:
                return self._finalize(task, "stopped", final)
            if budget_over(task["budget"]):
                return self._finalize(task, "stopped", (final + "\n\n" if final else "") + (
                    f"انتهى الوقت المحدد للمهمة ({task['budget']['hours']:g} ساعة)." if ar else
                    f"The task's time budget ({task['budget']['hours']:g} hours) has ended."))
            try:
                res = llm.chat(self._trim(task["messages"]), tools=schemas, stream=True,
                                   on_delta=lambda d: app.events.emit("assistant_delta", task_id=tid, text=d),
                                   stop_event=getattr(app.stop, "_flag", None))
            except Exception as e:  # noqa: BLE001
                if app.stop.stopped:
                    return self._finalize(task, "stopped", final)
                alt = self._cloud_instead(llm, e, task)
                if alt is not None:
                    llm = alt
                    continue
                from ..llm.client import explain_error
                app.audit.record("model_error", task_id=tid, error=str(e)[:500])
                return self._finalize(task, "failed", explain_error(e, ar=ar))
            if app.stop.stopped:
                return self._finalize(task, "stopped", res.content or final)
            if res.tool_calls:
                task["messages"].append({"role": "assistant", "content": res.content or "",
                                         "tool_calls": [c.to_openai() for c in res.tool_calls]})
                if res.content:
                    app.events.emit("assistant_message", task_id=tid, text=res.content, final=False)
                done = None
                for c in res.tool_calls:
                    if app.stop.stopped:
                        break
                    o = self._call(task, c.name, c.arguments, c.id)
                    task["messages"].append({"role": "tool", "tool_call_id": c.id, "name": c.name,
                                             "content": o["_out"].to_model_text(limit)})
                    if c.name == "task_done" and o["ok"]:
                        done = str(c.arguments.get("summary", ""))
                self._strip(task)
                self._save(task)
                if done is None:
                    continue
                final = done
            else:
                final = res.content
                task["messages"].append({"role": "assistant", "content": res.content})
            if self._needs_verification(task) and nudges < 2:
                nudges += 1
                task["messages"].append({"role": "user", "content": VERIFY_NUDGE_AR if ar else VERIFY_NUDGE})
                app.events.emit("task_step", task_id=tid, step=len(task["outcomes"]), title="verification required",
                                status="running", tool="verify")
                continue
            return self._finalize(task, None, final)
        return self._finalize(task, "incomplete", final or "step limit reached")

    # ---- offline natural language (no model)
    def _offline(self, task) -> dict:
        goal, ar = task["goal"], is_arabic(task["goal"])
        it = intents.parse(goal, self.app)
        if it is None:
            return self._finalize(task, "needs_model", intents.HELP_AR if ar else intents.HELP_EN)
        args, err = intents.fit_args(self.app, it.tool, it.args)
        if err:
            return self._finalize(task, "failed", err)
        o = self._call(task, it.tool, args)
        self._verify_step(task, o, it.verify)
        out = o["_out"]
        self._strip(task)
        if o["ok"]:
            msg = ("تم التنفيذ: " if ar else "Done: ") + it.label + self._fmt(out.data)
        else:
            msg = ("تعذّر التنفيذ: " if ar else "Could not do it: ") + f"{it.label} — {out.status}: {out.error}"
        return self._finalize(task, None if o["ok"] else self._fail_status(out.status), msg)

    def _verify_step(self, task, o, verify):
        """Run a real read-back check after a change (offline intents and direct commands)."""
        if not (o["ok"] and verify):
            return
        vtool, vsem, expected = verify
        vargs, verr = intents.fit_args(self.app, vtool, vsem)
        if verr:
            return
        v = self._call(task, vtool, vargs)
        if expected and v["ok"] and expected not in json.dumps(v["_out"].data, ensure_ascii=False, default=str):
            v["evidence"] = False
            v["error"] = "content read back does not match"

    @staticmethod
    def _fail_status(st):
        return {"denied": "denied", "blocked": "blocked", "stopped": "stopped"}.get(st, "failed")

    # ---- direct commands
    DIRECT = {
        "run": ("run_command", "command"), "ps": ("run_command", "command"), "pwsh": ("run_command", "command"),
        "cmd": ("run_command", "command"), "bash": ("run_command", "command"), "sh": ("run_command", "command"),
        "open": ("app_launch", "name"), "url": ("open_url", "url"), "ls": ("fs_list", "path"), "cat": ("fs_read", "path"),
        "mkdir": ("fs_mkdir", "path"), "rm": ("fs_delete", "path"), "delete": ("fs_delete", "path"),
        "clone": ("github_clone", "url"), "search": ("github_search", "query"), "find": ("fs_search", "query"),
        "test": ("project_test", "name"), "install": ("tool_install", "name"), "tools": ("tool_check", None),
        "health": ("health_check", None), "remember": ("memory_save", "content"), "recall": ("memory_search", "query"),
        "analyze": ("project_analyze", "path"), "observe": ("screen_observe", None),
    }
    SHELLS = {"ps": "powershell", "pwsh": "powershell", "cmd": "cmd", "bash": "bash", "sh": "sh"}

    def _direct(self, line, task) -> dict:
        app, ar = self.app, is_arabic(line)
        cmd, _, rest = line[1:].strip().partition(" ")
        cmd, rest = cmd.lower(), rest.strip()
        if cmd in ("help", "?", ""):
            return self._finalize(task, "completed", self.help_text())
        if cmd == "stop":
            app.stop.trigger("direct command /stop")
            return self._finalize(task, "stopped", "emergency stop triggered")
        if cmd == "resume":
            app.stop.reset()
            return self._finalize(task, "completed", "resumed")
        if cmd == "offline":
            app.set_offline(rest.lower() in ("on", "1", "true", "تشغيل", ""))
            return self._finalize(task, "completed", f"offline mode: {'ON' if app.offline else 'off'}")
        if cmd == "tasks":
            return self._finalize(task, "completed", "\n".join(f"{t['id']} [{t['status']}] {t['goal'][:60]}" for t in self.tasks(15)))
        if cmd == "models":
            h = app.llm.health(refresh=True) if app.llm else {"ok": False, "error": "no client"}
            return self._finalize(task, "completed", json.dumps(h, ensure_ascii=False))
        if cmd == "undo":
            sem = {"id": rest} if rest and not rest.isdigit() else {"n": int(rest or 1)}
            return self._direct_tool(task, "undo_last", sem)
        if cmd == "write":
            path, _, content = rest.partition(" ")
            return self._direct_tool(task, "fs_write", {"path": intents.resolve(app, path),
                                                        "content": content.replace("\\n", "\n")})
        if cmd == "site":
            name, _, desc = rest.partition(" ")
            return self._direct_tool(task, "website_build", {"name": name or "site", "description": desc or name})
        if cmd not in self.DIRECT:
            return self._finalize(task, "failed", f"unknown command /{cmd}. " + ("اكتب /help" if ar else "type /help"))
        tool, key = self.DIRECT[cmd]
        sem = {}
        if key == "command":
            sem = {"command": rest, "shell": self.SHELLS.get(cmd, "auto")}
        elif key in ("path",):
            sem = {"path": intents.resolve(app, rest)}
        elif key == "name" and tool == "app_launch" and re.match(r"^(https?://|www\.)", rest):
            tool, sem = "open_url", {"url": rest if rest.startswith("http") else "https://" + rest}
        elif key == "query" and tool == "fs_search":
            sem = {"query": rest, "root": str(app.workspace)}
        elif key:
            sem = {key: rest}
        return self._direct_tool(task, tool, sem)

    def _direct_tool(self, task, tool, sem) -> dict:
        args, err = intents.fit_args(self.app, tool, sem)
        if err:
            return self._finalize(task, "failed", err)
        o = self._call(task, tool, args)
        verify = {"fs_write": ("fs_read", {"path": sem.get("path")}, sem.get("content") or None),
                  "fs_mkdir": ("fs_info", {"path": sem.get("path")}, None)}.get(tool)
        self._verify_step(task, o, verify)
        out = o["_out"]
        self._strip(task)
        if o["ok"]:
            return self._finalize(task, None, f"✔ {o['summary']}" + self._fmt(out.data))
        return self._finalize(task, self._fail_status(out.status), f"✖ {o['summary']} — {out.status}: {out.error}")

    @staticmethod
    def _fmt(data) -> str:
        if data is None:
            return ""
        if isinstance(data, dict):
            for k in ("output", "content", "text", "stdout"):
                if isinstance(data.get(k), str) and data[k].strip():
                    return "\n" + data[k][-3000:]
            for k in ("entries", "items", "results", "files", "matches"):
                if isinstance(data.get(k), list):
                    rows = [(x.get("name") or x.get("path") or json.dumps(x, ensure_ascii=False)) if isinstance(x, dict)
                            else str(x) for x in data[k][:60]]
                    return "\n" + "\n".join(rows)
        if isinstance(data, dict) and data.get("path"):
            bits = [str(data.get("action") or ""), str(data["path"])]
            if data.get("bytes") is not None:
                bits.append(f"({data['bytes']} bytes)")
            return "\n" + " ".join(b for b in bits if b)
        txt = json.dumps(data, ensure_ascii=False, default=str)
        return "\n" + (txt[:1500] + "…" if len(txt) > 1500 else txt)

    def help_text(self) -> str:
        return ("Direct commands (work without a model / offline):\n"
                "/run <cmd>  /ps <cmd>  /cmd <cmd>  /bash <cmd>   run a real command in the live terminal\n"
                "/open <app|path>  /url <url>   /ls [path]  /cat <file>  /write <file> <text>  /mkdir <dir>  /rm <path>\n"
                "/find <name>  /analyze <dir>  /site <name> <description>  /test <project>\n"
                "/clone <url>  /search <query>  /tools  /install <tool>  /health  /observe\n"
                "/remember <text>  /recall <query>  /undo [n|id]  /tasks  /models  /offline on|off  /stop  /resume")

    # ---- final report (facts only)
    def _report(self, task, status) -> dict:
        outs = task["outcomes"]
        counts = {"total": len(outs), "ok": 0, "error": 0, "denied": 0, "blocked": 0, "stopped": 0, "invalid": 0}
        for o in outs:
            key = "ok" if o["ok"] else (o["status"] if o["status"] in counts else "error")
            counts[key] += 1
        verified = not self._needs_verification(task)
        return {"task_id": task["id"], "status": status, "verified": verified, "counts": counts,
                "steps": [{k: o[k] for k in ("tool", "summary", "status", "ok", "duration", "approval", "exit_code")}
                          for o in outs],
                "evidence": [f"{o['tool']}: {o['summary']}" + (f" (exit {o['exit_code']})" if o["exit_code"] is not None else "")
                             for o in outs if o.get("evidence")],
                "modifications": [o["summary"] for o in outs if self._is_modification(o)]}

    def _finalize(self, task, status, text) -> dict:
        self._strip(task)
        if status is None:
            mods = any(self._is_modification(o) for o in task["outcomes"])
            status = "unverified" if (mods and self._needs_verification(task)) else "completed"
        rep = self._report(task, status)
        ar = is_arabic(task["goal"])
        footer = report_text(rep, ar) if rep["counts"]["total"] else ""
        msg = ((text or "").strip() + ("\n\n" + footer if footer else "")).strip()
        task.update(final=(text or "").strip(), report=rep, verified=rep["verified"] and status == "completed")
        task["status"] = status
        self._save(task)
        self.app.audit.record("task_end", task_id=task["id"], status=status, verified=task["verified"], counts=rep["counts"])
        self.app.events.emit("assistant_message", task_id=task["id"], text=msg, final=True)
        self.app.events.emit("task_status", task_id=task["id"], status=status, verified=task["verified"],
                             goal=task["goal"][:200])
        return {"task_id": task["id"], "status": status, "verified": task["verified"], "message": msg, "report": rep}
