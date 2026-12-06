import json
import os
import threading
import time
import unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.core.risk import analyze_command, assess_path, rule_examples
from wonba.core.redact import redact
from wonba.agent.tools import Tool


class RiskTests(unittest.TestCase):
    def test_rule_examples(self):
        for ex, cat in rule_examples():
            self.assertIn(cat, analyze_command(ex).categories, ex)

    def test_reads_are_read(self):
        for c in ["Get-ChildItem C:\\Users", "dir", "git status", "node --version", "ls -la | grep x", "Get-Process | Sort-Object CPU"]:
            self.assertEqual(analyze_command(c).categories, {"read"}, c)

    def test_categories(self):
        cases = {
            "Remove-Item -Recurse C:\\data": "delete", "del /s /q x.txt": "delete", "rm -rf build": "delete",
            "winget install Git.Git": "install", "npm install": "install_project", "npm i -g typescript": "install",
            "git push": "publish", "git clone https://github.com/a/b": "download", "taskkill /im notepad.exe /f": "process_control",
            "Stop-Service Spooler": "service_control", "cmdkey /list": "credential", "type C:\\Users\\u\\.ssh\\id_rsa": "credential",
            "R`e`m`o`v`e-Item x": "obfuscated", "python app.py": "execute", "curl -d @data.json https://x.io": "network_send",
            "pip install requests": "install", "taskkill /im lsass.exe /f": "destructive",
            "powershell -Command \"Remove-Item C:\\x\"": "delete", "echo hi > C:\\Windows\\x.txt": "privileged",
        }
        for cmd, cat in cases.items():
            self.assertIn(cat, analyze_command(cmd).categories, cmd)

    def test_encoded_command_decoded(self):
        import base64
        enc = base64.b64encode("Remove-Item C:\\important".encode("utf-16-le")).decode()
        cats = analyze_command(f"powershell -EncodedCommand {enc}").categories
        self.assertIn("obfuscated", cats)
        self.assertIn("delete", cats)

    def test_paths(self):
        ws = "/tmp/wsx"
        self.assertEqual(assess_path("/tmp/wsx/a.txt", "write", ws).categories, {"write"})
        self.assertIn("write_outside", assess_path("/tmp/other.txt", "write", ws).categories)
        self.assertIn("destructive", assess_path("/", "delete", ws).categories)
        self.assertIn("credential", assess_path(os.path.expanduser("~/.aws/credentials"), "read", ws).categories)
        self.assertIn("wonba_state", assess_path("/tmp/d/audit/a.jsonl", "write", ws, data_dir="/tmp/d").categories)

    def test_redact(self):
        txt, n = redact("token=ghp_" + "a" * 36 + " password: hunter2xx AKIAABCDEFGHIJKLMNOP")
        self.assertNotIn("hunter2xx", txt)
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", txt)
        self.assertGreaterEqual(n, 3)


class CoreAppTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, modules=[])

    def tearDown(self):
        cleanup(self.app)

    def test_audit_chain_and_tamper(self):
        a = self.app.audit
        for i in range(5):
            a.record("t", i=i, secret_token="abc123456")
        self.assertTrue(a.verify()["ok"])
        lines = a.path.read_text(encoding="utf-8").splitlines()
        self.assertNotIn("abc123456", lines[-1])
        rec = json.loads(lines[2]); rec["i"] = 99
        lines[2] = json.dumps(rec)
        a.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertFalse(a.verify()["ok"])

    def test_approval_policy_and_grants(self):
        from wonba.core.risk import Assessment
        ap = self.app.approvals
        self.assertEqual(ap.evaluate(Assessment({"read"}))[0], "allow")
        self.assertEqual(ap.evaluate(Assessment({"credential"}))[0], "block")
        self.assertEqual(ap.evaluate(Assessment({"delete"}))[0], "ask")
        ap.interactive = lambda req: (True, "task")
        self.assertTrue(ap.request("x", Assessment({"execute"}), "run", task_id="t1").approved)
        self.assertEqual(ap.evaluate(Assessment({"execute"}), "t1")[0], "allow")     # granted for task
        self.assertTrue(ap.request("x", Assessment({"delete"}), "del", task_id="t1").approved)
        self.assertEqual(ap.evaluate(Assessment({"delete"}), "t1")[0], "ask")       # never grantable

    def test_async_ui_decision_and_stop(self):
        from wonba.core.risk import Assessment
        ap = self.app.approvals
        ap.interactive = None
        res = {}
        th = threading.Thread(target=lambda: res.setdefault("d", ap.request("x", Assessment({"install"}), "inst")))
        th.start()
        for _ in range(40):
            if ap.pending():
                break
            time.sleep(0.05)
        rid = ap.pending()[0]["id"]
        ap.decide(rid, False)
        th.join(5)
        self.assertFalse(res["d"].approved)
        th = threading.Thread(target=lambda: res.__setitem__("e", ap.request("x", Assessment({"install"}), "inst")))
        th.start(); time.sleep(0.3)
        self.app.stop.trigger("test")
        th.join(5)
        self.assertEqual(res["e"].mode, "stopped")

    def test_offline_blocks_network(self):
        from wonba.core.risk import Assessment
        self.app.set_offline(True, persist=False)
        self.assertEqual(self.app.approvals.evaluate(Assessment({"download"}))[0], "block")
        self.app.set_offline(False, persist=False)
        self.assertEqual(self.app.approvals.evaluate(Assessment({"download"}))[0], "ask")

    def test_undo_write_and_conflict(self):
        u = self.app.undo
        p = Path(self.app.workspace) / "f.txt"
        p.write_text("v1")
        pre = u.before_write(str(p)); p.write_text("v2"); uid = u.after_write(str(p), pre)
        self.assertTrue(u.undo(uid)["ok"]); self.assertEqual(p.read_text(), "v1")
        pre = u.before_write(str(p)); p.write_text("v3"); uid = u.after_write(str(p), pre)
        p.write_text("user edit")
        self.assertFalse(u.undo(uid)["ok"])            # conflict detected
        q = Path(self.app.workspace) / "g.txt"; q.write_text("x")
        uid = u.quarantine(str(q)); self.assertFalse(q.exists())
        self.assertTrue(u.undo(uid)["ok"]); self.assertTrue(q.exists())

    def test_executor_gates_and_audits(self):
        from wonba.core.risk import Assessment
        calls = []
        self.app.tools.register(Tool("danger", "d", {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]},
                                     lambda a, c: calls.append(a) or {"done": True}, categories=("delete",)))
        from wonba.agent.tools import ToolContext
        ctx = ToolContext(self.app, task_id="t")
        self.app.approvals.interactive = lambda r: (False, "once")
        out = self.app.executor.execute("danger", {"x": 1}, ctx)
        self.assertEqual(out.status, "denied"); self.assertEqual(calls, [])
        self.app.approvals.interactive = lambda r: (True, "once")
        self.assertEqual(self.app.executor.execute("danger", {"x": "2"}, ctx).status, "ok")
        self.assertEqual(self.app.executor.execute("danger", {}, ctx).status, "invalid")
        self.assertTrue(any(r["type"] == "tool_call" for r in self.app.audit.tail(20)))


if __name__ == "__main__":
    unittest.main()
