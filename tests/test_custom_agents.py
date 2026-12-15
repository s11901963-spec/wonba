"""Custom Agents: creation/validation against the REAL tool catalogue, CRUD, and the tool restriction enforced at
actual execution time (not just hidden from the model) when a custom agent runs through the real orchestrator.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402

from wonba.llm.client import ChatResult, ToolCall  # noqa: E402


class ScriptedLLM:
    """TEST DOUBLE for the model: replays scripted tool calls. Every tool it calls runs for real through the real
    ToolExecutor (real risk assessment, real approval gate, real file I/O)."""
    model = "fake"
    available = True

    def __init__(self, steps):
        self.steps = list(steps)

    def health(self, refresh=False):
        return {"ok": True, "model": "scripted"}

    def chat(self, messages, tools=None, stream=False, on_delta=None, stop_event=None, **kw):
        step = self.steps.pop(0) if self.steps else ("text", "done")
        kind, payload = step
        if kind == "tool":
            name, args = payload
            return ChatResult("", [ToolCall(f"c{len(self.steps)}", name, args)])
        if on_delta:
            on_delta(payload)
        return ChatResult(payload)


class CustomAgentsTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, modules=["terminal", "files", "memory", "skills", "agent", "custom_agents"])
        self.ws = Path(self.app.workspace)

    def tearDown(self):
        cleanup(self.app)

    # ---- creation validates against the REAL tool catalogue
    def test_available_tools_is_the_real_registry(self):
        names = {t["name"] for t in self.app.custom_agents.available_tools()}
        self.assertIn("fs_write", names)
        self.assertNotIn("task_done", names)           # always implicitly allowed, not something to pick
        self.assertEqual(names, {n for n in self.app.tools.names() if n != "task_done"})

    def test_create_rejects_unknown_tool_and_empty_fields(self):
        r = self.app.custom_agents.create("x", "do things", ["this_tool_does_not_exist"])
        self.assertFalse(r["ok"])
        self.assertIn("أداة غير معروفة", r["error"])
        self.assertFalse(self.app.custom_agents.create("", "do things", ["fs_write"])["ok"])
        self.assertFalse(self.app.custom_agents.create("x", "", ["fs_write"])["ok"])
        self.assertFalse(self.app.custom_agents.create("x", "do things", [])["ok"])
        self.assertFalse(self.app.custom_agents.create("x", "do things", ["fs_write"], budget_level="forever")["ok"])

    def test_create_list_get_find_by_name(self):
        r = self.app.custom_agents.create("Note Writer", "You only ever write small notes the user asks for.",
                                          ["fs_write", "fs_read"], budget_level="normal")
        self.assertTrue(r["ok"], r)
        aid = r["id"]
        a = self.app.custom_agents.get(aid)
        self.assertEqual(a["name"], "Note Writer")
        self.assertEqual(a["tools"], ["fs_read", "fs_write"])
        self.assertEqual(a["budget_level"], "normal")
        self.assertEqual([x["id"] for x in self.app.custom_agents.list()], [aid])
        self.assertEqual(self.app.custom_agents.find_by_name("note writer")["id"], aid)   # case-insensitive
        self.assertIsNone(self.app.custom_agents.find_by_name("no such agent"))

    # ---- update / delete
    def test_update_and_delete(self):
        aid = self.app.custom_agents.create("A", "instructions A", ["fs_write"])["id"]
        u = self.app.custom_agents.update(aid, name="A2", tools=["fs_write", "fs_read"], budget_level="long", hours=2)
        self.assertTrue(u["ok"], u)
        a = self.app.custom_agents.get(aid)
        self.assertEqual(a["name"], "A2")
        self.assertEqual(a["tools"], ["fs_read", "fs_write"])
        self.assertEqual(a["budget_level"], "long")
        self.assertEqual(a["hours"], 2.0)
        bad = self.app.custom_agents.update(aid, tools=["nope_tool"])
        self.assertFalse(bad["ok"])
        self.assertEqual(self.app.custom_agents.get(aid)["tools"], ["fs_read", "fs_write"])  # unchanged on error
        self.assertTrue(self.app.custom_agents.delete(aid)["ok"])
        self.assertIsNone(self.app.custom_agents.get(aid))
        self.assertFalse(self.app.custom_agents.update(aid, name="z")["ok"])
        r = self.app.custom_agents.run(aid, "hello")
        self.assertFalse(r["ok"])

    # ---- the real enforcement: an agent without fs_write cannot use it, even if something tries
    def test_tool_restriction_enforced_at_execution_not_just_the_picker(self):
        aid = self.app.custom_agents.create(
            "Reader Only", "You only read files for the user; never write or change anything.",
            ["fs_read"])["id"]
        target = self.ws / "should_not_be_written.txt"
        self.app.llm = ScriptedLLM([
            ("tool", ("fs_write", {"path": str(target), "content": "should never land on disk"})),
            ("tool", ("task_done", {"summary": "tried"})),
        ])
        res = self.app.custom_agents.run(aid, "write a file please")
        self.assertFalse(target.exists(), "fs_write ran even though this agent was never given fs_write")
        steps = res["report"]["steps"]
        fs_write_step = next(s for s in steps if s["tool"] == "fs_write")
        self.assertFalse(fs_write_step["ok"])
        self.assertEqual(fs_write_step["status"], "denied")

    # ---- a real, successful run of an agent that DOES have the tool it needs
    def test_allowed_tool_runs_for_real_and_task_completes(self):
        aid = self.app.custom_agents.create(
            "Note Writer", "You write short notes to files the user asks for, then confirm.",
            ["fs_write"])["id"]
        target = self.ws / "agent_note.txt"
        self.app.llm = ScriptedLLM([
            ("tool", ("fs_write", {"path": str(target), "content": "hello from the custom agent"})),
            ("tool", ("task_done", {"summary": "wrote the note"})),
        ])
        res = self.app.custom_agents.run(aid, "write me a note")
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_text(encoding="utf-8"), "hello from the custom agent")
        self.assertGreaterEqual(res["report"]["counts"]["ok"], 2)
        self.assertEqual(res["report"]["counts"]["denied"], 0)

    # ---- invoked by name from the main chat agent's own tool-calling loop (custom_agent_run)
    def test_invoked_by_name_from_main_chat_agent(self):
        self.app.custom_agents.create("Note Writer", "You write short notes.", ["fs_write"])
        target = self.ws / "from_chat.txt"
        self.app.llm = ScriptedLLM([
            ("tool", ("custom_agent_run", {"name": "Note Writer", "message": "write from_chat.txt saying hi"})),
            ("tool", ("task_done", {"summary": "dispatched"})),
        ])
        # the nested custom-agent run has no more scripted steps left for it to call fs_write with, so it will not
        # write a file by itself here; this proves dispatch-by-name reaches the real module, not that the nested
        # model wrote anything (that is proven by test_allowed_tool_runs_for_real_and_task_completes above).
        r = self.app.agent.run("use the Note Writer agent")
        dispatch = next(s for s in r["report"]["steps"] if s["tool"] == "custom_agent_run")
        self.assertTrue(dispatch["ok"], dispatch)


if __name__ == "__main__":
    unittest.main()
