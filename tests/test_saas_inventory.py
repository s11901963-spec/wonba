"""Inventory sync (device -> SaaS -> owner) and the new user pages, on a real in-process SaaS server."""
import json
import shutil
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from helpers import make_app, cleanup
from wonba.saas.server import serve
from wonba.device.agent import DeviceAgent, Http, build_inventory, load_identity, pair

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
SECRET = "sk-TESTSECRET0123456789abcdef"


class Web:
    def __init__(self, base, login):
        self.base, self.sid, self.csrf = base, login["token"], login["csrf"]

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-CSRF": self.csrf,
                                              "Cookie": f"wonba_sid={self.sid}; wonba_csrf={self.csrf}"})
        try:
            with OPENER.open(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")


class InventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="wonba-saas-inv-"))
        cls.saas, cls.srv = serve(cls.tmp / "saas", port=0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        a = cls.saas.auth
        a.register("alice@example.com", "alice-pass-1", "Alice")
        a.register("bob@example.com", "bob-pass-12", "Bob")
        cls.alice = Web(cls.base, a.login("alice@example.com", "alice-pass-1", "127.0.0.1"))
        cls.bob = Web(cls.base, a.login("bob@example.com", "bob-pass-12", "127.0.0.1"))
        cls.engine = make_app(approve=False)
        st, r = cls.alice.call("POST", "/api/devices/pair-code", {})
        info = pair(cls.base, r["code"], "inv-pc", cls.engine.data_dir)
        cls.did = info["device_id"]
        cls.ident = load_identity(cls.engine.data_dir)
        cls.http = Http(cls.ident["server"], cls.ident["token"])

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cleanup(cls.engine)
        cls.saas.store.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- payload builder
    def test_payload_has_real_data_and_no_secrets(self):
        m = self.engine.models
        m.add("cloudtest", "openai", model="gpt-x", key_env="OPENAI_API_KEY")
        m.set_key("cloudtest", SECRET)
        inv = build_inventory(self.engine)
        text = json.dumps(inv)
        self.assertNotIn(SECRET, text)
        self.assertNotIn("OPENAI_API_KEY", text)
        self.assertNotIn("base_url", text)
        self.assertTrue(inv["engine"] and inv["os"])
        self.assertEqual(len(inv["skills"]), len(self.engine.skills.list()))
        self.assertTrue(inv["skills"], "built-in skills are expected")
        row = next(x for x in inv["models"] if x["id"] == "cloudtest")
        self.assertFalse(row["local"])
        self.assertTrue(row["key_set"])
        self.assertEqual(set(row), {"id", "kind", "local", "tier", "default", "enabled", "key_set"})

    # ---------------------------------------------------------------- server
    def test_push_read_isolation_and_limits(self):
        st, code = self.bob.call("POST", "/api/devices/pair-code", {})
        fresh = Http(self.base).call("POST", "/api/device/pair", {"code": code["code"], "name": "fresh", "os": "x"})
        st, r = self.bob.call("GET", f"/api/inventory?device={fresh['device_id']}")
        self.assertEqual(st, 200)
        self.assertIsNone(r["inventory"])                 # paired but nothing pushed yet: no invented data
        inv = build_inventory(self.engine)
        inv["extra_secret"] = SECRET                      # unknown top-level keys must not be stored
        res = self.http.call("POST", "/api/devices/inventory", inv)
        self.assertTrue(res["stored"])
        st, r = self.alice.call("GET", f"/api/inventory?device={self.did}")
        self.assertEqual(st, 200)
        self.assertEqual(r["inventory"]["os"], inv["os"])
        self.assertEqual([s["name"] for s in r["inventory"]["skills"]], [s["name"] for s in inv["skills"]])
        self.assertNotIn(SECRET, json.dumps(r))
        self.assertEqual(r["device"]["id"], self.did)
        st, r = self.bob.call("GET", f"/api/inventory?device={self.did}")       # someone else's device
        self.assertEqual(st, 404)
        st, r = self.alice.call("GET", "/api/inventory?device=dev_nope")
        self.assertEqual(st, 404)
        st, r = self.alice.call("GET", "/api/inventory")
        self.assertEqual(st, 400)
        big = {"engine": "x", "os": "y", "skills": [{"name": "n", "description": "d" * 1000}] * 400}
        with self.assertRaises(Exception) as cm:
            self.http.call("POST", "/api/devices/inventory", big)
        self.assertEqual(getattr(cm.exception, "status", None), 413)
        st, r = self.alice.call("GET", f"/api/inventory?device={self.did}")       # previous snapshot untouched
        self.assertEqual(r["inventory"]["os"], inv["os"])

    def test_device_auth_required(self):
        req = urllib.request.Request(self.base + "/api/devices/inventory", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            OPENER.open(req, timeout=10)
        self.assertEqual(cm.exception.code, 401)

    def test_agent_pushes_inventory(self):
        agent = DeviceAgent(self.engine, self.ident["server"], self.ident["token"], poll_wait=1)
        try:
            self.assertTrue(agent.push_inventory())
        finally:
            agent.halt.set()
            self.engine.events.unsubscribe(agent._on_event)
        st, r = self.alice.call("GET", f"/api/inventory?device={self.did}")
        self.assertTrue(r["updated"])
        self.assertTrue(any(m["id"] == "wonba-server" and m["local"] is False for m in r["inventory"]["models"]))

    # ---------------------------------------------------------------- pages
    def test_pages_served(self):
        for page in ("projects", "skills", "models", "settings"):
            for path in (f"/{page}", f"/{page}.html", f"/{page}.js"):
                with OPENER.open(self.base + path, timeout=10) as r:
                    self.assertEqual(r.status, 200, path)
                    body = r.read().decode("utf-8")
                    self.assertTrue(body.strip(), path)
        with OPENER.open(self.base + "/i18n.js", timeout=10) as r:
            self.assertEqual(r.status, 200)
        for page in ("workspace", "devices", "billing", "admin", "account", "index"):
            with OPENER.open(self.base + f"/{page}", timeout=10) as r:
                self.assertIn("/i18n.js", r.read().decode("utf-8"), page)


if __name__ == "__main__":
    unittest.main()
