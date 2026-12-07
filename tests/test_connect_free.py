import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests.test_setup import cleanup, make_app
from wonba.llm import providers as P


class Stub(BaseHTTPRequestHandler):
    ok = True

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if not Stub.ok:
            self.send_response(402)
            self.end_headers()
            self.wfile.write(b'{"error":"payment required"}')
            return
        body = json.dumps({"model": "openai-fast", "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "تم"}}],
                           "usage": {"prompt_tokens": 3, "completion_tokens": 1}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


class ConnectFreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.old = P.PRESETS["pollinations"]["base_url"]
        P.PRESETS["pollinations"]["base_url"] = f"http://127.0.0.1:{cls.srv.server_address[1]}/openai"

    @classmethod
    def tearDownClass(cls):
        P.PRESETS["pollinations"]["base_url"] = cls.old
        cls.srv.shutdown()

    def setUp(self):
        self.app = make_app(approve=True)
        self.m = self.app.models

    def tearDown(self):
        cleanup(self.app)

    def test_links_all_five_levels_only_after_a_real_answer(self):
        Stub.ok = True
        r = self.m.connect_free()
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(r["linked"]), 5)
        have = self.m.level_map()
        self.assertEqual(sorted(have), ["fast", "light", "max", "medium", "strong"])

    def test_nothing_is_linked_when_the_service_refuses(self):
        Stub.ok = False
        r = self.m.connect_free()
        self.assertFalse(r["ok"])
        self.assertNotIn("pollinations", self.m._cfg()["items"])
        self.assertFalse([k for k in self.m._cfg()["items"] if k.startswith("pollinations")])


if __name__ == "__main__":
    unittest.main()
