"""Device pairing + task relay, end to end on localhost: real SaaS server, real engine App as the paired computer,
real shell commands. The only automated 'person' is the test approving/denying through the same web API a browser uses."""
import argparse
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from helpers import make_app, cleanup
from wonba.saas.server import ApiError, serve
from wonba.device.agent import DeviceAgent, Http, DeviceHttpError, load_identity, pair

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
FINAL = {"COMPLETED", "FAILED", "CANCELLED"}


class Web:
    """A signed-in browser: session cookie + CSRF header, exactly like the pages send."""

    def __init__(self, base, login):
        self.base, self.sid, self.csrf = base, login["token"], login["csrf"]

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-CSRF": self.csrf,
                                              "Cookie": f"wonba_sid={self.sid}; wonba_csrf={self.csrf}"})
        try:
            with OPENER.open(req, timeout=40) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body=None):
        return self.call("POST", path, body or {})


class DeviceRelayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="wonba-saas-dev-"))
        cls.saas, cls.srv = serve(cls.tmp / "saas", port=0)
        cls.saas.billing = None                       # billing is exercised separately below
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        a = cls.saas.auth
        a.register("alice@example.com", "alice-pass-1", "Alice")
        a.register("bob@example.com", "bob-pass-12", "Bob")
        cls.alice = Web(cls.base, a.login("alice@example.com", "alice-pass-1", "127.0.0.1"))
        cls.bob = Web(cls.base, a.login("bob@example.com", "bob-pass-12", "127.0.0.1"))
        cls.engine = make_app(approve=False)          # the user's computer (real engine, real terminal)
        st, r = cls.alice.post("/api/devices/pair-code")
        assert st == 200, r
        info = pair(cls.base, r["code"], "test-pc", cls.engine.data_dir)
        cls.device_id = info["device_id"]
        ident = load_identity(cls.engine.data_dir)
        cls.stop = threading.Event()
        cls.agent = DeviceAgent(cls.engine, ident["server"], ident["token"], poll_wait=2)
        cls.thread = threading.Thread(target=cls.agent.run_forever, args=(cls.stop,), daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.stop.set()
        cls.thread.join(15)
        cls.srv.shutdown()
        cleanup(cls.engine)
        cls.saas.store.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- helpers
    def task(self, text, web=None):
        st, r = (web or self.alice).post(f"/api/devices/{self.device_id}/tasks", {"text": text})
        self.assertEqual(st, 200, r)
        return r["task"]["id"]

    def follow(self, tid, until=FINAL, timeout=40, approve=None):
        """Read the live event stream; optionally answer approval requests through the web API."""
        events, after, deadline, status = [], 0, time.time() + timeout, ""
        while time.time() < deadline:
            st, r = self.alice.get(f"/api/devices/tasks/{tid}/events?after={after}&wait=2")
            self.assertEqual(st, 200, r)
            for ev in r["events"]:
                events.append(ev)
                after = ev["id"]
                if ev["type"] == "approval_request" and approve is not None:
                    s2, d = self.alice.post(f"/api/devices/approvals/{ev['data']['approval_id']}", {"approve": approve})
                    self.assertEqual(s2, 200, d)
            status = r["status"]
            if status in until and (status not in FINAL or not r["events"]):
                return status, events
        self.fail(f"task {tid} stuck in {status}; events={[e['type'] for e in events][-15:]}")

    @staticmethod
    def output(events):
        return "".join(e["data"].get("data", "") for e in events if e["type"] == "term_output")

    # ---------------------------------------------------------------- tests
    def test_01_real_command_output_streams_to_web(self):
        tid = self.task("/run echo WONBA_DEVICE_$((6*7))")
        status, events = self.follow(tid)
        self.assertEqual(status, "COMPLETED")
        self.assertIn("WONBA_DEVICE_42", self.output(events))          # computed by the real shell on the device
        starts = [e for e in events if e["type"] == "term_start"]
        self.assertTrue(starts and "$((6*7))" in starts[0]["data"]["command"])
        st, d = self.alice.get(f"/api/devices")
        self.assertTrue(any(x["id"] == self.device_id and x["online"] for x in d["devices"]))

    def test_02_approval_forwarded_and_approved_from_web(self):
        victim = Path(self.engine.workspace) / "victim.txt"
        victim.write_text("x")
        cmd = "/run Remove-Item -Force victim.txt" if sys.platform == "win32" else "/run rm -f victim.txt"
        status, events = self.follow(self.task(cmd), approve=True)
        self.assertEqual(status, "COMPLETED")
        self.assertFalse(victim.exists())
        types = [e["type"] for e in events]
        self.assertIn("approval_request", types)
        res = [e for e in events if e["type"] == "approval_resolved"]
        self.assertEqual(res[0]["data"]["status"], "approved")

    def test_03_denied_from_web_never_runs(self):
        keep = Path(self.engine.workspace) / "keep.txt"
        keep.write_text("data")
        status, _ = self.follow(self.task("/run rm -f keep.txt"), approve=False)
        self.assertEqual(status, "FAILED")
        self.assertTrue(keep.exists())

    def approve_pending(self):
        st, r = self.alice.get("/api/devices/approvals")
        for a in r.get("approvals", []):
            self.alice.post(f"/api/devices/approvals/{a['id']}", {"approve": True})

    def ticks(self, tid, wait=0):
        self.approve_pending()
        return self.output(self.alice.get(f"/api/devices/tasks/{tid}/events?after=0&wait={wait}")[1]["events"]).count("tick")

    def test_04_pause_resume_stop(self):
        tid = self.task('/run for ($i = 1; $i -le 400; $i++) { "tick$i"; Start-Sleep -Milliseconds 50 }' if sys.platform == "win32"
                        else "/run for i in $(seq 1 400); do echo tick$i; sleep 0.05; done")
        deadline = time.time() + 20
        while self.ticks(tid, 1) < 5 and time.time() < deadline:      # really running on the device
            pass
        self.assertGreaterEqual(self.ticks(tid), 5)
        self.assertEqual(self.alice.post(f"/api/devices/tasks/{tid}/control", {"action": "pause"})[0], 200)
        self.follow(tid, until={"PAUSED"}, timeout=10)
        time.sleep(0.6)
        n1 = self.ticks(tid)
        time.sleep(1.5)
        n2 = self.ticks(tid)
        self.assertEqual(n1, n2, "output continued while paused")
        self.alice.post(f"/api/devices/tasks/{tid}/control", {"action": "resume"})
        deadline, n3 = time.time() + 10, n2
        while n3 <= n2 and time.time() < deadline:
            n3 = self.ticks(tid, 1)
        self.assertGreater(n3, n2, "no output after resume")
        self.alice.post(f"/api/devices/tasks/{tid}/control", {"action": "stop"})
        status, _ = self.follow(tid, timeout=20)
        self.assertEqual(status, "CANCELLED")

    def test_05_natural_language_offline_on_device(self):
        status, _ = self.follow(self.task("أنشئ ملف from_device.txt فيه مرحبا من الموقع"))
        self.assertEqual(status, "COMPLETED")
        self.assertIn("مرحبا من الموقع", (Path(self.engine.workspace) / "from_device.txt").read_text(encoding="utf-8"))

    def test_06_users_are_isolated(self):
        st, d = self.bob.get("/api/devices")
        self.assertEqual(d["devices"], [])
        self.assertEqual(self.bob.post(f"/api/devices/{self.device_id}/tasks", {"text": "/run echo hi"})[0], 404)
        tid = self.task("/run echo isolation")
        self.assertEqual(self.bob.get(f"/api/devices/tasks/{tid}/events")[0], 404)
        self.assertEqual(self.bob.post(f"/api/devices/tasks/{tid}/control", {"action": "stop"})[0], 404)
        self.assertEqual(self.bob.post("/api/devices/approvals/apr_0000000000000000", {"approve": True})[0], 404)
        self.follow(tid)

    def test_07_csrf_required_for_web_writes(self):
        st, r = Web(self.base, {"token": self.alice.sid, "csrf": "wrong"}).post(f"/api/devices/{self.device_id}/tasks",
                                                                               {"text": "/run echo x"})
        self.assertEqual(st, 403)                                                   # CSRF enforced

    def test_08_revoked_device_is_rejected(self):
        st, r = self.alice.post("/api/devices/pair-code")
        dd = Path(tempfile.mkdtemp(prefix="wonba-dev2-"))
        info = pair(self.base, r["code"], "second-pc", dd)
        ident = load_identity(dd)
        h = Http(self.base, ident["token"])
        self.assertEqual(h.call("GET", "/api/device/me")["device"]["id"], info["device_id"])
        with self.assertRaises(DeviceHttpError):                                     # one-time code
            pair(self.base, r["code"], "third-pc", dd)
        self.assertEqual(self.alice.post(f"/api/devices/{info['device_id']}/revoke")[0], 200)
        with self.assertRaises(DeviceHttpError) as cm:
            h.call("GET", "/api/device/poll?wait=0")
        self.assertEqual(cm.exception.status, 401)
        eng2 = make_app(modules=["terminal", "agent"])
        try:
            reason = DeviceAgent(eng2, self.base, ident["token"], poll_wait=1).run_forever()
            self.assertEqual(reason, "revoked")
        finally:
            cleanup(eng2)
            shutil.rmtree(dd, ignore_errors=True)
        self.assertEqual(self.alice.post(f"/api/devices/{info['device_id']}/tasks", {"text": "/run echo x"})[0], 409)

    def test_09_bad_pair_code_and_lockout(self):
        for _ in range(10):
            with self.assertRaises(DeviceHttpError):
                pair(self.base, "ZZZZ-ZZZZ", "x", self.tmp / "nope")
        with self.assertRaises(DeviceHttpError) as cm:
            pair(self.base, "ZZZZ-ZZZZ", "x", self.tmp / "nope")
        self.assertEqual(cm.exception.status, 429)

    def test_10_billing_limit_is_checked_before_queueing(self):
        calls = []

        class Billing:                                  # stand-in for builder 3's module: refuses the 2nd task
            def check_and_count(self, uid, kind):
                calls.append((uid, kind))
                if len(calls) > 1:
                    raise ApiError(402, "limit", "وصلت لحد باقتك")
        self.saas.billing = Billing()
        try:
            tid = self.task("/run echo counted")
            st, r = self.alice.post(f"/api/devices/{self.device_id}/tasks", {"text": "/run echo refused"})
            self.assertEqual(st, 402)
            self.assertEqual([c[1] for c in calls], ["task", "task"])
        finally:
            self.saas.billing = None
        self.follow(tid)
        st, d = self.alice.get(f"/api/devices/{self.device_id}/tasks")
        self.assertFalse(any(t["text"] == "/run echo refused" for t in d["tasks"]))

    def test_11_pages_and_cli_status(self):
        for page in ("/devices", "/workspace", "/devices.js", "/workspace.js"):
            with OPENER.open(self.base + page, timeout=10) as r:
                self.assertEqual(r.status, 200)
        from wonba.device.cli import add_parser, cmd_device
        p = argparse.ArgumentParser()
        add_parser(p.add_subparsers(dest="cmd"))
        args = p.parse_args(["device", "status"])
        args.data_dir, args.workspace = str(self.engine.data_dir), str(self.engine.workspace)
        self.assertEqual(cmd_device(args), 0)


if __name__ == "__main__":
    unittest.main()
