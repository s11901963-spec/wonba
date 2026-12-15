"""Custom Agents: the user names an agent, writes its instructions, and picks a subset of WONBA's REAL, currently
registered tools for it to use (never more than the owner of this WONBA install already has, never a bypass of the
approval/risk gate in tools.py), plus a time budget (normal steps, or an explicit hours budget).

Running one does not build a new execution engine: it opens one Orchestrator task (wonba/agent/orchestrator.py
Orchestrator.run_custom) whose system prompt is the agent's own instructions and whose tool schemas AND actual
executable tools are both restricted to the chosen subset. The restriction is enforced inside ToolExecutor.execute
itself (tools.py's `ctx.extra["allowed_tools"]` check), so a tool outside the list is refused even if something still
tries to call it - not merely hidden from the model.
"""
from __future__ import annotations

import json
import time
import uuid

from .tools import Tool

BUDGET_LEVELS = ("normal", "long")

SCHEMA = """CREATE TABLE IF NOT EXISTS custom_agents(
    id TEXT PRIMARY KEY, name TEXT, instructions TEXT, tools TEXT, budget_level TEXT, hours REAL,
    created REAL, updated REAL)"""


class CustomAgents:
    def __init__(self, app):
        self.app = app
        self.app.db.execute(SCHEMA)

    # ------------------------------------------------------------------ the real tool catalogue (never a fake list)
    def available_tools(self) -> list[dict]:
        return [{"name": t.name, "description": t.description, "group": t.group, "categories": list(t.categories)}
                for t in self.app.tools.list(platform=self.app.platform, offline=self.app.offline)
                if t.name != "task_done"]

    def _valid_tool_names(self) -> set:
        return {t.name for t in self.app.tools.list(platform=self.app.platform, offline=self.app.offline)}

    @staticmethod
    def _row(r) -> dict:
        return {"id": r["id"], "name": r["name"], "instructions": r["instructions"],
                "tools": json.loads(r["tools"] or "[]"), "budget_level": r["budget_level"], "hours": r["hours"],
                "created": r["created"], "updated": r["updated"]}

    def _check_tools(self, tools) -> tuple:
        """Returns (clean_sorted_list, error). Every name must be a tool that really exists right now."""
        valid = self._valid_tool_names()
        clean = sorted({str(t) for t in (tools or [])})
        unknown = [t for t in clean if t not in valid]
        if unknown:
            return [], f"أداة غير معروفة، غير مسجّلة على هذا الجهاز: {unknown}"
        if not clean:
            return [], "اختر أداة واحدة على الأقل"
        return clean, ""

    # ------------------------------------------------------------------ CRUD
    def create(self, name: str, instructions: str, tools: list, budget_level: str = "normal",
               hours: float | None = None) -> dict:
        name = (name or "").strip()
        instructions = (instructions or "").strip()
        if not name:
            return {"ok": False, "error": "الاسم مطلوب"}
        if not instructions:
            return {"ok": False, "error": "التعليمات مطلوبة"}
        if budget_level not in BUDGET_LEVELS:
            return {"ok": False, "error": f"الميزانية الزمنية يجب أن تكون واحدة من: {BUDGET_LEVELS}"}
        clean, err = self._check_tools(tools)
        if err:
            return {"ok": False, "error": err}
        aid = uuid.uuid4().hex[:12]
        now = time.time()
        self.app.db.execute(
            "INSERT INTO custom_agents(id,name,instructions,tools,budget_level,hours,created,updated) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (aid, name, instructions, json.dumps(clean, ensure_ascii=False), budget_level,
             float(hours) if hours else None, now, now))
        self.app.audit.record("custom_agent_create", id=aid, name=name, tools=clean, budget_level=budget_level)
        return {"ok": True, "id": aid}

    def list(self) -> list:
        rows = self.app.db.query("SELECT id,name,instructions,tools,budget_level,hours,created,updated "
                                 "FROM custom_agents ORDER BY updated DESC")
        return [self._row(r) for r in rows]

    def get(self, aid: str) -> dict | None:
        r = self.app.db.one("SELECT id,name,instructions,tools,budget_level,hours,created,updated "
                            "FROM custom_agents WHERE id=?", (aid,))
        return self._row(r) if r else None

    def find_by_name(self, name: str) -> dict | None:
        rows = self.app.db.query("SELECT id FROM custom_agents WHERE lower(name)=lower(?)", ((name or "").strip(),))
        return self.get(rows[0]["id"]) if rows else None

    def update(self, aid: str, **fields) -> dict:
        a = self.get(aid)
        if not a:
            return {"ok": False, "error": "وكيل غير معروف"}
        name = str(fields.get("name", a["name"])).strip() or a["name"]
        instructions = str(fields.get("instructions", a["instructions"])).strip() or a["instructions"]
        budget_level = fields.get("budget_level", a["budget_level"])
        if budget_level not in BUDGET_LEVELS:
            return {"ok": False, "error": f"الميزانية الزمنية يجب أن تكون واحدة من: {BUDGET_LEVELS}"}
        hours = fields.get("hours", a["hours"])
        clean, err = self._check_tools(fields.get("tools", a["tools"]))
        if err:
            return {"ok": False, "error": err}
        self.app.db.execute(
            "UPDATE custom_agents SET name=?,instructions=?,tools=?,budget_level=?,hours=?,updated=? WHERE id=?",
            (name, instructions, json.dumps(clean, ensure_ascii=False), budget_level,
             float(hours) if hours else None, time.time(), aid))
        self.app.audit.record("custom_agent_update", id=aid, name=name, tools=clean)
        return {"ok": True, "id": aid}

    def delete(self, aid: str) -> dict:
        if not self.get(aid):
            return {"ok": False, "error": "وكيل غير معروف"}
        self.app.db.execute("DELETE FROM custom_agents WHERE id=?", (aid,))
        self.app.audit.record("custom_agent_delete", id=aid)
        return {"ok": True}

    # ------------------------------------------------------------------ run (through the real orchestrator)
    def run(self, aid: str, message: str, task_id: str | None = None) -> dict:
        agent = self.get(aid)
        if not agent:
            return {"ok": False, "error": "وكيل غير معروف"}
        valid = self._valid_tool_names()
        # re-checked at run time, never trusted from storage alone: a tool that no longer exists is dropped, never
        # treated as "allow everything".
        allowed = sorted(set(agent["tools"]) & valid)
        if not allowed:
            return {"ok": False, "error": "لا توجد لهذا الوكيل أداة صالحة على هذا الجهاز بعد الآن"}
        res = self.app.agent.run_custom(agent, allowed, (message or "").strip() or agent["name"], task_id=task_id)
        return {"ok": res.get("status") not in ("failed",), **res}

    # ------------------------------------------------------------------ tools exposed to the (main) chat agent
    def register_tools(self, reg):
        S = {"type": "string"}
        reg.register(Tool(
            "custom_agent_list",
            "List the user's saved Custom Agents (name, instructions, allowed tools, time budget). Use this to tell "
            "the user what agents exist, or to find the right one by name before running it.",
            {"type": "object", "properties": {}},
            lambda a, c: {"agents": [{k: v for k, v in ag.items() if k != "instructions"} for ag in self.list()]},
            group="control"))
        reg.register(Tool(
            "custom_agent_run",
            "Run one of the user's saved Custom Agents by its exact name, on a message/goal. The agent can use ONLY "
            "the tools it was created with - nothing else, and never anything riskier than this system already "
            "allows; any other tool call it attempts is refused.",
            {"type": "object", "properties": {"name": S, "message": S}, "required": ["name", "message"]},
            self._t_run, group="control", summary=lambda a: f"run custom agent '{a.get('name', '')}'"))

    def _t_run(self, a, ctx):
        agent = self.find_by_name(a.get("name") or "")
        if not agent:
            return {"ok": False, "error": f"لا يوجد وكيل مخصص باسم '{a.get('name')}'"}
        return self.run(agent["id"], a.get("message") or "")
