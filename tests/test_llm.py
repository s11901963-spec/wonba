"""LLM client tests.

* Parser/unit tests: pure functions.
* LocalOpenAITests: a tiny stdlib HTTP server returning OpenAI-format payloads (labelled test server) - proves the
  Bearer key (OnDevice LLM on iPad) and streamed tool-call delta assembly.
* LlamaServerProtocolTests: the REAL llama.cpp `llama-server` (built from the user's upload) serving a tiny
  RANDOM-WEIGHT GGUF made by scripts/make_test_gguf.py. This proves transport/protocol only, not model quality.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import helpers  # noqa: F401  (sys.path)
from wonba.llm.client import (LLMClient, LLMError, is_loopback, parse_text_tool_calls, split_think, to_text_mode)

ROOT = Path(__file__).resolve().parent.parent
WORK = Path(__file__).resolve().parents[2]
LLAMA = Path(os.environ.get("WONBA_LLAMA_SERVER", WORK / "build/llama/bin/llama-server"))
VOCAB = Path(os.environ.get("WONBA_TEST_VOCAB", WORK / "refs/master/llama.cpp-master/models/ggml-vocab-gpt-2.gguf"))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class ParserTests(unittest.TestCase):
    NAMES = ["fs_write", "run_command"]

    def test_hermes_and_function_and_bare(self):
        t = 'ok <tool_call>{"name": "fs_write", "arguments": {"path": "a.txt", "content": "x"}}</tool_call> bye'
        calls, rest = parse_text_tool_calls(t, self.NAMES)
        self.assertEqual((calls[0].name, calls[0].arguments["path"]), ("fs_write", "a.txt"))
        self.assertNotIn("tool_call", rest)
        calls, _ = parse_text_tool_calls('<function=run_command>{"command": "dir"}</function>', self.NAMES)
        self.assertEqual(calls[0].arguments, {"command": "dir"})
        calls, _ = parse_text_tool_calls('```json\n{"tool": "run_command", "parameters": {"command": "ls"}}\n```', self.NAMES)
        self.assertEqual(calls[0].name, "run_command")
        calls, _ = parse_text_tool_calls('{"name": "rm_everything", "arguments": {}}', self.NAMES)
        self.assertEqual(calls, [])                           # unknown tool names are ignored
        calls, _ = parse_text_tool_calls('{"name":"fs_write","arguments":"{\\"path\\":\\"b\\"}"}', self.NAMES)
        self.assertEqual(calls[0].arguments, {"path": "b"})   # stringified arguments

    def test_think_and_text_mode(self):
        self.assertEqual(split_think("<think>plan</think>Answer"), ("Answer", "plan"))
        self.assertEqual(split_think("<think>unfinished")[0], "")
        msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "u"},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function",
                 "function": {"name": "fs_write", "arguments": "{\"path\": \"a\"}"}}]},
                {"role": "tool", "tool_call_id": "1", "name": "fs_write", "content": "{\"ok\": true}"}]
        tools = [{"type": "function", "function": {"name": "fs_write", "description": "d",
                                                    "parameters": {"properties": {"path": {"type": "string"}}, "required": ["path"]}}}]
        out = to_text_mode(msgs, tools)
        self.assertIn("<tool_call>", out[0]["content"])
        self.assertIn("<tool_call>", out[2]["content"])
        self.assertEqual(out[3]["role"], "user")

    def test_urls(self):
        c = LLMClient("http://127.0.0.1:11434/v1/")
        self.assertEqual((c.root, c.v1), ("http://127.0.0.1:11434", "http://127.0.0.1:11434/v1"))
        c = LLMClient("http://localhost:8080")
        self.assertEqual(c.v1, "http://localhost:8080/v1")
        self.assertTrue(is_loopback("http://[::1]:1/")); self.assertFalse(is_loopback("https://example.com"))

    def test_unreachable_is_clean_error(self):
        c = LLMClient(f"http://127.0.0.1:{free_port()}/v1", model="m")
        self.assertFalse(c.health()["ok"])
        with self.assertRaises(LLMError):
            c.chat([{"role": "user", "content": "hi"}])


class _Handler(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        _Handler.seen.append(self.headers.get("Authorization"))
        if self.headers.get("Authorization") != "Bearer secret-key":
            self.send_response(401); self.end_headers(); return
        body = json.dumps({"object": "list", "data": [{"id": "ondevice-model"}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        _Handler.seen.append(self.headers.get("Authorization"))
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        chunks = [{"choices": [{"index": 0, "delta": {"content": "<think>x</think>Ok "}}]},
                  {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "call_1", "function":
                                                                       {"name": "fs_write", "arguments": "{\"path\": \"a"}}]}}]},
                  {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": ".txt\"}"}}]},
                                "finish_reason": "tool_calls"}]}]
        assert req["stream"] is True and req["tools"][0]["function"]["name"] == "fs_write"
        for c in chunks:
            self.wfile.write(b"data: " + json.dumps(c).encode() + b"\n\n")
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")


class LocalOpenAITests(unittest.TestCase):
    """Labelled local test server speaking the OpenAI wire format (stands in for OnDevice LLM's API shape)."""

    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_bearer_and_stream_tool_call_assembly(self):
        c = LLMClient(self.url, model="", api_key="secret-key")
        h = c.health(refresh=True)
        self.assertTrue(h["ok"], h)
        self.assertEqual(h["model"], "ondevice-model")
        deltas = []
        tools = [{"type": "function", "function": {"name": "fs_write", "description": "",
                                                    "parameters": {"type": "object", "properties": {}}}}]
        r = c.chat([{"role": "user", "content": "x"}], tools=tools, stream=True, on_delta=deltas.append)
        self.assertEqual(r.tool_calls[0].name, "fs_write")
        self.assertEqual(r.tool_calls[0].arguments, {"path": "a.txt"})
        self.assertEqual((r.content, r.reasoning), ("Ok", "x"))
        self.assertTrue(all(s == "Bearer secret-key" for s in _Handler.seen))


@unittest.skipUnless(LLAMA.exists() and VOCAB.exists(), "llama-server binary or vocab not available")
class LlamaServerProtocolTests(unittest.TestCase):
    """REAL llama-server + random-weight model: protocol/transport only (the text is meaningless by design)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="wonba-llama-"))
        gguf_path = cls.tmp / "random.gguf"
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_test_gguf.py"), str(VOCAB), str(gguf_path)],
                       check=True, capture_output=True)
        cls.port = free_port()
        cls.log = open(cls.tmp / "server.log", "wb")
        cls.proc = subprocess.Popen([str(LLAMA), "-m", str(gguf_path), "--host", "127.0.0.1", "--port", str(cls.port),
                                     "--jinja", "-c", "1024", "-np", "1"], stdout=cls.log, stderr=subprocess.STDOUT)
        cls.client = LLMClient(f"http://127.0.0.1:{cls.port}/v1", max_tokens=24, timeout=120)
        for _ in range(120):
            if cls.client.health(refresh=True)["ok"]:
                break
            time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(10)
        cls.log.close()

    def test_health_models_provider(self):
        h = self.client.health(refresh=True)
        self.assertTrue(h["ok"], h)
        self.assertEqual(h["provider"], "llama.cpp")
        self.assertTrue(h["models"])
        self.assertIn("completion", self.client.capabilities())

    def test_chat_and_stream(self):
        msgs = [{"role": "user", "content": "hello"}]
        r = self.client.chat(msgs)
        self.assertIsInstance(r.content, str)
        self.assertIn(r.finish_reason, ("length", "stop"))
        deltas = []
        s = self.client.chat(msgs, stream=True, on_delta=deltas.append)
        self.assertTrue(deltas)
        self.assertEqual("".join(deltas).strip(), s.content)     # streamed pieces == assembled message

    def test_json_schema_constrained_output(self):
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}, "c": {"enum": ["red", "green"]}},
                  "required": ["ok", "c"], "additionalProperties": False}
        r = self.client.chat([{"role": "user", "content": "x"}], json_schema=schema, max_tokens=64)
        data = json.loads(r.content)
        self.assertIsInstance(data["ok"], bool)
        self.assertIn(data["c"], ("red", "green"))


if __name__ == "__main__":
    unittest.main()
