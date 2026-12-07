"""First run of the desktop app: connect to the WONBA server (the website's API) or get the free local model.
A real HTTP server plays the WONBA server: /health, /api/levels, /api/chat and the published server.json."""
import json
import sys
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402

SEEN = []


class FakeWonbaServer(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._json(200, {"ok": True, "service": "wonba-api"})
        if self.path == "/api/levels":
            return self._json(200, {"default": "medium", "levels": [
                {"id": t, "available": t != "fast", "weight": 1} for t in ("max", "strong", "medium", "light", "fast")]})
        if self.path == "/server.json":
            return self._json(200, {"api": f"http://127.0.0.1:{self.server.server_address[1]}"})
        return self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        SEEN.append(d)
        if self.path != "/api/chat":
            return self._json(404, {})
        return self._json(200, {"id": "x", "object": "chat.completion", "created": 1, "usage": {},
                                "choices": [{"index": 0, "finish_reason": "stop",
                                             "message": {"role": "assistant", "content": f"تم ({d.get('model')})"}}]})


class SetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeWonbaServer)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.app = make_app(approve=True)
        self.app.settings.set("cloud.discovery", [self.base + "/missing.json", self.base + "/server.json"])
        self.m = self.app.models

    def tearDown(self):
        cleanup(self.app)

    def test_discover_and_connect_like_the_website(self):
        self.assertFalse(self.m.cloud_status()["connected"])
        self.assertEqual(self.m.discover_cloud(), self.base)                     # first address fails, second answers
        r = self.m.connect_cloud()
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["available"], ["max", "strong", "medium", "light"])
        self.assertTrue(self.m.cloud_status()["connected"])
        self.assertEqual(self.app.settings.get("cloud.server"), self.base)
        items = self.m._cfg()["items"]
        self.assertEqual({k: items[k]["tier"] for k in items if k.startswith("wonba-")},
                         {"wonba-max": "max", "wonba-strong": "strong", "wonba-medium": "medium",
                          "wonba-light": "light", "wonba-fast": "fast"})
        self.assertFalse(any(items[k]["paid"] for k in items if k.startswith("wonba-")))
        self.assertEqual(self.m._cfg()["default"], "wonba-medium")
        # the app's model is now the server: a real round trip through /api/chat with the level's name
        self.assertTrue(self.app.llm.available)
        res = self.app.llm.chat([{"role": "user", "content": "مرحبا"}])
        self.assertEqual(res.content, "تم (wonba-medium)")
        cl = self.m.client("chat", level="max")
        self.assertEqual(cl.chat([{"role": "user", "content": "x"}]).content, "تم (wonba-max)")
        self.assertNotIn("api_key", json.dumps(self.m._cfg()))

    def test_offline_or_missing_server_is_reported_not_faked(self):
        self.app.settings.set("cloud.discovery", [self.base + "/missing.json"])
        self.assertEqual(self.m.discover_cloud(), "")
        r = self.m.connect_cloud()
        self.assertFalse(r["ok"])
        self.assertFalse(self.m.cloud_status()["connected"])
        r = self.m.connect_cloud("http://127.0.0.1:9")                          # nothing listens there
        self.assertFalse(r["ok"])
        self.assertIn("WONBA", r["error"])

    def test_setup_routes(self):
        from wonba.ui import server as ui
        h = type("H", (), {"app": self.app})()
        ui._CLOUD.update(tried=0.0, trying=False)
        st = ui._setup_status(h, {}, {})
        self.assertFalse(st["ready"])
        self.assertIn(st["local"]["recommended"], st["local"]["catalog"])
        for _ in range(50):                                     # first visit: the app looks for the server by itself
            if not ui._CLOUD["trying"]:
                break
            time.sleep(0.1)
        st = ui._setup_status(h, {}, {})
        self.assertTrue(st["cloud"]["connected"], st)
        self.assertTrue(st["ready"], st)
        with self.assertRaises(ValueError):
            ui._setup_keys(h, {}, {"orcarouter": "x"})
        with self.assertRaises(ValueError):
            ui._setup_cloud(h, {}, {"server": "javascript:alert(1)"})

    def test_local_model_job_makes_it_the_apps_model(self):
        from wonba.ui import server as ui
        emb = self.m.embedded
        calls = []
        emb.runtime_binary = lambda: None
        emb.install_runtime = lambda *a, **k: calls.append("runtime") or {"ok": True}
        emb.installed = lambda: {}
        emb.install_model = lambda tier, *a, **k: calls.append("model:" + tier) or {"ok": True}
        emb.ensure_running = lambda tier="": calls.append("start:" + tier) or "http://127.0.0.1:1/v1"
        self.m.register_embedded = lambda: calls.append("register") or self.m._cfg()["items"].setdefault("embedded", {}) is not None
        cfg = self.m._cfg()
        cfg["items"]["embedded"] = {"kind": "embedded", "base_url": "http://127.0.0.1:1/v1", "model": "", "enabled": True}
        self.m._save(cfg)
        ui._SETUP.update(state="running", step="runtime", error="", tier="fast")
        ui._setup_local_job(self.app, ["fast"])
        self.assertEqual(ui._SETUP["state"], "done", ui._SETUP)
        self.assertEqual(calls, ["runtime", "model:fast", "register", "start:fast"])
        self.assertEqual(self.m._cfg()["default"], "embedded")
        emb.install_model = lambda tier, *a, **k: {"ok": False, "error": "رفض المستخدم التحميل"}
        ui._SETUP.update(state="running", step="runtime", error="", tier="fast")
        ui._setup_local_job(self.app, ["fast"])
        self.assertEqual((ui._SETUP["state"], ui._SETUP["error"]), ("failed", "رفض المستخدم التحميل"))
        ui._SETUP.update(state="idle", step="", error="", tier="")


if __name__ == "__main__":
    unittest.main()
