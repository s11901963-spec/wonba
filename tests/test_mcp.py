"""MCP client + IntegrationManager against a real tiny MCP server (stdio subprocess and local Streamable HTTP)."""
import json
import os
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext
from wonba.integrations.manager import IntegrationManager
from wonba.integrations.mcp import (HttpClient, McpError, McpRpcError, McpTimeout, StdioClient, PROTOCOL_VERSION)

SERVER_LOGIC = textwrap.dedent('''
    import json, os, sys, time
    ALLOW_EXIT = False
    TOOLS = [
        {"name": "echo", "description": "Echo text back",
         "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
        {"name": "add", "description": "Add two numbers",
         "inputSchema": {"type": "object", "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                         "required": ["a", "b"]},
         "annotations": {"readOnlyHint": True}},
        {"name": "fail", "description": "Always reports isError", "inputSchema": {"type": "object", "properties": {}}},
        {"name": "crash", "description": "Kills the server", "inputSchema": {"type": "object", "properties": {}}},
        {"name": "sleep", "description": "Sleeps",
         "inputSchema": {"type": "object", "properties": {"seconds": {"type": "number"}}}},
        {"name": "getenv", "description": "Read an env var of the server process",
         "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
         "annotations": {"readOnlyHint": True}},
    ]
    PAGE = 2

    def handle(msg, log):
        m, p = msg.get("method"), msg.get("params") or {}
        log({"method": m, "params": p})
        if "id" not in msg or m is None:
            return None
        rid = msg["id"]
        ok = lambda r: {"jsonrpc": "2.0", "id": rid, "result": r}
        err = lambda c, t: {"jsonrpc": "2.0", "id": rid, "error": {"code": c, "message": t}}
        if m == "initialize":
            return ok({"protocolVersion": "2025-06-18", "capabilities": {"tools": {"listChanged": False}},
                       "serverInfo": {"name": "tiny", "version": "0.1"}, "instructions": "tiny test server"})
        if m == "ping":
            return ok({})
        if m == "tools/list":
            start = int(p.get("cursor") or 0)
            page = TOOLS[start:start + PAGE]
            r = {"tools": page}
            if start + PAGE < len(TOOLS):
                r["nextCursor"] = str(start + PAGE)
            return ok(r)
        if m == "tools/call":
            name, a = p.get("name"), p.get("arguments") or {}
            if name == "echo":
                return ok({"content": [{"type": "text", "text": a["text"]}]})
            if name == "add":
                s = a["a"] + a["b"]
                return ok({"content": [{"type": "text", "text": str(s)}], "structuredContent": {"sum": s}})
            if name == "fail":
                return ok({"content": [{"type": "text", "text": "boom"}], "isError": True})
            if name == "getenv":
                return ok({"content": [{"type": "text", "text": json.dumps(os.environ.get(a["name"]))}]})
            if name == "sleep":
                time.sleep(float(a.get("seconds", 1)))
                return ok({"content": [{"type": "text", "text": "slept"}]})
            if name == "crash":
                if ALLOW_EXIT:
                    sys.stderr.write("fatal: tiny server crashing on purpose\\n"); sys.stderr.flush()
                    os._exit(3)
                return err(-32000, "crash not allowed here")
            return err(-32602, "Unknown tool: " + str(name))
        return err(-32601, "Method not found: " + str(m))
''')

STDIO_MAIN = textwrap.dedent('''
    ALLOW_EXIT = True
    path = os.environ.get("MCP_TEST_LOG")
    def log(entry):
        if path:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\\n")
    sys.stderr.write("tiny server started\\n"); sys.stderr.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        r = handle(json.loads(line), log)
        if r is not None:
            sys.stdout.write(json.dumps(r, ensure_ascii=False) + "\\n"); sys.stdout.flush()
''')

_ns: dict = {}
exec(SERVER_LOGIC, _ns)           # same request logic, used in-process by the HTTP server


class _HttpHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/json", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self):
        self.server.deleted.append(self.headers.get("Mcp-Session-Id"))
        self._send(200)

    def do_POST(self):
        srv = self.server
        msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        srv.requests.append({"headers": {k.lower(): v for k, v in self.headers.items()}, "msg": msg})
        if srv.require_auth and self.headers.get("Authorization") != srv.require_auth:
            return self._send(401, b'{"error":"unauthorized"}')
        if msg.get("method") != "initialize" and self.headers.get("Mcp-Session-Id") != "sess-123":
            return self._send(404, b"no session")
        if "method" not in msg:                                  # a response from the client (to our ping)
            srv.client_replies.append(msg)
            return self._send(202)
        resp = _ns["handle"](msg, lambda e: srv.log.append(e))
        if resp is None:
            return self._send(202)
        hdr = {"Mcp-Session-Id": "sess-123"} if msg["method"] == "initialize" else {}
        if srv.sse and msg["method"] == "tools/call":
            ping = {"jsonrpc": "2.0", "id": 900, "method": "ping"}
            note = {"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info", "data": "x"}}
            body = (f"event: message\ndata: {json.dumps(note)}\n\n"
                    f"data: {json.dumps(ping)}\n\n"
                    f"event: message\ndata: {json.dumps(resp, ensure_ascii=False)}\n\n").encode("utf-8")
            return self._send(200, body, "text/event-stream", hdr)
        self._send(200, json.dumps(resp, ensure_ascii=False).encode("utf-8"), "application/json", hdr)


def start_http_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _HttpHandler)
    srv.requests, srv.log, srv.deleted, srv.client_replies = [], [], [], []
    srv.sse, srv.require_auth = False, ""
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def read_log(path):
    p = Path(path)
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


class StdioBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mcp-srv-"))
        self.script = self.tmp / "tiny_server.py"
        self.script.write_text(SERVER_LOGIC + STDIO_MAIN, encoding="utf-8")
        self.log = self.tmp / "log.jsonl"
        self._saved = {k: os.environ.get(k) for k in ("MCP_TEST_LOG", "MCP_TEST_SECRET", "NOT_PASSED_VAR")}
        os.environ["MCP_TEST_LOG"] = str(self.log)
        os.environ["MCP_TEST_SECRET"] = "s3cr3t-value"
        os.environ["NOT_PASSED_VAR"] = "leak"

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def env(self):
        e = {k: os.environ[k] for k in ("PATH", "MCP_TEST_LOG") if k in os.environ}
        return e


class McpStdioClientTests(StdioBase):
    def make(self, **kw):
        return StdioClient(sys.executable, [str(self.script)], env=self.env(), name="tiny", timeout=10, **kw)

    def test_handshake_ping_and_stderr(self):
        c = self.make().connect()
        try:
            self.assertEqual(c.protocol_version, "2025-06-18")      # the server's version is accepted
            self.assertEqual(c.server_info["name"], "tiny")
            self.assertEqual(c.instructions, "tiny test server")
            self.assertTrue(c.ping())
            methods = [e["method"] for e in read_log(self.log)]
            self.assertEqual(methods[:2], ["initialize", "notifications/initialized"])
            init = read_log(self.log)[0]["params"]
            self.assertEqual(init["protocolVersion"], PROTOCOL_VERSION)
            self.assertEqual(init["clientInfo"]["name"], "wonba")
            deadline = time.time() + 3
            while "tiny server started" not in c.stderr_tail and time.time() < deadline:
                time.sleep(0.05)
            self.assertIn("tiny server started", c.stderr_tail)     # stderr is collected separately
        finally:
            c.close()
        self.assertFalse(c.alive)
        self.assertIsNotNone(c.proc.poll())                          # clean shutdown: process is gone

    def test_unsupported_protocol_version_rejected(self):
        bad = self.tmp / "bad.py"
        bad.write_text("import sys, json\nfor l in sys.stdin:\n    m=json.loads(l)\n    print(json.dumps({'jsonrpc':'2.0','id':m['id'],"
                       "'result':{'protocolVersion':'1999-01-01','capabilities':{},'serverInfo':{}}}), flush=True)\n", encoding="utf-8")
        c = StdioClient(sys.executable, [str(bad)], env=self.env(), name="bad", timeout=5)
        with self.assertRaises(McpError) as cm:
            c.connect()
        self.assertIn("unsupported protocol version", str(cm.exception))

    def test_pagination_and_calls(self):
        c = self.make().connect()
        try:
            tools = c.list_tools()
            self.assertEqual([t["name"] for t in tools], ["echo", "add", "fail", "crash", "sleep", "getenv"])
            lists = [e for e in read_log(self.log) if e["method"] == "tools/list"]
            self.assertEqual(len(lists), 3)                          # 6 tools, page size 2
            self.assertEqual([e["params"].get("cursor") for e in lists], [None, "2", "4"])
            r = c.call_tool("echo", {"text": "مرحبا بالعالم"})
            self.assertEqual(r["content"][0]["text"], "مرحبا بالعالم")
            r = c.call_tool("add", {"a": 2, "b": 3.5})
            self.assertEqual(r["structuredContent"], {"sum": 5.5})
            self.assertTrue(c.call_tool("fail")["isError"])
            with self.assertRaises(McpRpcError) as cm:
                c.call_tool("nope")
            self.assertEqual(cm.exception.code, -32602)
            with self.assertRaises(McpRpcError):
                c._request("does/not/exist", None, 5)
        finally:
            c.close()

    def test_timeout_then_cancel_notification(self):
        c = self.make().connect()
        try:
            with self.assertRaises(McpTimeout):
                c.call_tool("sleep", {"seconds": 1.5}, timeout=0.4)
            deadline = time.time() + 5
            while time.time() < deadline and not any(e["method"] == "notifications/cancelled" for e in read_log(self.log)):
                time.sleep(0.1)
            self.assertTrue(any(e["method"] == "notifications/cancelled" for e in read_log(self.log)))
        finally:
            c.close()

    def test_server_crash(self):
        c = self.make().connect()
        try:
            with self.assertRaises(McpError) as cm:
                c.call_tool("crash")
            msg = str(cm.exception)
            self.assertIn("exited", msg)
            self.assertIn("code 3", msg)
            self.assertIn("crashing on purpose", msg)               # stderr tail is surfaced
            self.assertFalse(c.alive)
            t0 = time.time()
            with self.assertRaises(McpError):
                c.ping()
            self.assertLess(time.time() - t0, 2)                     # fails fast, no hang
        finally:
            c.close()

    def test_bad_command(self):
        with self.assertRaises(McpError) as cm:
            StdioClient("/no/such/binary-xyz", [], name="x").connect()
        self.assertIn("cannot start", str(cm.exception))


class McpHttpClientTests(unittest.TestCase):
    def setUp(self):
        self.srv = start_http_server()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/mcp"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_json_path_session_and_pagination(self):
        c = HttpClient(self.url, name="h", timeout=10).connect()
        self.assertEqual(c.session_id, "sess-123")
        self.assertEqual(c.protocol_version, "2025-06-18")
        tools = c.list_tools()
        self.assertEqual(len(tools), 6)
        reqs = self.srv.requests
        self.assertEqual(reqs[0]["msg"]["method"], "initialize")
        self.assertEqual(reqs[0]["headers"]["accept"], "application/json, text/event-stream")
        self.assertNotIn("mcp-session-id", reqs[0]["headers"])
        for r in reqs[1:]:                                           # session + negotiated version on every later call
            self.assertEqual(r["headers"]["mcp-session-id"], "sess-123")
            self.assertEqual(r["headers"]["mcp-protocol-version"], "2025-06-18")
        self.assertEqual([r["msg"]["method"] for r in reqs[:2]], ["initialize", "notifications/initialized"])
        self.assertEqual(len([r for r in reqs if r["msg"].get("method") == "tools/list"]), 3)
        self.assertEqual(c.call_tool("echo", {"text": "مرحبا"})["content"][0]["text"], "مرحبا")
        self.assertTrue(c.call_tool("fail")["isError"])
        with self.assertRaises(McpRpcError):
            c.call_tool("nope")
        c.close()
        self.assertEqual(self.srv.deleted, ["sess-123"])

    def test_sse_response_with_server_ping(self):
        self.srv.sse = True
        c = HttpClient(self.url, name="h", timeout=10).connect()
        r = c.call_tool("add", {"a": 1, "b": 2})
        self.assertEqual(r["structuredContent"], {"sum": 3})
        self.assertEqual(self.srv.client_replies[0]["id"], 900)      # we answered the server's ping request
        self.assertEqual(self.srv.client_replies[0]["result"], {})
        c.close()

    def test_http_errors(self):
        self.srv.require_auth = "Bearer abc"
        with self.assertRaises(McpError) as cm:
            HttpClient(self.url, name="h", timeout=5).connect()
        self.assertIn("401", str(cm.exception))
        c = HttpClient(self.url, {"Authorization": "Bearer abc"}, name="h", timeout=5).connect()
        c.session_id = "stale"
        with self.assertRaises(McpError) as cm:
            c.ping()
        self.assertIn("session expired", str(cm.exception))
        with self.assertRaises(McpError):
            HttpClient("ftp://x", name="x")
        s = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        port = s.server_address[1]
        s.server_close()
        with self.assertRaises(McpError) as cm:
            HttpClient(f"http://127.0.0.1:{port}/mcp", name="gone", timeout=2).connect()
        self.assertTrue(any(s in str(cm.exception) for s in ("cannot reach", "timeout")), str(cm.exception))


class ManagerBase(StdioBase):
    def setUp(self):
        super().setUp()
        self.asked = []
        self.answer = True

        def approver(req):
            self.asked.append((req.tool, list(req.categories)))
            return self.answer, "once"
        self.app = make_app(approve=approver, modules=["files"])
        self.mgr = IntegrationManager(self.app)
        self.mgr.register_tools(self.app.tools)

    def tearDown(self):
        self.mgr.close()
        cleanup(self.app)
        super().tearDown()

    def run_tool(self, name, args):
        return self.app.executor.execute(name, args, ToolContext(self.app, task_id="m1"))

    def add_stdio(self, name="srv", trusted=False, **extra):
        cfg = {"name": name, "transport": "stdio", "command": sys.executable, "args": [str(self.script)],
               "env_vars": ["MCP_TEST_LOG", "MCP_TEST_SECRET"], "trusted": trusted, **extra}
        out = self.run_tool("mcp_add_server", cfg)
        self.assertTrue(out.ok, out.error)
        return out

    def calls(self, method="tools/call"):
        return [e for e in read_log(self.log) if e["method"] == method]


class IntegrationManagerStdioTests(ManagerBase):
    def test_add_registers_tools_and_asks_system_change(self):
        out = self.add_stdio()
        self.assertEqual(self.asked[0], ("mcp_add_server", ["system_change"]))
        self.assertTrue(out.data["connected"])
        names = [n for n in self.app.tools.names() if n.startswith("mcp__srv__")]
        self.assertEqual(names, ["mcp__srv__add", "mcp__srv__crash", "mcp__srv__echo", "mcp__srv__fail",
                                 "mcp__srv__getenv", "mcp__srv__sleep"])
        self.assertEqual(out.data["tools"], names)
        cfg = self.app.settings.get("integrations.mcp_servers.srv")
        self.assertEqual(cfg["env_vars"], ["MCP_TEST_LOG", "MCP_TEST_SECRET"])
        self.assertNotIn("s3cr3t-value", json.dumps(self.app.settings.data))   # names only, never values
        self.assertEqual(self.app.tools.get("mcp__srv__echo").group, "mcp")
        self.assertFalse(self.app.tools.get("mcp__srv__echo").network)

    def test_call_denied_then_granted(self):
        self.add_stdio()
        self.asked.clear()
        self.answer = False
        o = self.run_tool("mcp__srv__echo", {"text": "hi"})
        self.assertEqual(o.status, "denied")
        self.assertEqual(self.asked, [("mcp__srv__echo", ["system_change"])])
        self.assertEqual(self.calls(), [])                                    # server never saw the call
        self.answer = True
        o = self.run_tool("mcp__srv__echo", {"text": "مرحبا"})
        self.assertTrue(o.ok, o.error)
        self.assertEqual(o.data["text"], "مرحبا")
        self.assertEqual(len(self.calls()), 1)
        # audited through the executor
        audit = [json.loads(l) for l in (self.app.settings.sub("audit") / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
        rec = [r for r in audit if r.get("tool") == "mcp__srv__echo" and r.get("event", r.get("type")) == "tool_call"]
        self.assertEqual([r["status"] for r in rec], ["denied", "ok"])

    def test_readonly_hint_without_trust_still_asks(self):
        self.add_stdio(trusted=False)
        self.asked.clear()
        o = self.run_tool("mcp__srv__add", {"a": 1, "b": 2})
        self.assertTrue(o.ok, o.error)
        self.assertEqual(o.data["structured"], {"sum": 3})
        self.assertEqual(self.asked, [("mcp__srv__add", ["system_change"])])

    def test_trusted_readonly_runs_without_approval_but_others_ask(self):
        self.add_stdio(trusted=True)
        self.asked.clear()
        self.answer = False                     # any prompt would be denied: the read-only call must not prompt
        o = self.run_tool("mcp__srv__add", {"a": 40, "b": 2})
        self.assertTrue(o.ok, o.error)
        self.assertEqual(o.data["text"], "42")
        self.assertEqual(o.risk["categories"], ["read"])
        self.assertEqual(self.asked, [])
        o = self.run_tool("mcp__srv__echo", {"text": "x"})                 # trusted, but no readOnlyHint
        self.assertEqual(o.status, "denied")
        self.assertEqual(self.asked, [("mcp__srv__echo", ["system_change"])])

    def test_errors_and_validation(self):
        self.add_stdio()
        o = self.run_tool("mcp__srv__fail", {})
        self.assertFalse(o.ok)
        self.assertEqual(o.status, "error")
        self.assertIn("boom", o.error)
        o = self.run_tool("mcp__srv__echo", {})                            # missing required argument
        self.assertEqual(o.status, "invalid")
        o = self.run_tool("mcp_call", {"server": "srv", "tool": "nope"})
        self.assertFalse(o.ok)
        self.assertIn("no tool 'nope'", o.error)
        o = self.run_tool("mcp_call", {"server": "ghost", "tool": "x"})
        self.assertFalse(o.ok)

    def test_mcp_call_by_name_and_env_passthrough(self):
        self.add_stdio()
        o = self.run_tool("mcp_call", {"server": "srv", "tool": "echo", "arguments": {"text": "by name"}})
        self.assertTrue(o.ok, o.error)
        self.assertEqual(o.data["text"], "by name")
        o = self.run_tool("mcp__srv__getenv", {"name": "MCP_TEST_SECRET"})
        self.assertEqual(json.loads(o.data["text"]), "s3cr3t-value")        # listed -> passed
        o = self.run_tool("mcp__srv__getenv", {"name": "NOT_PASSED_VAR"})
        self.assertIsNone(json.loads(o.data["text"]))                       # not listed -> not inherited

    def test_crash_then_reconnect(self):
        self.add_stdio()
        o = self.run_tool("mcp__srv__crash", {})
        self.assertFalse(o.ok)
        self.assertIn("exited", o.error)
        self.assertIn("crashing on purpose", o.error)
        info = self.run_tool("mcp_list_servers", {}).data["servers"][0]
        self.assertFalse(info["connected"])
        self.assertIn("exited", info["last_error"])
        o = self.run_tool("mcp__srv__echo", {"text": "again"})              # lazy reconnect on next call
        self.assertTrue(o.ok, o.error)
        self.assertEqual(o.data["text"], "again")
        self.assertEqual(len(self.calls("initialize")), 2)

    def test_timeout_surfaces_as_error(self):
        self.add_stdio(call_timeout=0.4)
        o = self.run_tool("mcp__srv__sleep", {"seconds": 1.5})
        self.assertFalse(o.ok)
        self.assertIn("no response", o.error)

    def test_list_refresh_remove_and_cache(self):
        self.add_stdio()
        lst = self.run_tool("mcp_list_servers", {})
        s = lst.data["servers"][0]
        self.assertTrue(s["connected"])
        self.assertEqual(len(s["tools"]), 6)
        self.assertTrue(next(t for t in s["tools"] if t["remote"] == "add")["read_only_hint"])
        self.asked.clear()
        o = self.run_tool("mcp_refresh", {"server": "srv"})
        self.assertTrue(o.ok, o.error)
        self.assertEqual(self.asked, [("mcp_refresh", ["system_change"])])
        self.assertEqual(len(o.data["servers"]["srv"]["tools"]), 6)
        # a new manager (fresh process start) exposes cached tools without connecting
        mgr2 = IntegrationManager(self.app)
        from wonba.agent.tools import ToolRegistry
        reg2 = ToolRegistry()
        mgr2.register_tools(reg2)
        self.assertIn("mcp__srv__echo", reg2.names())
        self.assertEqual(mgr2._clients, {})
        # removing
        o = self.run_tool("mcp_remove_server", {"name": "srv"})
        self.assertTrue(o.ok, o.error)
        self.assertIn(("mcp_remove_server", ["system_change"]), self.asked)
        self.assertNotIn("mcp__srv__echo", self.app.tools.names())
        self.assertEqual(self.app.settings.get("integrations.mcp_servers"), {})
        self.assertEqual(self.run_tool("mcp_list_servers", {}).data["count"], 0)

    def test_add_validation(self):
        bad = [
            {"name": "a", "transport": "stdio", "command": "/no/such/cmd-xyz"},
            {"name": "a", "transport": "stdio"},
            {"name": "a", "transport": "stdio", "command": sys.executable, "env_vars": ["TOKEN=abc123"]},
            {"name": "a", "transport": "http", "url": "ftp://x/y"},
            {"name": "a", "transport": "http", "url": "http://user:pw@host/mcp"},
            {"name": "bad name!", "transport": "stdio", "command": sys.executable},
            {"name": "a", "transport": "stdio", "command": sys.executable, "cwd": "/no/such/dir-xyz"},
        ]
        for cfg in bad:
            o = self.run_tool("mcp_add_server", cfg)
            self.assertFalse(o.ok, cfg)
        self.assertEqual(self.app.settings.get("integrations.mcp_servers", {}), {})
        self.add_stdio()
        o = self.run_tool("mcp_add_server", {"name": "srv", "transport": "stdio", "command": sys.executable})
        self.assertIn("already exists", o.error)

    def test_connect_failure_reported_and_server_kept(self):
        broken = self.tmp / "broken.py"
        broken.write_text("import sys\nsys.stderr.write('startup failure xyz\\n')\nsys.exit(7)\n", encoding="utf-8")
        o = self.run_tool("mcp_add_server", {"name": "broken", "transport": "stdio", "command": sys.executable,
                                             "args": [str(broken)]})
        self.assertTrue(o.ok, o.error)
        self.assertFalse(o.data["connected"])
        self.assertIn("exited", o.data["connect_error"])
        self.assertIn("startup failure xyz", o.data["connect_error"])

    def test_missing_env_var_is_a_clear_error(self):
        o = self.run_tool("mcp_add_server", {"name": "e", "transport": "stdio", "command": sys.executable,
                                             "args": [str(self.script)], "env_vars": ["WONBA_TEST_SURELY_UNSET"]})
        self.assertTrue(o.ok, o.error)
        self.assertFalse(o.data["connected"])
        self.assertIn("WONBA_TEST_SURELY_UNSET", o.data["connect_error"])

    def test_disabled_server(self):
        self.add_stdio(enabled=False)
        self.assertEqual([n for n in self.app.tools.names() if n.startswith("mcp__")], [])
        o = self.run_tool("mcp_call", {"server": "srv", "tool": "echo", "arguments": {"text": "x"}})
        self.assertFalse(o.ok)
        self.assertIn("disabled", o.error)


class IntegrationManagerHttpTests(ManagerBase):
    def setUp(self):
        super().setUp()
        self.srv = start_http_server()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/mcp"

    def tearDown(self):
        super().tearDown()
        self.srv.shutdown()
        self.srv.server_close()

    def add_http(self, trusted=False, **extra):
        o = self.run_tool("mcp_add_server", {"name": "web", "transport": "http", "url": self.url, "trusted": trusted, **extra})
        self.assertTrue(o.ok, o.error)
        return o

    def test_http_policy_and_calls(self):
        o = self.add_http()
        self.assertTrue(o.data["connected"])
        self.assertEqual(self.asked[0], ("mcp_add_server", ["system_change"]))
        echo = self.app.tools.get("mcp__web__echo")
        self.assertTrue(echo.network)                                       # network servers are network=True
        self.asked.clear()
        o = self.run_tool("mcp__web__echo", {"text": "http مرحبا"})
        self.assertTrue(o.ok, o.error)
        self.assertEqual(o.data["text"], "http مرحبا")
        self.assertEqual(self.asked, [("mcp__web__echo", ["network_send"])])
        self.answer = False
        o = self.run_tool("mcp__web__echo", {"text": "no"})
        self.assertEqual(o.status, "denied")
        self.assertEqual(len([e for e in self.srv.log if e["method"] == "tools/call"]), 1)
        # session header sent on tool calls
        calls = [r for r in self.srv.requests if r["msg"].get("method") == "tools/call"]
        self.assertEqual(calls[0]["headers"]["mcp-session-id"], "sess-123")

    def test_http_trusted_readonly_and_offline(self):
        self.add_http(trusted=True)
        self.asked.clear()
        self.answer = False
        o = self.run_tool("mcp__web__add", {"a": 5, "b": 6})
        self.assertTrue(o.ok, o.error)
        self.assertEqual(o.data["text"], "11")
        self.assertEqual(self.asked, [])
        self.app.set_offline(True, persist=False)
        o = self.run_tool("mcp__web__add", {"a": 5, "b": 6})                # network tool: disabled offline
        self.assertEqual(o.status, "blocked")
        o = self.run_tool("mcp_call", {"server": "web", "tool": "add", "arguments": {"a": 1, "b": 1}})
        self.assertEqual(o.status, "blocked")                               # explicit call is blocked offline too

    def test_http_auth_header_from_env_name(self):
        self.srv.require_auth = "Bearer tok-1"
        os.environ["WONBA_TEST_MCP_TOKEN"] = "Bearer tok-1"
        try:
            o = self.add_http(headers_env={"Authorization": "WONBA_TEST_MCP_TOKEN"})
            self.assertTrue(o.data["connected"], o.data)
            self.assertNotIn("tok-1", json.dumps(self.app.settings.data))    # env var name stored, never the value
        finally:
            os.environ.pop("WONBA_TEST_MCP_TOKEN", None)


if __name__ == "__main__":
    unittest.main()
