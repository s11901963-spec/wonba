"""Google's native Gemini API (AQ. auth keys), OrcaRouter, WONBA site tiers and one-step key linking."""
import json
import re
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from helpers import cleanup, make_app

from wonba.llm import gemini_native as gn
from wonba.llm.client import LLMClient

GKEY, OKEY = "AQ.TEST-google-key-1", "sk-orca-TEST-key-12345"
STATE = {"flash": "gemini-3.6-flash", "seen": [], "orca": []}
TOOLS = [{"type": "function", "function": {"name": "read_file", "description": "read a file",
                                           "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                                                          "required": ["path"]}}}]


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _out(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _google_auth(self):
        if self.headers.get("Authorization"):         # like real AQ. keys: Bearer is refused
            self._out(401, {"error": {"status": "UNAUTHENTICATED", "message": "ACCESS_TOKEN_TYPE_UNSUPPORTED"}})
            return False
        if self.headers.get("x-goog-api-key") != GKEY:
            self._out(400, {"error": {"message": "API key not valid"}})
            return False
        return True

    def do_GET(self):
        if self.path.startswith("/v1beta/models"):
            if self._google_auth():
                names = [STATE["flash"], "gemini-3.1-flash-lite", "gemini-3.1-pro-preview", "text-embedding-004"]
                self._out(200, {"models": [{"name": "models/" + n, "supportedGenerationMethods":
                                            ["embedContent"] if n.startswith("text") else ["generateContent"]}
                                           for n in names]})
            return
        if self.path == "/orca/v1/models":
            ok = self.headers.get("Authorization") == f"Bearer {OKEY}"
            return self._out(200 if ok else 401, {"data": [{"id": "kimi/kimi-k3.1-pro"}, {"id": "deepseek/deepseek-chat"}]})
        self._out(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path.startswith("/orca/v1/chat/completions"):
            if self.headers.get("Authorization") != f"Bearer {OKEY}":
                return self._out(401, {"error": {"message": "invalid api key"}})
            STATE["orca"].append(body.get("model"))
            return self._out(200, {"choices": [{"message": {"role": "assistant", "content": "تم"}, "finish_reason": "stop"}],
                                   "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4}})
        if self.path == "/api/public/wonba-ai":
            return self._out(200, {"model": body.get("model"), "choices": [{"message": {"role": "assistant",
                                                                                        "content": "من الموقع"}}]})
        m = re.match(r"^/v1beta/models/([^:]+):generateContent$", self.path)
        if not m or not self._google_auth():
            return None if m else self._out(404, {})
        model = urllib.parse.unquote(m.group(1))
        if model not in (STATE["flash"], "gemini-3.1-flash-lite", "gemini-3.1-pro-preview"):
            return self._out(404, {"error": {"message": f"{model} is no longer available"}})
        STATE["seen"].append(body)
        roles = [c["role"] for c in body["contents"]]
        if roles[0] != "user" or any(a == b for a, b in zip(roles, roles[1:])):
            return self._out(400, {"error": {"message": "roles must start with user and alternate"}})
        last = body["contents"][-1]["parts"]
        if any("functionResponse" in p for p in last):
            prev = body["contents"][-2]["parts"]
            if not any("functionCall" in p and p.get("thoughtSignature") for p in prev):
                return self._out(400, {"error": {"message": "Function call is missing a thought_signature"}})
            return self._out(200, {"candidates": [{"content": {"parts": [{"text": "قرأت الملف"}]}, "finishReason": "STOP"}]})
        if body.get("tools"):
            return self._out(200, {"candidates": [{"content": {"parts": [
                {"text": "أفكر…", "thought": True},
                {"functionCall": {"name": "read_file", "args": {"path": "a.txt"}}, "thoughtSignature": "sig1"}]}}],
                "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 2, "totalTokenCount": 11}})
        return self._out(200, {"candidates": [{"content": {"parts": [{"text": "تم"}]}, "finishReason": "STOP"}],
                               "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 1, "totalTokenCount": 6}})


class GeminiNativeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def gemini(self, model="gemini-3.6-flash"):
        c = LLMClient(self.base + "/v1beta", model, GKEY, timeout=10)
        c.gemini = True                     # a local fake stands in for generativelanguage.googleapis.com
        return c

    def test_urls(self):
        c = LLMClient("https://generativelanguage.googleapis.com/v1beta/openai")
        self.assertTrue(c.gemini)
        self.assertEqual(c.v1, "https://generativelanguage.googleapis.com/v1beta")
        self.assertEqual(LLMClient("https://api.z.ai/api/paas/v4").v1, "https://api.z.ai/api/paas/v4")
        self.assertEqual(LLMClient("https://api.orcarouter.ai/v1").v1, "https://api.orcarouter.ai/v1")
        self.assertEqual(LLMClient("http://localhost:8080").v1, "http://localhost:8080/v1")
        site = LLMClient("https://wonba.example/api/public/wonba-ai")
        self.assertEqual(site.direct_url, "https://wonba.example/api/public/wonba-ai")
        self.assertEqual([m["id"] for m in site.list_models()], ["wonba-strong", "wonba-medium", "wonba-light"])

    def test_text_with_header_key(self):
        c = self.gemini()
        self.assertNotIn("Authorization", c.headers)
        r = c.chat([{"role": "system", "content": "كن مختصراً"}, {"role": "user", "content": "مرحبا"}])
        self.assertEqual(r.content, "تم")
        self.assertEqual(r.usage["total_tokens"], 6)
        self.assertEqual(STATE["seen"][-1]["systemInstruction"]["parts"][0]["text"], "كن مختصراً")

    def test_tool_round_trip_without_kept_signature(self):
        c = self.gemini()
        r = c.chat([{"role": "user", "content": "اقرأ a.txt"}], tools=TOOLS)
        self.assertEqual(r.tool_calls[0].name, "read_file")
        self.assertEqual(r.tool_calls[0].arguments, {"path": "a.txt"})
        self.assertEqual(r.content, "")                       # the thought text is never shown
        history = [{"role": "user", "content": "اقرأ a.txt"},
                   {"role": "assistant", "content": "", "tool_calls": [r.tool_calls[0].to_openai()]},
                   {"role": "tool", "tool_call_id": r.tool_calls[0].id, "content": "hello"}]
        r2 = c.chat(history, tools=TOOLS)
        self.assertEqual(r2.content, "قرأت الملف")
        sent = json.dumps(STATE["seen"][-1]["contents"])
        self.assertIn(gn.SKIP_SIGNATURE, sent)
        self.assertIn('"functionResponse": {"name": "read_file"', sent)

    def test_retired_model_is_replaced(self):
        STATE["flash"] = "gemini-3.8-flash"
        try:
            c = self.gemini("gemini-3.6-flash")
            self.assertEqual(c.chat([{"role": "user", "content": "مرحبا"}]).content, "تم")
            self.assertEqual(c.model, "gemini-3.8-flash")
        finally:
            STATE["flash"] = "gemini-3.6-flash"

    def test_list_models_and_pick(self):
        names = [m["id"] for m in self.gemini().list_models()]
        self.assertIn("gemini-3.1-flash-lite", names)
        self.assertNotIn("text-embedding-004", names)
        self.assertEqual(gn.pick_model("light", names), "gemini-3.1-flash-lite")
        self.assertEqual(gn.pick_model("medium", ["gemini-3.6-flash", "gemini-flash-latest"]), "gemini-flash-latest")
        self.assertEqual(gn.pick_model("medium", ["gemini-3.8-flash-preview", "gemini-3.8-flash", "gemini-3.6-flash"]),
                         "gemini-3.8-flash")

    def test_request_alternates_and_never_starts_with_model(self):
        req = gn.to_request([{"role": "assistant", "content": "hi"}, {"role": "user", "content": "a"},
                             {"role": "user", "content": "b"}], temperature=0.2, max_tokens=50)
        self.assertEqual([c["role"] for c in req["contents"]], ["user", "model", "user"])
        self.assertEqual(req["generationConfig"], {"temperature": 0.2, "maxOutputTokens": 50})

    def test_site_tiers_need_no_key(self):
        c = LLMClient(self.base + "/api/public/wonba-ai", "wonba-strong", "", timeout=10)
        self.assertEqual(c.chat([{"role": "user", "content": "مرحبا"}], stream=True).content, "من الموقع")


class ConnectKeysTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.app = make_app(approve=True, modules=[])

    def tearDown(self):
        cleanup(self.app)

    def test_connect_links_tiers_and_keeps_keys_out_of_config(self):
        m = self.app.models
        res = m.connect(OKEY, GKEY)
        self.assertEqual(res["linked"], ["orca-max", "orca-strong", "orca-backup", "google-medium", "google-light", "google-fast"])
        items = m._cfg()["items"]
        self.assertEqual({k: items[k]["tier"] for k in res["linked"]},
                         {"orca-max": "max", "orca-strong": "strong", "orca-backup": "strong", "google-medium": "medium",
                          "google-light": "light", "google-fast": "fast"})
        self.assertEqual([x["id"] for x in m.levels() if x["available"]], ["max", "strong", "medium", "light", "fast"])
        self.assertEqual(items["orca-strong"]["model"], "kimi/kimi-k3.1-pro")
        self.assertEqual(items["orca-strong"]["base_url"], "https://api.orcarouter.ai/v1")
        self.assertEqual(items["google-light"]["key_from"], "google-medium")
        self.assertEqual(m._key("google-light", items["google-light"]), GKEY)
        self.assertEqual(m._cfg().get("default"), "orca-strong")
        config_text = json.dumps(m._cfg())
        self.assertNotIn(GKEY, config_text)
        self.assertNotIn(OKEY, config_text)
        # real round trips through the fakes: the same code path the real hosts get
        m.update("orca-strong", base_url=self.base + "/orca/v1")
        m.update("google-medium", base_url=self.base + "/v1beta", model="gemini-flash-latest")
        m.update("google-light", base_url=self.base + "/v1beta")
        strong = m.ping("orca-strong")
        self.assertTrue(strong["ok"], strong)
        self.assertEqual(STATE["orca"][-1], "kimi/kimi-k3.1-pro")
        medium = m.ping("google-medium")          # alias missing on the fake -> newest flash is picked
        self.assertTrue(medium["ok"], medium)
        self.assertEqual(medium["model"], "gemini-3.6-flash")
        light = m.ping("google-light")
        self.assertTrue(light["ok"], light)

    def test_wrong_key_is_reported_not_hidden(self):
        m = self.app.models
        m.connect("sk-orca-WRONG-0000000", "")
        m.update("orca-strong", base_url=self.base + "/orca/v1")
        r = m.ping("orca-strong")
        self.assertFalse(r["ok"])
        self.assertIn("401", r["error"])


if __name__ == "__main__":
    unittest.main()
