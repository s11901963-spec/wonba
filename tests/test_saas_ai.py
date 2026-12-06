"""Platform AI gateway: the model is linked to YOUR server (owner's provider + key), tiers hide real model names."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from helpers import make_app, cleanup
from wonba.saas.server import serve


class _Upstream(BaseHTTPRequestHandler):
    """Local OpenAI-compatible provider stand-in (wire format only)."""
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.headers.get("Authorization"), body))
        msg = {"role": "assistant", "content": "أهلاً من خادمك"}
        if body.get("tools"):
            msg = {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function",
                   "function": {"name": "fs_write", "arguments": json.dumps({"path": "x.txt", "content": "hi"})}}]}
        out = json.dumps({"id": "u1", "model": body["model"], "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
                          "usage": {"prompt_tokens": 5, "completion_tokens": 4}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)


class AiGatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.up = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream); cls.up.seen = []
        threading.Thread(target=cls.up.serve_forever, daemon=True).start()
        cls.app, cls.srv = serve(tempfile.mkdtemp(), port=0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.app.set_config({"platform_models": {"items": [
            {"id": "g", "kind": "custom", "base_url": f"http://127.0.0.1:{cls.up.server_address[1]}/v1",
             "model": "secret-real-model-name", "tier": "strong", "default": True}]}})
        cls.app.set_secret("model_key_g", "OWNER-KEY")
        u = cls.app.auth.register("d@x.co", "secret123", "D")
        cls.uid = u["id"]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.up.shutdown()

    def _post(self, path, body, auth):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": auth})
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=20)

    def _device_token(self):
        code = self.app.devices.create_pair_code(self.uid)["code"]
        return self.app.devices.pair(code, "pc", "linux", "127.0.0.1")["token"]

    def test_gateway_hides_model_and_key(self):
        tok = self._device_token()
        r = json.loads(self._post("/api/ai/v1/chat/completions", {"model": "wonba-strong",
                                  "messages": [{"role": "user", "content": "hi"}]}, "Bearer " + tok).read())
        self.assertEqual(r["model"], "wonba-strong")
        self.assertNotIn("secret-real-model-name", json.dumps(r))
        self.assertEqual(r["choices"][0]["message"]["content"], "أهلاً من خادمك")
        self.assertEqual(self.up.seen[-1][0], "Bearer OWNER-KEY")
        with self.assertRaises(urllib.error.HTTPError) as e:
            self._post("/api/ai/v1/chat/completions", {"model": "wonba-strong", "messages": [{"role": "user", "content": "x"}]}, "Bearer nope")
        self.assertEqual(e.exception.code, 401)

    def test_engine_uses_server_model_after_pairing(self):
        from wonba.device.agent import DeviceAgent
        tok = self._device_token()
        eng = make_app(modules=[])
        try:
            DeviceAgent(eng, self.base, tok)
            self.assertEqual(eng.models._cfg()["default"], "wonba-server")
            res = eng.llm.chat([{"role": "user", "content": "اكتب ملف"}], tools=[{"type": "function", "function": {
                "name": "fs_write", "description": "w", "parameters": {"type": "object", "properties": {}}}}], stream=True)
            self.assertEqual(res.tool_calls[0].name, "fs_write")       # streamed through the server gateway
            self.assertEqual(self.up.seen[-1][0], "Bearer OWNER-KEY")   # the PC never holds the provider key
        finally:
            cleanup(eng)


if __name__ == "__main__":
    unittest.main()
