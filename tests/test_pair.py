"""Quick link: the site asks, the user approves in the app, the token is handed over once, nobody else can ask."""
import json
import time
import unittest
import urllib.request
import urllib.error

from helpers import make_app, cleanup
from wonba.ui import server as srv
from wonba.ui.server import UIServer

SITE = "https://s11901963-spec.github.io"


class PairTests(unittest.TestCase):
    def setUp(self):
        srv.PAIRS.clear()
        self.app = make_app(approve=False)
        self.app.approvals.interactive = None
        self.ui = UIServer(self.app, "127.0.0.1", 0).start()

    def tearDown(self):
        self.ui.stop()
        cleanup(self.app)

    def call(self, method, path, origin=SITE, body=None):
        req = urllib.request.Request(self.ui.base + path, data=(json.dumps(body or {}).encode() if method == "POST" else None), method=method,
                                     headers={"Content-Type": "application/json", **({"Origin": origin} if origin else {})})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def wait_pending(self):
        for _ in range(60):
            p = self.app.approvals.pending()
            if p:
                return p[0]
            time.sleep(0.1)
        self.fail("no approval reached the app")

    def test_approved_once_and_token_delivered_once(self):
        st, j = self.call("POST", "/api/pair/request")
        self.assertEqual(st, 200)
        self.assertRegex(j["code"], r"^\d{4}$")
        self.assertEqual(self.call("GET", "/api/pair/status?id=" + j["id"])[1]["status"], "pending")
        req = self.wait_pending()
        self.assertIn(j["code"], req.summary if hasattr(req, "summary") else req["summary"])
        self.assertFalse(self.call("GET", "/api/pair/status?id=" + j["id"])[1].get("token"))
        rid = req.id if hasattr(req, "id") else req["id"]
        self.app.approvals.decide(rid, True, "once")
        for _ in range(40):
            s = self.call("GET", "/api/pair/status?id=" + j["id"])[1]
            if s["status"] == "approved":
                break
            time.sleep(0.1)
        self.assertEqual(s["token"], self.ui.token)
        self.assertFalse(self.call("GET", "/api/pair/status?id=" + j["id"])[1].get("token"))      # once only

    def test_denied_gives_no_token(self):
        st, j = self.call("POST", "/api/pair/request")
        req = self.wait_pending()
        self.app.approvals.decide(req.id if hasattr(req, "id") else req["id"], False, "once")
        for _ in range(40):
            s = self.call("GET", "/api/pair/status?id=" + j["id"])[1]
            if s["status"] != "pending":
                break
            time.sleep(0.1)
        self.assertEqual(s["status"], "denied")
        self.assertNotIn("token", s)

    def test_other_origins_and_no_origin_refused(self):
        self.assertEqual(self.call("POST", "/api/pair/request", origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/pair/request", origin=None)[0], 403)
        self.assertEqual(self.call("GET", "/api/pair/ping", origin="https://evil.example")[0], 403)

    def test_one_request_at_a_time(self):
        self.assertEqual(self.call("POST", "/api/pair/request")[0], 200)
        st, j = self.call("POST", "/api/pair/request")
        self.assertNotEqual(st, 200)


if __name__ == "__main__":
    unittest.main()
