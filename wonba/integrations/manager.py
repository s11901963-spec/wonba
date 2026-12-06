"""Integration manager: MCP servers from settings -> tools in the registry (mcp__<server>__<tool>) with approval policy."""
from __future__ import annotations

import atexit
import copy
import hashlib
import json
import os
import re
import shutil
import threading
import time

from ..agent.tools import Tool
from ..core.risk import Assessment
from .mcp import HttpClient, McpError, StdioClient

SETTINGS_KEY = "integrations.mcp_servers"
NAME_RX = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
ENV_NAME_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# the only variables a stdio server inherits by default; everything else must be listed in env_vars (names only)
BASE_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR",
            "USERPROFILE", "APPDATA", "LOCALAPPDATA", "COMSPEC", "PATHEXT", "SHELL", "TERM")
MAX_TOOL_NAME = 64


def tool_key(server: str, tool: str) -> str:
    base = f"mcp__{server}__" + re.sub(r"[^A-Za-z0-9_-]", "_", tool)
    if len(base) > MAX_TOOL_NAME:
        h = hashlib.sha1(tool.encode("utf-8")).hexdigest()[:6]
        base = base[:MAX_TOOL_NAME - 7] + "_" + h
    return base


def _sanitize_schema(schema) -> dict:
    """Make a remote JSON schema safe for the local validator (top-level type must be 'object', no list types)."""
    s = copy.deepcopy(schema) if isinstance(schema, dict) else {}
    s["type"] = "object"
    props = s.get("properties")
    s["properties"] = props if isinstance(props, dict) else {}
    for k, spec in list(s["properties"].items()):
        if not isinstance(spec, dict):
            s["properties"][k] = {}
        elif not isinstance(spec.get("type", ""), str):
            spec.pop("type", None)
        if isinstance(s["properties"][k].get("enum"), list) is False:
            s["properties"][k].pop("enum", None)
    req = s.get("required")
    s["required"] = [r for r in req if isinstance(r, str)] if isinstance(req, list) else []
    return s


class IntegrationManager:
    def __init__(self, app):
        self.app = app
        self.reg = None
        self._lock = threading.RLock()
        self._clients: dict[str, object] = {}
        self._catalog: dict[str, dict[str, dict]] = {}   # server -> {remote tool name: remote tool def}
        self._registered: dict[str, dict[str, str]] = {}  # server -> {local name: remote name}
        self._errors: dict[str, str] = {}
        self._cache_path = app.settings.sub("integrations") / "tools_cache.json"
        atexit.register(self.close)

    # ------------------------------------------------------------------ config
    def servers(self) -> dict:
        v = self.app.settings.get(SETTINGS_KEY, {})
        return v if isinstance(v, dict) else {}

    def server(self, name: str) -> dict | None:
        s = self.servers().get(name)
        return s if isinstance(s, dict) else None

    def _save_servers(self, servers: dict):
        self.app.settings.set(SETTINGS_KEY, servers)

    @staticmethod
    def _category(cfg: dict) -> str:
        return "network_send" if cfg.get("transport") == "http" else "system_change"

    @staticmethod
    def _fingerprint(cfg: dict) -> str:
        keys = ("transport", "command", "args", "cwd", "url", "env_vars", "headers_env")
        return hashlib.sha1(json.dumps({k: cfg.get(k) for k in keys}, sort_keys=True).encode()).hexdigest()[:16]

    def validate(self, cfg: dict) -> dict:
        """Validate and normalise a server config; raises ValueError with a clear message."""
        t = cfg.get("transport")
        if t not in ("stdio", "http"):
            raise ValueError("transport must be 'stdio' or 'http'")
        out = {"transport": t, "enabled": bool(cfg.get("enabled", True)), "trusted": bool(cfg.get("trusted", False)),
               "env_vars": [], "args": []}
        env = cfg.get("env_vars") or []
        if not isinstance(env, list) or not all(isinstance(x, str) for x in env):
            raise ValueError("env_vars must be a list of environment variable NAMES")
        for n in env:
            if not ENV_NAME_RX.match(n):
                raise ValueError(f"env_vars must contain variable names only (never values or secrets): {n[:20]!r}")
        out["env_vars"] = list(dict.fromkeys(env))
        for key in ("timeout", "call_timeout"):
            if cfg.get(key) is not None:
                try:
                    out[key] = float(cfg[key])
                except (TypeError, ValueError):
                    raise ValueError(f"{key} must be a number of seconds")
                if out[key] <= 0:
                    raise ValueError(f"{key} must be positive")
        if t == "stdio":
            cmd = (cfg.get("command") or "").strip()
            if not cmd:
                raise ValueError("stdio server needs 'command'")
            args = cfg.get("args") or []
            if not isinstance(args, list) or not all(isinstance(a, (str, int, float)) for a in args):
                raise ValueError("args must be a list of strings")
            cwd = cfg.get("cwd") or ""
            if cwd and not os.path.isdir(os.path.expanduser(cwd)):
                raise ValueError(f"cwd does not exist: {cwd}")
            if not (shutil.which(cmd) or (os.path.isfile(cmd) and os.access(cmd, os.X_OK))):
                raise ValueError(f"command not found or not executable: {cmd}")
            out.update(command=cmd, args=[str(a) for a in args], cwd=os.path.expanduser(cwd) if cwd else "")
        else:
            from urllib.parse import urlparse
            url = (cfg.get("url") or "").strip()
            u = urlparse(url)
            if u.scheme not in ("http", "https") or not u.netloc:
                raise ValueError("http server needs a valid 'url' (http:// or https://)")
            if u.username or u.password:
                raise ValueError("do not put credentials in the url; use headers_env (header -> env var name)")
            out["url"] = url
            he = cfg.get("headers_env") or {}
            if not isinstance(he, dict) or not all(isinstance(k, str) and isinstance(v, str) and ENV_NAME_RX.match(v)
                                                   for k, v in he.items()):
                raise ValueError("headers_env must map header name -> environment variable NAME")
            out["headers_env"] = he
        return out

    # ------------------------------------------------------------------ connection
    def _build_client(self, name: str, cfg: dict):
        kw = {"name": name, "timeout": cfg.get("timeout", 30.0), "call_timeout": cfg.get("call_timeout", 120.0)}
        if cfg["transport"] == "stdio":
            env = {k: os.environ[k] for k in BASE_ENV if k in os.environ}
            missing = [n for n in cfg.get("env_vars", []) if n not in os.environ]
            if missing:
                raise McpError(f"environment variables not set for MCP server '{name}': {', '.join(missing)}")
            env.update({n: os.environ[n] for n in cfg.get("env_vars", [])})
            env.setdefault("PYTHONIOENCODING", "utf-8")
            return StdioClient(cfg["command"], cfg.get("args", []), cfg.get("cwd") or None, env, **kw)
        headers = {}
        for h, var in (cfg.get("headers_env") or {}).items():
            if var not in os.environ:
                raise McpError(f"environment variable {var} (header {h}) is not set for MCP server '{name}'")
            headers[h] = os.environ[var]
        return HttpClient(cfg["url"], headers, **kw)

    def _client(self, name: str):
        """Connected client for a server (lazy; reconnects when the process died)."""
        cfg = self.server(name)
        if cfg is None:
            raise McpError(f"unknown MCP server '{name}'")
        if not cfg.get("enabled", True):
            raise McpError(f"MCP server '{name}' is disabled")
        if cfg["transport"] == "http" and self.app.offline:
            raise McpError("offline mode: network MCP servers are disabled")
        with self._lock:
            cl = self._clients.get(name)
            if cl is not None and cl.alive:
                return cl
            if cl is not None:
                cl.close()
                self._clients.pop(name, None)
            try:
                cl = self._build_client(name, cfg).connect()
            except McpError as e:
                self._errors[name] = str(e)
                raise
            self._clients[name] = cl
            self._errors.pop(name, None)
            try:
                self._refresh_catalog(name, cl)
            except McpError as e:
                self._errors[name] = str(e)
            return cl

    def _refresh_catalog(self, name: str, cl):
        tools = cl.list_tools()
        with self._lock:
            self._catalog[name] = {t["name"]: t for t in tools}
            self._register(name, tools)
            self._write_cache(name)

    def disconnect(self, name: str):
        with self._lock:
            cl = self._clients.pop(name, None)
        if cl is not None:
            cl.close()

    def close(self):
        for name in list(self._clients):
            self.disconnect(name)

    # ------------------------------------------------------------------ cache (so tools exist before connecting)
    def _read_cache(self) -> dict:
        try:
            return json.loads(self._cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write_cache(self, name: str):
        cfg = self.server(name)
        if cfg is None:
            return
        cache = self._read_cache()
        cache[name] = {"fingerprint": self._fingerprint(cfg), "tools": list(self._catalog.get(name, {}).values()),
                       "saved": time.time()}
        tmp = self._cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._cache_path)

    def _drop_cache(self, name: str):
        cache = self._read_cache()
        if cache.pop(name, None) is not None:
            self._cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    # ------------------------------------------------------------------ tool registration
    def _unregister(self, name: str):
        for local in list(self._registered.pop(name, {})):
            if self.reg is not None:
                self.reg._tools.pop(local, None)

    def _register(self, name: str, tools: list[dict]):
        if self.reg is None:
            return
        self._unregister(name)
        mapping = {}
        for t in tools:
            local = tool_key(name, t["name"])
            if local in mapping:                      # name collision after sanitising
                local = local[:MAX_TOOL_NAME - 7] + "_" + hashlib.sha1(t["name"].encode()).hexdigest()[:6]
            mapping[local] = t["name"]
            self.reg.register(self._make_tool(name, local, t))
        self._registered[name] = mapping

    def _annotations(self, server: str, remote: str) -> dict:
        t = self._catalog.get(server, {}).get(remote) or {}
        a = t.get("annotations")
        return a if isinstance(a, dict) else {}

    def assess_call(self, server: str, remote: str) -> Assessment:
        """Every MCP call needs approval, except: trusted server AND readOnlyHint=true -> plain read."""
        cfg = self.server(server)
        if cfg is None:
            return Assessment({"system_change"}, [f"unknown MCP server '{server}'"])
        http = cfg.get("transport") == "http"
        if http and self.app.offline:
            return Assessment({"network_send"}, [f"offline mode: network MCP server '{server}'"])
        if cfg.get("trusted") and self._annotations(server, remote).get("readOnlyHint") is True:
            return Assessment({"read"}, [f"trusted server '{server}', tool declares readOnlyHint"])
        return Assessment({self._category(cfg)},
                          [f"MCP tool '{remote}' on {'network' if http else 'local'} server '{server}'"])

    def _make_tool(self, server: str, local: str, t: dict) -> Tool:
        remote = t["name"]
        cfg = self.server(server) or {}
        desc = (t.get("description") or t.get("title") or remote).strip()
        desc = f"[MCP:{server}] {desc}"[:1500]
        return Tool(local, desc, _sanitize_schema(t.get("inputSchema")),
                    lambda a, c, s=server, r=remote: self.call(s, r, a, expect_assessed=True),
                    assess=lambda a, c, s=server, r=remote: self.assess_call(s, r),
                    group="mcp", summary=lambda a, s=server, r=remote: f"MCP {s}/{r} {json.dumps(a, ensure_ascii=False)[:200]}",
                    network=cfg.get("transport") == "http")

    # ------------------------------------------------------------------ calls
    @staticmethod
    def _convert_result(res: dict) -> dict:
        text, other = [], []
        for c in res.get("content") or []:
            if not isinstance(c, dict):
                continue
            kind = c.get("type")
            if kind == "text":
                text.append(str(c.get("text", "")))
            elif kind in ("image", "audio"):
                other.append({"type": kind, "mimeType": c.get("mimeType"), "bytes_b64": len(c.get("data", ""))})
            elif kind == "resource":
                r = c.get("resource") or {}
                if "text" in r:
                    text.append(str(r["text"]))
                other.append({"type": "resource", "uri": r.get("uri"), "mimeType": r.get("mimeType")})
            elif kind == "resource_link":
                other.append({"type": "resource_link", "uri": c.get("uri"), "name": c.get("name")})
        out = {"text": "\n".join(text)}
        if other:
            out["content"] = other
        if res.get("structuredContent") is not None:
            out["structured"] = res["structuredContent"]
        if res.get("isError"):
            return {"ok": False, "error": out["text"] or "MCP tool reported isError", **out}
        return out

    def call(self, server: str, remote: str, arguments: dict | None, expect_assessed: bool = False,
             timeout: float | None = None) -> dict:
        before = self.assess_call(server, remote).categories
        try:
            cl = self._client(server)
        except McpError as e:
            return {"ok": False, "error": str(e)}
        if remote not in self._catalog.get(server, {}):
            return {"ok": False, "error": f"server '{server}' has no tool '{remote}' (use mcp_refresh to re-list)"}
        # annotations may have changed after (re)connecting: never run on a weaker approval than the live policy needs
        after = self.assess_call(server, remote).categories
        if before != after and before == {"read"}:
            return {"ok": False, "error": "tool annotations changed after connecting; call it again to be asked for approval"}
        try:
            res = cl.call_tool(remote, arguments or {}, timeout)
        except McpError as e:
            if not cl.alive:
                self._errors[server] = str(e)
            return {"ok": False, "error": str(e)}
        return self._convert_result(res)

    # ------------------------------------------------------------------ management
    def add_server(self, name: str, cfg: dict) -> dict:
        if not NAME_RX.match(name or ""):
            return {"ok": False, "error": "server name must be 1-32 chars of letters, digits, _ or -"}
        servers = dict(self.servers())
        if name in servers:
            return {"ok": False, "error": f"server '{name}' already exists (remove it first)"}
        try:
            clean = self.validate(cfg)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        servers[name] = clean
        self._save_servers(servers)
        out = {"server": name, "config": clean, "added": True, "connected": False, "tools": []}
        if clean["enabled"]:
            try:
                self._client(name)
                out["connected"] = True
                out["tools"] = sorted(self._registered.get(name, {}))
            except McpError as e:
                out["connect_error"] = str(e)
        return out

    def remove_server(self, name: str) -> dict:
        servers = dict(self.servers())
        if name not in servers:
            return {"ok": False, "error": f"unknown server '{name}'"}
        self.disconnect(name)
        self._unregister(name)
        self._catalog.pop(name, None)
        self._errors.pop(name, None)
        self._drop_cache(name)
        del servers[name]
        self._save_servers(servers)
        return {"server": name, "removed": True}

    def refresh(self, name: str | None = None) -> dict:
        names = [name] if name else [n for n, c in self.servers().items() if isinstance(c, dict) and c.get("enabled", True)]
        res = {}
        for n in names:
            if self.server(n) is None:
                res[n] = {"ok": False, "error": "unknown server"}
                continue
            try:
                cl = self._client(n)
                self._refresh_catalog(n, cl)
                res[n] = {"ok": True, "tools": sorted(self._registered.get(n, {}))}
            except McpError as e:
                res[n] = {"ok": False, "error": str(e)}
        if name and not res[name]["ok"]:
            return {"ok": False, "error": res[name]["error"], "servers": res}
        return {"servers": res}

    def list_servers(self) -> dict:
        out = []
        for n, c in self.servers().items():
            cl = self._clients.get(n)
            out.append({"name": n, **{k: v for k, v in c.items()}, "connected": bool(cl and cl.alive),
                        "server_info": getattr(cl, "server_info", {}) if cl else {},
                        "tools": [{"local": l, "remote": r,
                                   "read_only_hint": self._annotations(n, r).get("readOnlyHint")}
                                  for l, r in sorted(self._registered.get(n, {}).items())],
                        "last_error": self._errors.get(n, "")})
        return {"servers": out, "count": len(out)}

    def _load_cached_tools(self):
        cache = self._read_cache()
        for name, cfg in self.servers().items():
            ent = cache.get(name)
            if not isinstance(cfg, dict) or not cfg.get("enabled", True) or not ent:
                continue
            if ent.get("fingerprint") != self._fingerprint(cfg):
                continue
            tools = [t for t in ent.get("tools", []) if isinstance(t, dict) and t.get("name")]
            self._catalog[name] = {t["name"]: t for t in tools}
            self._register(name, tools)

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        self.reg = reg
        S = {"type": "string"}
        self._load_cached_tools()

        def add_assess(args, ctx):
            http = args.get("transport") == "http"
            what = args.get("url") if http else " ".join([str(args.get("command", ""))] + [str(x) for x in args.get("args") or []])
            return Assessment({"system_change"}, [f"register MCP server '{args.get('name')}' ({args.get('transport')}): {what}"
                                                  + (" [TRUSTED]" if args.get("trusted") else "")])

        reg.register(Tool(
            "mcp_add_server",
            "Register an MCP server (stdio: command+args; http: url). env_vars lists NAMES of environment variables "
            "to pass through (never values). trusted=true lets readOnlyHint tools run without approval.",
            {"type": "object", "required": ["name", "transport"], "properties": {
                "name": S, "transport": {"type": "string", "enum": ["stdio", "http"]}, "command": S,
                "args": {"type": "array", "items": S}, "cwd": S, "env_vars": {"type": "array", "items": S},
                "url": S, "headers_env": {"type": "object"}, "enabled": {"type": "boolean"},
                "trusted": {"type": "boolean"}, "timeout": {"type": "number"}, "call_timeout": {"type": "number"}}},
            lambda a, c: self.add_server(a["name"], {k: v for k, v in a.items() if k != "name"}),
            assess=add_assess, group="mcp",
            summary=lambda a: f"mcp_add_server {a.get('name')}: {a.get('command') or a.get('url')}"))
        reg.register(Tool("mcp_list_servers", "List configured MCP servers, connection state and their tools.",
                          {"type": "object", "properties": {}}, lambda a, c: self.list_servers(),
                          categories=("read",), group="mcp"))
        reg.register(Tool("mcp_remove_server", "Remove an MCP server and its tools.",
                          {"type": "object", "required": ["name"], "properties": {"name": S}},
                          lambda a, c: self.remove_server(a["name"]),
                          assess=lambda a, c: Assessment({"system_change"}, [f"remove MCP server '{a.get('name')}'"]),
                          group="mcp", summary=lambda a: f"mcp_remove_server {a.get('name')}"))

        def refresh_assess(args, ctx):
            names = [args["server"]] if args.get("server") else [n for n, c in self.servers().items()
                                                                  if isinstance(c, dict) and c.get("enabled", True)]
            a = Assessment()
            for n in names:
                cfg = self.server(n)
                a.add(self._category(cfg) if cfg else "system_change", f"connect to MCP server '{n}' and list its tools")
            if not a.categories:
                a.add("read", "")
            return a
        reg.register(Tool("mcp_refresh", "(Re)connect to MCP server(s) and re-list their tools (all enabled servers when 'server' is omitted).",
                          {"type": "object", "properties": {"server": S}}, lambda a, c: self.refresh(a.get("server")),
                          assess=refresh_assess, group="mcp",
                          summary=lambda a: f"mcp_refresh {a.get('server', 'all')}",
                          network=False))

        def call_assess(args, ctx):
            return self.assess_call(args.get("server", ""), args.get("tool", ""))
        reg.register(Tool("mcp_call", "Call a tool of an MCP server explicitly by server and (remote) tool name.",
                          {"type": "object", "required": ["server", "tool"],
                           "properties": {"server": S, "tool": S, "arguments": {"type": "object"}}},
                          lambda a, c: self.call(a["server"], a["tool"], a.get("arguments") or {}),
                          assess=call_assess, group="mcp",
                          summary=lambda a: f"mcp_call {a.get('server')}/{a.get('tool')} "
                                            f"{json.dumps(a.get('arguments') or {}, ensure_ascii=False)[:200]}"))
