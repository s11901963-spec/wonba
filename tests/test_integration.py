"""End-to-end integration across all modules (real processes, real files, real HTTP)."""
import json
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from helpers import make_app, cleanup

EXPECTED_TOOLS = {"run_command", "fs_write", "fs_read", "fs_edit", "fs_delete", "process_list", "project_create",
                  "project_test", "github_clone", "tool_check", "memory_search", "system_inventory", "predict_impact",
                  "screen_observe"}


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = make_app(approve=True)
        cls.app.settings.set("llm.base_url", "http://127.0.0.1:9/v1")   # no model: offline fallbacks must work
        if cls.app.llm is not None:
            from wonba.llm.client import LLMClient
            cls.app.llm = LLMClient.from_settings(cls.app.settings)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.app)

    def test_01_all_modules_loaded(self):
        errs = {k: v for k, v in self.app.module_errors.items() if not k.endswith("_trace")}
        self.assertEqual(errs, {}, json.dumps(errs, ensure_ascii=False))
        missing = EXPECTED_TOOLS - set(self.app.tools.names())
        self.assertEqual(missing, set())

    def test_02_offline_natural_language_creates_file(self):
        self.app.set_offline(True, persist=False)
        try:
            self.app.agent.run("أنشئ ملف notes.txt فيه مرحبا")
        finally:
            self.app.set_offline(False, persist=False)
        p = Path(self.app.workspace) / "notes.txt"
        self.assertTrue(p.exists(), "file was not created")
        self.assertIn("مرحبا", p.read_text(encoding="utf-8"))
        self.assertTrue(any(r.get("tool") == "fs_write" for r in self.app.audit.tail(50, "tool_call")))

    def test_03_direct_command_real_output(self):
        res = self.app.agent.direct("/run echo WONBA-مرحبا")
        blob = json.dumps(res, ensure_ascii=False)
        self.assertIn("WONBA-مرحبا", blob)
        hist = self.app.terminal.history(5)
        self.assertTrue(any("WONBA" in (h.get("command") or "") for h in hist))

    def test_04_denied_delete_never_runs(self):
        victim = Path(self.app.workspace) / "keep.txt"
        victim.write_text("data")
        self.app.approvals.interactive = lambda req: (False, "once")
        try:
            from wonba.agent.tools import ToolContext
            out = self.app.executor.execute("run_command", {"command": f"rm -f {victim}"}, ToolContext(self.app, "t-deny"))
        finally:
            self.app.approvals.interactive = lambda req: (True, "once")
        self.assertEqual(out.status, "denied")
        self.assertTrue(victim.exists())

    def test_05_emergency_stop_kills_running_command(self):
        r = self.app.terminal.run("sleep 30", background=True, preapproved=True)
        time.sleep(0.5)
        self.app.stop.trigger("integration-test")
        res = self.app.terminal.wait(r["session_id"], 10)
        self.app.stop.reset()
        self.assertNotEqual(res.get("status"), "running")
        self.assertNotEqual(res.get("exit_code"), 0)

    def test_06_ui_server_auth(self):
        from wonba.ui.server import UIServer
        srv = UIServer(self.app, "127.0.0.1", 0)
        srv.start()
        try:
            url = srv.url
            q = urllib.parse.urlparse(url)
            token = urllib.parse.parse_qs(q.query).get("token", [""])[0]
            base = f"{q.scheme}://{q.netloc}"
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with self.assertRaises(urllib.error.HTTPError):
                opener.open(base + "/api/status", timeout=5)
            req = urllib.request.Request(base + "/api/status", headers={"X-WONBA-Token": token})
            data = json.loads(opener.open(req, timeout=5).read())
            self.assertIn("platform", json.dumps(data))
        finally:
            srv.stop()

    def test_07_audit_chain_valid(self):
        self.assertTrue(self.app.audit.verify()["ok"])


if __name__ == "__main__":
    unittest.main()
