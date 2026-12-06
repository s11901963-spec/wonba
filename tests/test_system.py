import os
import subprocess
import sys
import time
import unittest

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext

CHILD = "import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)']); print(p.pid, flush=True); time.sleep(120)"


class SystemTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, modules=["system"])
        self.ctx = ToolContext(self.app, task_id="ts")

    def tearDown(self):
        cleanup(self.app)

    def run_tool(self, _tool, **args):
        return self.app.executor.execute(_tool, args, self.ctx)

    def test_process_list_contains_self(self):
        out = self.run_tool("process_list", name="python", limit=500, sort="pid")
        self.assertTrue(out.ok, out.error)
        self.assertIn(os.getpid(), [p["pid"] for p in out.data["processes"]])

    def test_kill_tree(self):
        import psutil
        parent = subprocess.Popen([sys.executable, "-c", CHILD], stdout=subprocess.PIPE, text=True)
        child_pid = int(parent.stdout.readline())
        asked = []
        self.app.approvals.interactive = lambda r: (asked.append(r.categories) or True, "once")
        out = self.run_tool("process_kill", pid=parent.pid)
        self.assertTrue(out.ok, out.error)
        self.assertIn("process_control", asked[0])
        parent.wait(10)
        time.sleep(0.2)
        self.assertFalse(psutil.pid_exists(child_pid) and psutil.Process(child_pid).status() != psutil.STATUS_ZOMBIE)
        self.assertIn(child_pid, out.data["killed"])

    def test_critical_refused(self):
        out = self.app.system.process_kill(1)
        self.assertFalse(out["ok"])
        self.assertIn("refused", out["error"])
        self.assertIn("destructive", self.app.tools.get("process_kill").assess({"pid": os.getpid()}, self.ctx).categories)

    def test_system_info_and_services(self):
        info = self.run_tool("system_info").data
        self.assertEqual(info["cpu_count"], os.cpu_count())
        self.assertTrue(self.run_tool("service_list").ok)

    def test_app_launch_linux(self):
        if os.name == "nt":
            self.skipTest("posix launch path")
        out = self.run_tool("app_launch", name="sleep", args=["30"])
        self.assertTrue(out.ok, out.error)
        self.assertEqual(out.risk["categories"], ["execute"])
        pid = out.data["pid"]
        import psutil
        self.assertEqual(psutil.Process(pid).name(), "sleep")
        self.app.system.process_kill(pid)

    def test_open_url_risk(self):
        t = self.app.tools.get("open_url")
        self.assertEqual(t.assess({"url": "http://127.0.0.1:5173/"}, self.ctx).categories, {"read"})
        self.assertEqual(t.assess({"url": "https://example.com"}, self.ctx).categories, {"network"})
        os.environ["BROWSER"] = "true"                                   # harmless real browser command
        try:
            self.assertTrue(self.run_tool("open_url", url="http://127.0.0.1:9/").data["opened"])
        finally:
            del os.environ["BROWSER"]

    @unittest.skipUnless(sys.platform == "win32", "Windows settings")
    def test_windows_setting_undo(self):
        before = self.app.system.setting_get("show_file_extensions")["value"]
        res = self.app.system.setting_set("show_file_extensions", not before)
        self.assertEqual(self.app.system.setting_get("show_file_extensions")["value"], (not before))
        for uid in res["undo_ids"]:
            self.assertTrue(self.app.undo.undo(uid)["ok"])
        self.assertEqual(self.app.system.setting_get("show_file_extensions")["value"], before)
        res = self.app.system.setting_set("env:WONBA_TEST_VAR", "ok")
        self.assertEqual(self.app.system.setting_get("env:WONBA_TEST_VAR")["value"], "ok")
        self.app.undo.undo(res["undo_id"])
        self.assertIsNone(self.app.system.setting_get("env:WONBA_TEST_VAR")["value"])

    @unittest.skipUnless(sys.platform == "win32", "Windows app launch")
    def test_windows_launch_notepad(self):
        out = self.app.system.app_launch("notepad")
        self.assertIn(out["method"], ("path_search", "path", "start_menu", "store_app"))
        time.sleep(1.5)
        import psutil
        procs = [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == "notepad.exe"]
        self.assertTrue(procs)
        for p in procs:
            p.kill()


if __name__ == "__main__":
    unittest.main()
