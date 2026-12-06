"""Orchestrator tests.

The model is replaced by ScriptedLLM (a labelled test double that returns pre-written steps). Every tool it calls
runs for real (real files, real processes). If builder modules (files/terminal) are importable they are used;
otherwise minimal REAL fallback tools with the same names are registered here.
"""
import json
import subprocess
import time
import unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.agent.intents import fit_args, parse
from wonba.agent.tools import Tool
from wonba.core.risk import analyze_command, assess_path
from wonba.llm.client import ChatResult, ToolCall


class ScriptedLLM:
    """TEST DOUBLE for the model: replays scripted steps. Not a model; tools still execute for real."""

    def __init__(self, steps):
        self.steps, self.seen, self.available = list(steps), [], True

    def health(self, refresh=False):
        return {"ok": True, "model": "scripted"}

    def chat(self, messages, tools=None, stream=False, on_delta=None, stop_event=None, **kw):
        self.seen.append([dict(m) for m in messages])
        step = self.steps.pop(0) if self.steps else ("text", "done")
        if callable(step):
            step = step()
        kind, payload = step
        if kind == "tool":
            name, args = payload
            return ChatResult("", [ToolCall(f"c{len(self.seen)}", name, args)])
        if on_delta:
            on_delta(payload)
        return ChatResult(payload)


def ensure_real_tools(app):
    """Register REAL minimal tools only when the builder modules did not provide them."""
    ws, dd = str(app.workspace), str(app.data_dir)

    def add(name, params, req, fn, assess):
        if app.tools.get(name) is None:
            app.tools.register(Tool(name, name, {"type": "object", "properties": params, "required": req}, fn, assess=assess,
                                    group="files" if name.startswith("fs_") else "exec"))
    S = {"type": "string"}

    def w(a, c):
        p = Path(a["path"]); p.parent.mkdir(parents=True, exist_ok=True)
        pre = app.undo.before_write(str(p)); p.write_text(a.get("content", ""), encoding="utf-8")
        return {"ok": True, "path": str(p), "undo_id": app.undo.after_write(str(p), pre, c.task_id)}
    add("fs_write", {"path": S, "content": S}, ["path"], w, lambda a, c: assess_path(a["path"], "write", ws, dd))
    add("fs_read", {"path": S}, ["path"], lambda a, c: {"ok": True, "content": Path(a["path"]).read_text(encoding="utf-8")},
        lambda a, c: assess_path(a["path"], "read", ws, dd))
    add("fs_mkdir", {"path": S}, ["path"], lambda a, c: (Path(a["path"]).mkdir(parents=True, exist_ok=True), {"ok": True})[1],
        lambda a, c: assess_path(a["path"], "write", ws, dd))
    add("fs_info", {"path": S}, ["path"], lambda a, c: {"ok": Path(a["path"]).exists(), "is_dir": Path(a["path"]).is_dir()},
        lambda a, c: assess_path(a["path"], "read", ws, dd))
    add("fs_list", {"path": S}, ["path"], lambda a, c: {"ok": True, "entries": sorted(x.name for x in Path(a["path"]).iterdir())},
        lambda a, c: assess_path(a["path"], "read", ws, dd))

    def run(a, c):
        r = subprocess.run(a["command"], shell=True, capture_output=True, text=True, cwd=ws, timeout=60)
        return {"ok": r.returncode == 0, "exit_code": r.returncode, "output": r.stdout + r.stderr}
    add("run_command", {"command": S, "shell": S}, ["command"], run, lambda a, c: analyze_command(a["command"], ws, ws, dd))


class Base(unittest.TestCase):
    approve = True

    def setUp(self):
        self.app = make_app(approve=self.approve, modules=["terminal", "files", "memory", "skills", "agent"])
        ensure_real_tools(self.app)
        self.ws = Path(self.app.workspace)

    def tearDown(self):
        self.app.stop.trigger("test end")
        cleanup(self.app)

    def a(self, tool, **sem):
        args, err = fit_args(self.app, tool, sem)
        self.assertFalse(err, err)
        return args


class ModelLoopTests(Base):
    def test_creates_file_and_verifies(self):
        p = self.ws / "hello.txt"
        self.app.llm = ScriptedLLM([("tool", ("fs_write", self.a("fs_write", path=str(p), content="مرحبا WONBA"))),
                                    ("tool", ("fs_read", self.a("fs_read", path=str(p)))),
                                    ("tool", ("task_done", {"summary": "created hello.txt and read it back"}))])
        r = self.app.agent.run("أنشئ ملف hello.txt")
        self.assertEqual(r["status"], "completed", r["message"])
        self.assertTrue(r["verified"])
        self.assertEqual(p.read_text(encoding="utf-8"), "مرحبا WONBA")
        self.assertEqual(r["report"]["counts"]["ok"], 3)
        self.assertTrue(any(e.startswith("fs_read") for e in r["report"]["evidence"]))
        self.assertIn("تقرير التنفيذ الفعلي", r["message"])

    def test_verification_gate_marks_unverified(self):
        p = self.ws / "x.txt"
        llm = ScriptedLLM([("tool", ("fs_write", self.a("fs_write", path=str(p), content="1"))),
                           ("text", "done!"), ("text", "done!"), ("text", "done!")])
        self.app.llm = llm
        r = self.app.agent.run("write x.txt")
        self.assertEqual(r["status"], "unverified")
        self.assertFalse(r["verified"])
        nudges = [m for m in llm.seen[-1] if m["role"] == "user" and "Verify" in m["content"]]
        self.assertEqual(len(nudges), 2)

    def test_stop_then_resume(self):
        p = self.ws / "r.txt"

        def stop_step():
            self.app.stop.trigger("test stop")
            return ("tool", ("fs_read", self.a("fs_read", path=str(p))))
        self.app.llm = ScriptedLLM([("tool", ("fs_write", self.a("fs_write", path=str(p), content="ok"))), stop_step])
        r = self.app.agent.run("make r.txt")
        self.assertEqual(r["status"], "stopped")
        self.app.stop.reset()
        self.app.llm.steps = [("tool", ("fs_read", self.a("fs_read", path=str(p)))), ("tool", ("task_done", {"summary": "ok"}))]
        r2 = self.app.agent.resume(r["task_id"], wait=True)
        self.assertEqual(r2["status"], "completed", r2["message"])
        self.assertTrue(r2["verified"])
        self.assertEqual(self.app.agent.get(r["task_id"])["status"], "completed")

    def test_submit_async_events(self):
        self.app.llm = None
        seq = self.app.events.last_seq
        tid = self.app.agent.submit("/run echo async-ok")
        deadline, final = time.time() + 30, None
        while time.time() < deadline and final is None:
            for ev in self.app.events.since(seq, timeout=1):
                seq = ev["seq"]
                if ev["type"] == "task_status" and ev["task_id"] == tid and ev["status"] not in ("queued", "running"):
                    final = ev
        self.assertIsNotNone(final)
        self.assertEqual(final["status"], "completed")
        msgs = [e for e in self.app.events.since(0) if e["type"] == "assistant_message" and e["task_id"] == tid]
        self.assertIn("async-ok", msgs[-1]["text"])


class DeniedTests(Base):
    approve = False

    def test_denial_is_reported_not_executed(self):
        marker = self.ws / "should_not_exist.txt"
        cmd = f"python3 -c \"open(r'{marker}','w').write('x')\""
        self.app.llm = ScriptedLLM([("tool", ("run_command", self.a("run_command", command=cmd))), ("text", "I could not run it.")])
        r = self.app.agent.run("run something")
        self.assertEqual(r["report"]["counts"]["denied"], 1)
        self.assertFalse(marker.exists())
        tool_msgs = [m for m in self.app.llm.seen[-1] if m["role"] == "tool"]
        self.assertIn("denied", tool_msgs[0]["content"])


class OfflineTests(Base):
    def setUp(self):
        super().setUp()
        self.app.llm = None            # no model at all -> offline rule-based control

    def test_arabic_create_file(self):
        r = self.app.agent.run("أنشئ ملف notes.txt فيه مرحبا")
        self.assertEqual((self.ws / "notes.txt").read_text(encoding="utf-8"), "مرحبا")
        self.assertEqual(r["status"], "completed", r["message"])
        self.assertTrue(r["verified"])
        self.assertEqual([s["tool"] for s in r["report"]["steps"]], ["fs_write", "fs_read"])

    def test_gulf_dialect_and_english(self):
        self.app.agent.run("سوي لي ملف تقرير.md فيه # عنوان")
        self.assertEqual((self.ws / "تقرير.md").read_text(encoding="utf-8"), "# عنوان")
        r = self.app.agent.run("create folder demo")
        self.assertTrue((self.ws / "demo").is_dir(), r["message"])
        r = self.app.agent.run("run command echo wonba-ok")
        self.assertIn("wonba-ok", r["message"])
        r = self.app.agent.run("اعرض محتويات المجلد .")
        self.assertEqual(r["status"], "completed")
        self.assertIn("demo", r["message"])                    # real listing of the workspace
        r = self.app.agent.run("ما رأيك في الطقس؟")
        self.assertEqual(r["status"], "needs_model")

    def test_intent_parser_shapes(self):
        self.assertEqual(parse("افتح notepad", self.app).tool, "app_launch")
        self.assertEqual(parse("افتح www.example.com", self.app).tool, "open_url")
        self.assertEqual(parse("ابن لي موقع لمطعم", self.app).tool, "website_build")
        self.assertEqual(parse("احذف الملف a.txt", self.app).tool, "fs_delete")
        self.assertEqual(parse("ابحث عن ملف report", self.app).args["query"], "report")
        it = parse("اكتب ملف a.txt على سطح المكتب فيه hi", self.app)
        self.assertTrue(it.args["path"].replace("\\", "/").endswith("Desktop/a.txt"))

    def test_direct_commands(self):
        ag = self.app.agent
        ag.direct("/write a.txt hello\\nworld")
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "hello\nworld")
        self.assertIn("hello", ag.direct("/cat a.txt")["message"])
        self.assertIn("direct-ok", ag.direct("/run echo direct-ok")["message"])
        self.assertEqual(ag.direct("/undo")["status"], "completed")
        self.assertFalse((self.ws / "a.txt").exists())          # creation undone (moved to WONBA trash)
        self.assertIn("/run", ag.direct("/help")["message"])
        ag.direct("/offline on"); self.assertTrue(self.app.offline)
        ag.direct("/offline off"); self.assertFalse(self.app.offline)
        self.assertEqual(ag.direct("/nope")["status"], "failed")
        tasks = ag.tasks()
        self.assertTrue(all(t["status"] for t in tasks))
        self.assertTrue(self.app.audit.verify()["ok"])


if __name__ == "__main__":
    unittest.main()
