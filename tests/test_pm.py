"""Project Execution Engine tests: offline, no model, real orchestrator + real files."""
import json
import sqlite3
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402

from wonba.agent.pm import STAGES, ProjectEngine, heuristic_split  # noqa: E402
from wonba.app import App  # noqa: E402


class PMTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, offline=True)
        self.pm = ProjectEngine(self.app)
        self.pm.register_tools(self.app.tools)

    def tearDown(self):
        cleanup(self.app)

    def stage_names(self, task_id, outcome=None):
        return [e["stage"] for e in self.pm.events(self.pm._task(task_id)["project_id"], task_id)
                if e["stage"] in STAGES and e["outcome"] in (("done", "skipped", "failed") if not outcome else (outcome,))]

    # ---- planning
    def test_heuristic_arabic_and_english(self):
        self.assertEqual(heuristic_split("1. أنشئ مجلد a\n2. أنشئ ملف b.txt\n3. اقرأ الملف b.txt"),
                         ["أنشئ مجلد a", "أنشئ ملف b.txt", "اقرأ الملف b.txt"])
        self.assertEqual(heuristic_split("أنشئ ملف a.txt ثم اقرأ الملف a.txt"), ["أنشئ ملف a.txt", "اقرأ الملف a.txt"])
        self.assertEqual(heuristic_split("create file a.txt then read file a.txt"),
                         ["create file a.txt", "read file a.txt"])
        self.assertEqual(heuristic_split("- one\n- two"), ["one", "two"])
        self.assertEqual(heuristic_split("افتح الملف a، وأنشئ ملف b"), ["افتح الملف a", "أنشئ ملف b"])
        self.assertEqual(heuristic_split("create folder x"), ["create folder x"])

    def test_dependency_order_and_scheduling(self):
        r = self.pm.new_project("1. first\n2. second\n3. third", "ord")
        ts = r["tasks"]
        self.assertEqual([t["title"] for t in ts], ["first", "second", "third"])
        self.assertEqual(ts[1]["depends_on"], [ts[0]["id"]])
        self.assertEqual(ts[2]["depends_on"], [ts[1]["id"]])
        self.assertGreater(ts[0]["priority"], ts[1]["priority"])
        self.assertEqual(self.pm.next_task(r["project_id"])["id"], ts[0]["id"])
        # a lower-priority task whose dependencies are done wins over a blocked high-priority one
        extra = self.pm.add_task(r["project_id"], "free", priority=1)
        self.assertEqual(self.pm.next_task(r["project_id"])["id"], ts[0]["id"])
        self.pm.update_task(ts[0]["id"], priority=0)
        self.assertEqual(self.pm.next_task(r["project_id"])["id"], extra["id"])

    # ---- execution with the real orchestrator
    def test_run_creates_real_file_and_persists_stages(self):
        r = self.pm.new_project("create file pm_note.txt with hello pm", "filejob")
        tid = r["tasks"][0]["id"]
        out = self.pm.run_project(r["project_id"])
        self.assertEqual(out["status"], "done", out)
        f = self.app.workspace / "pm_note.txt"
        self.assertTrue(f.is_file())
        self.assertIn("hello pm", f.read_text(encoding="utf-8"))
        t = self.pm._task(tid)
        self.assertEqual(t["status"], "DONE")
        self.assertEqual(t["attempts"], 1)
        self.assertEqual(t["result"]["done_stages"], STAGES)
        self.assertTrue(t["result"]["exec"]["verified"])
        done = self.stage_names(tid)
        self.assertEqual(done, STAGES)
        evs = {e["stage"]: e for e in self.pm.events(r["project_id"], tid) if e["outcome"] in ("done", "skipped", "failed")}
        self.assertEqual(evs["PLAN"]["outcome"], "skipped")
        self.assertEqual(evs["FIX"]["outcome"], "skipped")
        self.assertIn("الاختبارات ناجحة", evs["FIX"]["message"])
        self.assertTrue(Path(t["result"]["saved_to"]).is_file())
        # report
        rep = json.loads(json.dumps(self.pm.report(r["project_id"])))
        text = Path(rep["path"]).read_text(encoding="utf-8")
        self.assertEqual(rep["path"], str(Path(r["workspace"]) / "REPORT.md"))
        self.assertIn("filejob", text)
        self.assertIn("[DONE]", text)
        self.assertEqual(rep["counts"], {"DONE": 1})
        self.assertTrue(rep["tasks"][0]["evidence"])
        for s in rep["tasks"][0]["stages"]:
            self.assertIn(s["message"], text)

    def test_failure_retries_then_failed_and_report_matches(self):
        r = self.pm.new_project("/cat definitely_missing_file.txt", "failjob")
        tid = r["tasks"][0]["id"]
        out = self.pm.run_project(r["project_id"])
        self.assertEqual(out["status"], "failed")
        t = self.pm._task(tid)
        self.assertEqual(t["status"], "FAILED")
        self.assertEqual(t["attempts"], 3)
        self.assertTrue(t["last_error"])
        fixes = [e for e in self.pm.events(r["project_id"], tid) if e["stage"] == "FIX"]
        self.assertEqual([e["outcome"] for e in fixes].count("done"), 2)       # two retries scheduled
        self.assertGreaterEqual([e["outcome"] for e in fixes].count("failed"), 1)  # then gave up
        text = Path(out["report_path"]).read_text(encoding="utf-8")
        self.assertIn("[FAILED]", text)
        self.assertIn(t["last_error"], text)

    def test_max_attempts_setting_and_unmapped_request_blocks(self):
        self.app.settings.set("pm.max_attempts", 2)
        r = self.pm.new_project("/cat missing2.txt")
        self.pm.run_project(r["project_id"])
        self.assertEqual(self.pm._task(r["tasks"][0]["id"])["attempts"], 2)
        # no model + request the offline parser cannot understand -> BLOCKED (no pointless retries), nothing invented
        r2 = self.pm.new_project("write me a poem about the sea")
        out = self.pm.run_project(r2["project_id"])
        t = self.pm._task(r2["tasks"][0]["id"])
        self.assertEqual((t["status"], t["attempts"]), ("BLOCKED", 1))
        self.assertEqual(out["status"], "blocked")

    def test_failed_dependency_stops_dependents(self):
        r = self.pm.new_project("1. /cat nope_a.txt\n2. create file never.txt with x")
        out = self.pm.run_project(r["project_id"])
        self.assertEqual(out["status"], "failed")
        self.assertFalse((self.app.workspace / "never.txt").exists())
        self.assertEqual(self.pm._task(r["tasks"][1]["id"])["status"], "PENDING")

    # ---- crash / resume / stuck
    def test_crash_interrupted_and_resume(self):
        r = self.pm.new_project("create file after_crash.txt with back", "crash")
        pid, tid = r["project_id"], r["tasks"][0]["id"]
        t = self.pm._task(tid)
        # simulate a process dying in the middle of EXECUTE: first stages done and persisted
        done = STAGES[:STAGES.index("EXECUTE")]
        t["result"].update(done_stages=done, stages={s: {"outcome": "done"} for s in done})
        self.pm._save_task(t, status="RUNNING", stage=done[-1], started=time.time())
        data_dir, ws = self.app.data_dir, self.app.workspace
        self.app.db.close()
        app2 = App(data_dir=data_dir, workspace=ws, offline=True)
        app2.approvals.interactive = lambda req: (True, "once")
        try:
            pm2 = getattr(app2, "pm", None)          # the engine is a registered module: App already ran its startup recovery
            if pm2 is None:
                pm2 = ProjectEngine(app2)
                pm2.register_tools(app2.tools)
            self.assertEqual(pm2.interrupted, [tid])
            t2 = pm2._task(tid)
            self.assertEqual(t2["status"], "INTERRUPTED")
            self.assertEqual(t2["stage"], "PREPARE_ENVIRONMENT")
            res = pm2.resume(pid)
            self.assertEqual(res["resumed"], [tid])
            self.assertEqual(res["status"], "done")
            self.assertIn("back", (ws / "after_crash.txt").read_text(encoding="utf-8"))
            # earlier stages were NOT redone after the resume
            starts = [e["stage"] for e in pm2.events(pid, tid) if e["outcome"] == "done"]
            self.assertEqual(starts.count("UNDERSTAND"), 0)
            self.assertEqual(starts.count("EXECUTE"), 1)
            kinds = [e["outcome"] for e in pm2.events(pid, tid)]
            self.assertIn("interrupted", kinds)
            self.assertIn("resumed", kinds)
            # the tool path works too
            out = app2.executor.execute("pm_status", {"project_id": pid}, __import__("wonba.agent.tools", fromlist=["x"]).ToolContext(app2))
            self.assertTrue(out.ok)
            self.assertEqual(out.data["status"], "done")
        finally:
            app2.close()
            self.app = type("X", (), {"_tmp": self.app._tmp, "close": lambda s: None})()

    def test_stuck_detection(self):
        r = self.pm.new_project("create file s.txt")
        tid, pid = r["tasks"][0]["id"], r["project_id"]
        t = self.pm._task(tid)
        self.pm._save_task(t, status="RUNNING", stage="EXECUTE")
        self.assertEqual(self.pm.check_stuck(), [])                     # fresh heartbeat
        self.app.db.execute("UPDATE pm_tasks SET heartbeat_at=? WHERE id=?", (time.time() - 16 * 60, tid))
        stuck = self.pm.check_stuck(pid)
        self.assertEqual([s["task_id"] for s in stuck], [tid])
        self.assertEqual(self.pm._task(tid)["status"], "STUCK")
        self.assertEqual(self.pm.check_stuck(), [])
        # custom threshold
        self.pm._save_task(self.pm._task(tid), status="RUNNING")
        self.app.db.execute("UPDATE pm_tasks SET heartbeat_at=? WHERE id=?", (time.time() - 120, tid))
        self.app.settings.set("pm.stuck_minutes", 1)
        self.assertEqual(len(self.pm.check_stuck()), 1)
        # a stuck task can be resumed
        self.assertEqual(self.pm.resume(pid)["status"], "done")

    # ---- tools
    def test_tools_registered_with_categories(self):
        names = ["pm_new_project", "pm_status", "pm_run", "pm_resume", "pm_add_task", "pm_update_task",
                 "pm_check_stuck", "pm_report"]
        for n in names:
            self.assertIsNotNone(self.app.tools.get(n), n)
        self.assertEqual(self.app.tools.get("pm_status").categories, ("read",))
        for n in names:
            if n != "pm_status":
                self.assertEqual(self.app.tools.get(n).categories, ("write",), n)

    def test_tool_flow_and_summary(self):
        from wonba.agent.tools import ToolContext
        ex = lambda n, a: self.app.executor.execute(n, a, ToolContext(self.app))  # noqa: E731
        o = ex("pm_new_project", {"goal": "create folder pmdir ثم create file pmdir/x.txt with hi", "name": "toolflow"})
        self.assertTrue(o.ok, o.error)
        pid = o.data["project_id"]
        self.assertEqual(len(o.data["tasks"]), 2)
        o = ex("pm_run", {"project_id": pid, "all": False})
        self.assertTrue(o.ok and o.data["ran"], o.error)
        self.assertEqual(self.pm.summary(pid)["counts"], {"DONE": 1, "PENDING": 1})
        o = ex("pm_run", {"project_id": pid})
        self.assertEqual(o.data["status"], "done")
        s = self.pm.summary(pid)
        self.assertEqual(s["progress"], 1.0)
        self.assertTrue((self.app.workspace / "pmdir" / "x.txt").is_file())
        o = ex("pm_report", {"project_id": pid})
        self.assertTrue(Path(o.data["path"]).is_file())
        self.assertFalse(ex("pm_status", {"project_id": "nope"}).ok)

    def test_update_task_retry(self):
        r = self.pm.new_project("/cat gone.txt")
        self.pm.run_project(r["project_id"])
        tid = r["tasks"][0]["id"]
        self.assertEqual(self.pm._task(tid)["status"], "FAILED")
        self.pm.update_task(tid, detail="create file gone.txt with now here", status="PENDING")
        self.assertEqual(self.pm.run_project(r["project_id"])["status"], "done")
        self.assertTrue((self.app.workspace / "gone.txt").is_file())


if __name__ == "__main__":
    unittest.main()
