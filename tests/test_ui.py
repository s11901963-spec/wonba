"""UI server tests against a real App and real HTTP. Nothing is mocked except the human (who uses the API)."""
import http.client
import json
import os
import socket
import threading
import time
import unittest

from helpers import make_app, cleanup
from wonba.core.risk import Assessment
from wonba.ui.server import UIServer


def req(port, method, path, body=None, token=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    h = {"Host": f"127.0.0.1:{port}"}
    if token:
        h["X-WONBA-Token"] = token
    if body is not None:
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        return r.status, json.loads(data), dict(r.getheaders())
    except json.JSONDecodeError:
        return r.status, data, dict(r.getheaders())


class SSE:
    """Collects real SSE events from the server in a background thread."""

    def __init__(self, port, token, since=0):
        self.events, self.stop = [], False
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=30)
        self.sock.sendall(f"GET /api/events?since={since}&token={token} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def _run(self):
        buf = b""
        try:
            while not self.stop:
                chunk = self.sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n\n" in buf:
                    block, buf = buf.split(b"\n\n", 1)
                    for line in block.decode("utf-8", "replace").splitlines():
                        if line.startswith("data: "):
                            self.events.append(json.loads(line[6:]))
        except OSError:
            pass

    def wait(self, pred, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            for e in list(self.events):
                if pred(e):
                    return e
            time.sleep(0.05)
        return None

    def close(self):
        self.stop = True
        try:
            self.sock.close()
        except OSError:
            pass


class UIServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = make_app(approve=True)
        cls.app.approvals.interactive = None      # decisions come from the UI API
        cls.ui = UIServer(cls.app, "127.0.0.1", 0).start()
        cls.port, cls.tok = cls.ui.port, cls.ui.token

    @classmethod
    def tearDownClass(cls):
        cls.ui.stop()
        cleanup(cls.app)

    def setUp(self):
        self.app.stop.reset()

    def test_token_required(self):
        self.assertEqual(req(self.port, "GET", "/api/status")[0], 401)
        self.assertEqual(req(self.port, "GET", "/api/status", token="wrong")[0], 401)
        code, data, _ = req(self.port, "GET", "/api/status", token=self.tok)
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(req(self.port, "GET", f"/api/status?token={self.tok}")[0], 200)

    def test_host_header_checked(self):
        code, _, _ = req(self.port, "GET", "/api/status", token=self.tok, headers={"Host": "evil.example:80"})
        self.assertEqual(code, 403)
        code, _, _ = req(self.port, "GET", "/", headers={"Host": "attacker.test"})
        self.assertEqual(code, 403)

    def test_origin_checked_on_post(self):
        code, _, _ = req(self.port, "POST", "/api/resume", {}, token=self.tok, headers={"Origin": "http://evil.example"})
        self.assertEqual(code, 403)
        code, _, _ = req(self.port, "POST", "/api/resume", {}, token=self.tok, headers={"Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual(code, 200)

    def test_static_and_security_headers(self):
        code, body, hdr = req(self.port, "GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"WONBA", body)
        self.assertIn("script-src 'self'", hdr.get("Content-Security-Policy", ""))
        self.assertEqual(hdr.get("X-Frame-Options"), "DENY")
        code, body, _ = req(self.port, "GET", "/static/vendor/xterm.js")
        self.assertEqual(code, 200)
        self.assertGreater(len(body), 100000)
        self.assertEqual(req(self.port, "GET", "/static/../../config.py")[0], 404)

    def test_sse_delivers_real_events(self):
        sse = SSE(self.port, self.tok, self.app.events.last_seq)
        try:
            time.sleep(0.3)
            self.app.events.emit("probe_event", marker="m-123")
            ev = sse.wait(lambda e: e.get("type") == "probe_event")
            self.assertIsNotNone(ev)
            self.assertEqual(ev["marker"], "m-123")
        finally:
            sse.close()

    def test_approval_flow_via_api(self):
        results = {}

        def ask(key, cat):
            results[key] = self.app.approvals.request("tool_x", Assessment({cat}, ["test"]), f"summary {key}", {}, "task-ui")

        for key, decision in (("a", True), ("b", False)):
            th = threading.Thread(target=ask, args=(key, "install"))
            th.start()
            pending = []
            for _ in range(100):
                pending = req(self.port, "GET", "/api/approvals", token=self.tok)[1]["pending"]
                if pending:
                    break
                time.sleep(0.05)
            self.assertEqual(len(pending), 1)
            self.assertFalse(pending[0]["grantable"])          # install is never grantable for a whole task
            code, data, _ = req(self.port, "POST", f"/api/approvals/{pending[0]['id']}", {"approve": decision}, token=self.tok)
            self.assertEqual(code, 200, data)
            th.join(10)
            self.assertEqual(results[key].approved, decision)
        self.assertEqual(req(self.port, "POST", "/api/approvals/nope", {"approve": True}, token=self.tok)[0], 404)
        self.assertEqual(req(self.port, "POST", "/api/approvals/x", {"approve": "yes"}, token=self.tok)[0], 400)

    def test_stop_and_resume(self):
        code, _, _ = req(self.port, "POST", "/api/stop", {}, token=self.tok)
        self.assertEqual(code, 200)
        self.assertTrue(self.app.stop.stopped)
        self.assertTrue(req(self.port, "GET", "/api/status", token=self.tok)[1]["stopped"])
        req(self.port, "POST", "/api/resume", {}, token=self.tok)
        self.assertFalse(self.app.stop.stopped)

    def test_files_and_credential_block(self):
        (self.app.workspace / "hello.txt").write_text("مرحبا WONBA password=abcdef123", encoding="utf-8")
        code, data, _ = req(self.port, "GET", "/api/files", token=self.tok)
        self.assertEqual(code, 200)
        self.assertIn("hello.txt", [e["name"] for e in data["entries"]])
        code, data, _ = req(self.port, "GET", "/api/files/read?path=" + str(self.app.workspace / "hello.txt"), token=self.tok)
        self.assertIn("مرحبا", data["text"])
        self.assertNotIn("abcdef123", data["text"])                 # secrets are redacted
        code, _, _ = req(self.port, "GET", "/api/files/read?path=" + os.path.expanduser("~/.ssh/id_rsa"), token=self.tok)
        self.assertEqual(code, 403)

    def test_audit_undo_config(self):
        self.assertTrue(req(self.port, "GET", "/api/audit/verify", token=self.tok)[1]["ok"])
        self.assertTrue(req(self.port, "GET", "/api/audit?limit=5", token=self.tok)[1]["records"])
        self.assertTrue(req(self.port, "GET", "/api/undo", token=self.tok)[1]["ok"])
        code, data, _ = req(self.port, "POST", "/api/config", {"offline": True, "approval": {"delete": "auto"}}, token=self.tok)
        self.assertTrue(data["offline"])
        self.assertEqual(data["approval"]["delete"], "always")      # mandatory approval cannot be relaxed
        self.assertEqual(data["approval"]["download"], "block")     # offline blocks network
        req(self.port, "POST", "/api/config", {"offline": False}, token=self.tok)
        self.assertFalse(self.app.offline)

    def test_terminal_command_streams_real_output(self):
        if self.app.terminal is None:
            self.skipTest("terminal module not available: " + self.app.module_errors.get("terminal", ""))
        sse = SSE(self.port, self.tok, self.app.events.last_seq)
        try:
            time.sleep(0.2)
            # the shell must evaluate the arithmetic: the output text differs from the command text
            code, data, _ = req(self.port, "POST", "/api/terminal/run", {"command": "echo WONBA_$((6*7))"}, token=self.tok)
            self.assertEqual(code, 200, data)
            out = sse.wait(lambda e: e.get("type") == "term_output" and "WONBA_42" in e.get("data", ""))
            self.assertIsNotNone(out, "real output did not arrive")
            ex = sse.wait(lambda e: e.get("type") == "term_exit" and e.get("session_id") == out["session_id"])
            self.assertEqual(ex["exit_code"], 0)
            hist = req(self.port, "GET", "/api/commands", token=self.tok)[1]["commands"]
            self.assertTrue(any("WONBA_$((6*7))" in (c.get("command") or "") for c in hist))
            full = req(self.port, "GET", f"/api/terminal/{out['session_id']}/output?offset=0", token=self.tok)[1]
            self.assertIn("WONBA_42", full.get("data", ""))
        finally:
            sse.close()

    def test_risky_command_waits_for_ui_approval_and_stop_kills(self):
        if self.app.terminal is None:
            self.skipTest("terminal module not available")
        sse = SSE(self.port, self.tok, self.app.events.last_seq)
        try:
            req(self.port, "POST", "/api/terminal/run", {"command": "python3 -c \"import time; print('PY_STARTED', flush=True); time.sleep(60)\""}, token=self.tok)
            ap = sse.wait(lambda e: e.get("type") == "approval_request")
            self.assertIsNotNone(ap)
            self.assertIn("execute", ap["request"]["categories"])
            req(self.port, "POST", f"/api/approvals/{ap['request']['id']}", {"approve": True}, token=self.tok)
            st = sse.wait(lambda e: e.get("type") == "term_output" and "PY_STARTED" in e.get("data", ""))
            self.assertIsNotNone(st)
            req(self.port, "POST", "/api/stop", {}, token=self.tok)
            ex = sse.wait(lambda e: e.get("type") == "term_exit" and e.get("session_id") == st["session_id"], 20)
            self.assertIsNotNone(ex, "emergency stop did not end the process")
            self.assertNotEqual(ex.get("exit_code"), 0)
        finally:
            sse.close()
            self.app.stop.reset()

    def test_direct_chat_command(self):
        if self.app.agent is None:
            self.skipTest("orchestrator not available: " + self.app.module_errors.get("agent", ""))
        if self.app.terminal is None:
            self.skipTest("terminal not available")
        sse = SSE(self.port, self.tok, self.app.events.last_seq)
        try:
            code, data, _ = req(self.port, "POST", "/api/chat", {"message": "/run echo CHAT_$((5*5))"}, token=self.tok)
            self.assertEqual(code, 200, data)
            self.assertEqual(data["mode"], "direct")
            self.assertIsNotNone(sse.wait(lambda e: e.get("type") == "user_message"))
            out = sse.wait(lambda e: e.get("type") == "term_output" and "CHAT_25" in e.get("data", ""), 40)
            self.assertIsNotNone(out, "direct /run did not produce real output")
            self.assertIsNotNone(sse.wait(lambda e: e.get("type") == "direct_result", 40))
        finally:
            sse.close()


class EndpointCoverageTests(unittest.TestCase):
    def test_every_endpoint_answers_without_server_error(self):
        app = make_app(approve=True)
        ui = UIServer(app, "127.0.0.1", 0).start()
        try:
            calls = [("GET", "/api/skills", None), ("GET", "/api/projects", None), ("GET", "/api/twin/inventory", None),
                     ("GET", "/api/twin/health", None), ("POST", "/api/twin/snapshot", {}), ("GET", "/api/tasks", None),
                     ("GET", "/api/models", None), ("GET", "/api/doctor?llm=0", None), ("GET", "/api/tools", None),
                     ("GET", "/api/terminal/sessions", None), ("GET", "/api/files/changes", None),
                     ("POST", "/api/skills", {"name": "ui-skill", "description": "اختبار"}), ("GET", "/api/skills/ui-skill", None),
                     ("POST", "/api/skills/ui-skill/disable", {}), ("POST", "/api/skills/ui-skill/enable", {})]
            for m, path, body in calls:
                code, data, _ = req(ui.port, m, path, body, token=ui.token)
                self.assertIn(code, (200, 503), f"{m} {path}: {data}")
                if code == 503:
                    continue
                self.assertTrue(data.get("ok"), f"{m} {path}: {data}")
        finally:
            ui.stop()
            cleanup(app)


class MissingModuleTests(unittest.TestCase):
    def test_503_when_module_missing(self):
        app = make_app(modules=[])
        ui = UIServer(app, "127.0.0.1", 0).start()
        try:
            for path in ("/api/terminal/sessions", "/api/skills", "/api/projects", "/api/twin/inventory"):
                code, data, _ = req(ui.port, "GET", path, token=ui.token)
                self.assertEqual(code, 503, path)
                self.assertIn("not available", data["error"])
            code, data, _ = req(ui.port, "POST", "/api/chat", {"message": "hi"}, token=ui.token)
            self.assertEqual(code, 503)
        finally:
            ui.stop()
            cleanup(app)


if __name__ == "__main__":
    unittest.main()
