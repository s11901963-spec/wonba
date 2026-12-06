"""Model Context Protocol client (JSON-RPC 2.0) with two transports: stdio and Streamable HTTP. Standard library only."""
from __future__ import annotations

import collections
import itertools
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PROTOCOL_VERSION = "2025-11-25"          # what we send
SUPPORTED_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")   # what we accept back
CLIENT_INFO = {"name": "wonba", "version": "1.0"}
MAX_PAGES = 100


class McpError(Exception):
    """Transport or protocol failure (server exited, bad message, HTTP error ...)."""


class McpTimeout(McpError):
    pass


class McpRpcError(McpError):
    """The server answered with a JSON-RPC error object."""

    def __init__(self, code, message, data=None):
        super().__init__(f"JSON-RPC error {code}: {message}")
        self.code, self.rpc_message, self.data = code, message, data


def _client_capabilities() -> dict:
    return {}


class McpClient:
    """Shared protocol logic. Subclasses implement `_request` and `_notify` for their transport."""

    transport = ""

    def __init__(self, name: str = "server", timeout: float = 30.0, call_timeout: float = 120.0):
        self.name, self.timeout, self.call_timeout = name, float(timeout), float(call_timeout)
        self._ids = itertools.count(1)
        self.server_info: dict = {}
        self.server_capabilities: dict = {}
        self.instructions = ""
        self.protocol_version = ""
        self.initialized = False
        self.closed = False

    # ---- transport hooks
    def _request(self, method: str, params: dict | None, timeout: float):
        raise NotImplementedError

    def _notify(self, method: str, params: dict | None):
        raise NotImplementedError

    def _close(self):
        pass

    @property
    def alive(self) -> bool:
        return not self.closed

    # ---- helpers
    @staticmethod
    def _server_request_reply(msg: dict) -> dict:
        """Answer requests the server sends to us (we implement none of the client features except ping)."""
        if msg.get("method") == "ping":
            return {"jsonrpc": "2.0", "id": msg["id"], "result": {}}
        return {"jsonrpc": "2.0", "id": msg["id"],
                "error": {"code": -32601, "message": f"client does not support '{msg.get('method')}'"}}

    # ---- protocol
    def initialize(self) -> dict:
        res = self._request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": _client_capabilities(),
                                           "clientInfo": CLIENT_INFO}, self.timeout)
        if not isinstance(res, dict):
            raise McpError("invalid initialize result")
        ver = res.get("protocolVersion")
        if ver not in SUPPORTED_VERSIONS:
            self.close()
            raise McpError(f"server '{self.name}' speaks unsupported protocol version {ver!r} "
                           f"(supported: {', '.join(SUPPORTED_VERSIONS)})")
        self.protocol_version = ver
        self.server_info = res.get("serverInfo") or {}
        self.server_capabilities = res.get("capabilities") or {}
        self.instructions = res.get("instructions") or ""
        self._on_negotiated()
        self._notify("notifications/initialized", None)
        self.initialized = True
        return res

    def _on_negotiated(self):
        pass

    def ping(self, timeout: float | None = None) -> bool:
        self._request("ping", None, timeout or self.timeout)
        return True

    def list_tools(self) -> list[dict]:
        tools, cursor, seen = [], None, set()
        for _ in range(MAX_PAGES):
            res = self._request("tools/list", {"cursor": cursor} if cursor else {}, self.timeout)
            if not isinstance(res, dict) or not isinstance(res.get("tools", []), list):
                raise McpError("invalid tools/list result")
            tools.extend(t for t in res.get("tools", []) if isinstance(t, dict) and t.get("name"))
            cursor = res.get("nextCursor")
            if not cursor:
                return tools
            if cursor in seen:
                raise McpError("tools/list pagination loop (repeated cursor)")
            seen.add(cursor)
        raise McpError(f"tools/list exceeded {MAX_PAGES} pages")

    def call_tool(self, name: str, arguments: dict | None = None, timeout: float | None = None) -> dict:
        res = self._request("tools/call", {"name": name, "arguments": arguments or {}}, timeout or self.call_timeout)
        if not isinstance(res, dict):
            raise McpError("invalid tools/call result")
        return res

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self._close()
        except Exception:  # noqa: BLE001
            pass


# ============================================================================ stdio
class StdioClient(McpClient):
    transport = "stdio"

    def __init__(self, command: str, args=None, cwd: str | None = None, env: dict | None = None, **kw):
        super().__init__(**kw)
        self.command, self.args, self.cwd, self.env = command, list(args or []), cwd, env
        self.proc: subprocess.Popen | None = None
        self._pending: dict[int, dict] = {}
        self._lock = threading.Lock()          # pending map
        self._wlock = threading.Lock()         # stdin writes
        self._dead = ""
        self._stderr = collections.deque(maxlen=200)
        self.notifications: collections.deque = collections.deque(maxlen=100)
        self._threads: list[threading.Thread] = []

    @property
    def alive(self) -> bool:
        return not self.closed and not self._dead and self.proc is not None and self.proc.poll() is None

    @property
    def stderr_tail(self) -> str:
        return "\n".join(list(self._stderr)[-15:])

    def start(self):
        exe = shutil.which(self.command, path=(self.env or os.environ).get("PATH")) or shutil.which(self.command) \
            or self.command
        try:
            self.proc = subprocess.Popen([exe, *self.args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, cwd=self.cwd or None, env=self.env, bufsize=0)
        except (OSError, ValueError) as e:
            raise McpError(f"cannot start MCP server '{self.name}' ({self.command}): {e}") from e
        for target in (self._read_stdout, self._read_stderr):
            t = threading.Thread(target=target, daemon=True, name=f"mcp-{self.name}-{target.__name__}")
            t.start()
            self._threads.append(t)
        return self

    def connect(self):
        self.start()
        try:
            self.initialize()
        except Exception:
            self.close()
            raise
        return self

    # ---- reader threads
    def _read_stderr(self):
        try:
            for raw in iter(self.proc.stderr.readline, b""):
                self._stderr.append(raw.decode("utf-8", "replace").rstrip())
        except (OSError, ValueError):
            pass

    def _read_stdout(self):
        try:
            for raw in iter(self.proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    self._stderr.append("[non-JSON on stdout] " + line[:300])
                    continue
                for m in (msg if isinstance(msg, list) else [msg]):
                    if isinstance(m, dict):
                        self._dispatch(m)
        except (OSError, ValueError):
            pass
        finally:
            self._on_exit()

    def _dispatch(self, msg: dict):
        if "method" in msg:
            if "id" in msg:                         # request from the server
                try:
                    self._write(self._server_request_reply(msg))
                except McpError:
                    pass
            else:
                self.notifications.append(msg)
            return
        rid = msg.get("id")
        with self._lock:
            slot = self._pending.pop(rid, None)
        if slot is None:
            return
        if "error" in msg:
            e = msg["error"] if isinstance(msg["error"], dict) else {}
            slot["exc"] = McpRpcError(e.get("code", -32000), e.get("message", str(msg["error"])), e.get("data"))
        else:
            slot["result"] = msg.get("result")
        slot["ev"].set()

    def _on_exit(self):
        code = None
        try:
            code = self.proc.wait(timeout=2)
        except Exception:  # noqa: BLE001
            pass
        for t in self._threads:
            if t is not threading.current_thread() and t.name.endswith("_read_stderr"):
                t.join(0.5)
        tail = self.stderr_tail
        self._dead = (f"MCP server '{self.name}' exited" + (f" (code {code})" if code is not None else "")
                      + (f"; stderr: {tail}" if tail else ""))
        with self._lock:
            pend, self._pending = list(self._pending.values()), {}
        for slot in pend:
            slot["exc"] = McpError(self._dead)
            slot["ev"].set()

    # ---- sending
    def _write(self, msg: dict):
        if self.proc is None or self.proc.stdin is None:
            raise McpError("server not started")
        data = (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        with self._wlock:
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (OSError, ValueError) as e:
                raise McpError(self._dead or f"cannot write to MCP server '{self.name}': {e}") from e

    def _request(self, method, params, timeout):
        if self.closed:
            raise McpError(f"MCP client '{self.name}' is closed")
        rid = next(self._ids)
        slot = {"ev": threading.Event()}
        with self._lock:
            if self._dead:
                raise McpError(self._dead)
            self._pending[rid] = slot
        msg = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        try:
            self._write(msg)
        except McpError:
            with self._lock:
                self._pending.pop(rid, None)
            if self._dead:
                raise McpError(self._dead)
            raise
        if not slot["ev"].wait(timeout):
            with self._lock:
                self._pending.pop(rid, None)
            try:
                self._write({"jsonrpc": "2.0", "method": "notifications/cancelled",
                             "params": {"requestId": rid, "reason": "timeout"}})
            except McpError:
                pass
            raise McpTimeout(f"MCP server '{self.name}': no response to '{method}' within {timeout:g}s")
        if "exc" in slot:
            raise slot["exc"]
        return slot.get("result")

    def _notify(self, method, params):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._write(msg)

    def _close(self):
        p = self.proc
        if p is None:
            return
        try:
            if p.stdin:
                p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=3)
        for s in (p.stdout, p.stderr):
            try:
                s.close()
            except Exception:  # noqa: BLE001
                pass


# ============================================================================ Streamable HTTP
class HttpClient(McpClient):
    transport = "http"

    def __init__(self, url: str, headers: dict | None = None, **kw):
        super().__init__(**kw)
        parsed = urllib.parse.urlparse(url or "")
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise McpError(f"invalid MCP url: {url!r} (http:// or https:// required)")
        self.url, self.extra_headers = url, dict(headers or {})
        self.session_id = ""
        self._lock = threading.Lock()

    def connect(self):
        try:
            self.initialize()
        except Exception:
            self.close()
            raise
        return self

    def _on_negotiated(self):
        pass

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
             "User-Agent": "wonba-mcp/1.0"}
        h.update(self.extra_headers)
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        if self.protocol_version:
            h["MCP-Protocol-Version"] = self.protocol_version
        return h

    def _post(self, msg: dict, timeout: float):
        data = json.dumps(msg, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url, data=data, headers=self._headers(), method="POST")
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            body = e.read(4000).decode("utf-8", "replace") if hasattr(e, "read") else ""
            try:
                j = json.loads(body)
                if isinstance(j, dict) and isinstance(j.get("error"), dict):
                    er = j["error"]
                    raise McpRpcError(er.get("code", -32000), er.get("message", ""), er.get("data")) from None
            except ValueError:
                pass
            if e.code == 404 and self.session_id:
                raise McpError(f"MCP session expired on '{self.name}' (HTTP 404); reconnect required") from None
            raise McpError(f"MCP server '{self.name}' HTTP {e.code}: {body[:300] or e.reason}") from None
        except (socket.timeout, TimeoutError):
            raise McpTimeout(f"MCP server '{self.name}': timeout after {timeout:g}s") from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise McpTimeout(f"MCP server '{self.name}': timeout after {timeout:g}s") from None
            raise McpError(f"cannot reach MCP server '{self.name}' ({self.url}): {e.reason}") from None
        except OSError as e:
            raise McpError(f"connection to MCP server '{self.name}' failed: {e}") from None

    def _handle_incoming(self, m: dict, rid):
        """Returns ('result', value) when m is the response for rid, else None."""
        if "method" in m:
            if "id" in m:
                try:
                    r = self._post(self._server_request_reply(m), self.timeout)
                    r.read()
                    r.close()
                except McpError:
                    pass
            return None
        if m.get("id") != rid:
            return None
        if "error" in m:
            e = m["error"] if isinstance(m["error"], dict) else {}
            raise McpRpcError(e.get("code", -32000), e.get("message", str(m["error"])), e.get("data"))
        return ("result", m.get("result"))

    def _request(self, method, params, timeout):
        if self.closed:
            raise McpError(f"MCP client '{self.name}' is closed")
        rid = next(self._ids)
        msg = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        deadline = time.monotonic() + timeout
        resp = self._post(msg, timeout)
        try:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid and method == "initialize":
                self.session_id = sid
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            try:
                if ctype == "text/event-stream":
                    got = self._read_sse(resp, rid, deadline, timeout)
                else:
                    body = resp.read()
                    if not body.strip():
                        raise McpError(f"MCP server '{self.name}' returned an empty response to '{method}'")
                    try:
                        parsed = json.loads(body.decode("utf-8"))
                    except ValueError as e:
                        raise McpError(f"MCP server '{self.name}' returned invalid JSON ({ctype or 'no content-type'})") from e
                    got = None
                    for m in (parsed if isinstance(parsed, list) else [parsed]):
                        if isinstance(m, dict):
                            got = self._handle_incoming(m, rid) or got
            except (socket.timeout, TimeoutError):
                raise McpTimeout(f"MCP server '{self.name}': no response to '{method}' within {timeout:g}s") from None
        finally:
            resp.close()
        if got is None:
            raise McpError(f"MCP server '{self.name}' sent no response for '{method}'")
        return got[1]

    def _read_sse(self, resp, rid, deadline, timeout):
        data_lines: list[str] = []
        for raw in resp:
            if time.monotonic() > deadline:
                raise McpTimeout(f"MCP server '{self.name}': stream exceeded {timeout:g}s")
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip(" "))
            elif line == "":
                if data_lines:
                    payload, data_lines = "\n".join(data_lines), []
                    try:
                        parsed = json.loads(payload)
                    except ValueError:
                        continue
                    for m in (parsed if isinstance(parsed, list) else [parsed]):
                        if isinstance(m, dict):
                            r = self._handle_incoming(m, rid)
                            if r is not None:
                                return r
        if data_lines:
            try:
                m = json.loads("\n".join(data_lines))
                if isinstance(m, dict):
                    return self._handle_incoming(m, rid)
            except ValueError:
                pass
        return None

    def _notify(self, method, params):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        resp = self._post(msg, self.timeout)
        try:
            resp.read()
        finally:
            resp.close()

    def _close(self):
        if not self.session_id:
            return
        req = urllib.request.Request(self.url, headers=self._headers(), method="DELETE")
        try:
            urllib.request.urlopen(req, timeout=5).close()
        except Exception:  # noqa: BLE001
            pass   # servers may answer 405 (no explicit termination) - that is allowed by the spec
