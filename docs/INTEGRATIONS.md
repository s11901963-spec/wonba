# Integrations: MCP servers and documents

## MCP (Model Context Protocol)

`wonba/integrations/mcp.py` is a standard-library MCP client (JSON-RPC 2.0).
`wonba/integrations/manager.py` (`IntegrationManager`, module name `integrations`) turns configured servers into tools.

Transports
- stdio: the server command is spawned, messages are newline-delimited JSON, stderr is read on its own thread (tail kept for error messages).
- Streamable HTTP: every message is a POST; the answer may be `application/json` or `text/event-stream`; `Mcp-Session-Id` and `MCP-Protocol-Version` are sent after `initialize`; `DELETE` on close.
- Handshake: `initialize` (we send protocol 2025-11-25, and accept 2025-11-25, 2025-06-18, 2025-03-26 or 2024-11-05 from the server), `notifications/initialized`, `tools/list` with cursor pagination, `tools/call`, `ping`, clean shutdown. Server-to-client `ping` is answered; other server requests get "method not found".
- Errors: `McpError` (transport/protocol, includes the exit code and stderr tail when a server dies), `McpTimeout`, `McpRpcError`.

Configuration lives in settings under `integrations.mcp_servers`:

```json
{"files": {"transport": "stdio", "command": "npx", "args": ["-y", "some-mcp-server"], "cwd": "",
           "env_vars": ["GITHUB_TOKEN"], "enabled": true, "trusted": false},
 "remote": {"transport": "http", "url": "https://example.com/mcp",
            "headers_env": {"Authorization": "REMOTE_MCP_AUTH"}, "enabled": true, "trusted": false}}
```

- `env_vars` / `headers_env` hold environment variable NAMES only. A stdio server inherits only a small base environment (PATH, HOME, ...) plus the listed names. Values and URL credentials are rejected.
- Optional `timeout` (handshake/list, default 30 s) and `call_timeout` (default 120 s).

Tools
- `mcp_add_server` (system_change), `mcp_remove_server` (system_change), `mcp_list_servers` (read), `mcp_refresh` (system_change for stdio / network_send for http), `mcp_call` (explicit call by server and tool name).
- Every remote tool is registered as `mcp__<server>__<tool>` (group `mcp`; network servers are `network=True`, so they are disabled offline). Tool lists are cached in `<data>/integrations/tools_cache.json` so tools exist at start without spawning servers; the server is started on first use and restarted if it died.

Approval policy
- Every MCP call needs approval: `system_change` for stdio servers, `network_send` for http servers (both are "always" categories).
- Only exception: the server is `trusted` AND the tool's annotation `readOnlyHint` is true -> plain `read`. The annotation is re-checked after connecting; a changed annotation cancels the call instead of running on the weaker approval. Offline mode blocks every call to http servers.
- All calls go through `ToolExecutor`, so they are audited and redacted like any other tool.

## Documents

`wonba/dev/documents.py` (`DocumentEngine`, module name `documents`) uses python-docx, openpyxl and python-pptx (imported lazily; a missing library gives an Arabic install hint).

- `doc_create_word`, `doc_create_excel`, `doc_create_pptx`, `doc_convert_markdown` (md to docx), `doc_read` (docx/xlsx/pptx; xlsx returns values, formulas, number formats, freeze panes, chart count).
- Files can only be written inside the workspace. A new file is a normal `write`; replacing an existing file needs `overwrite=true` and adds the `overwrite` category (asks for approval). Writes are journaled for undo.
- Arabic text becomes RTL paragraphs (Word `w:bidi`/`w:rtl`, PowerPoint `rtl="1"`, right-to-left sheets).
- Limitation: Excel formulas are stored without cached results (nothing here calculates them); Excel/LibreOffice computes them when the file is opened.
