"""The step-loop driver for a background Custom Agent run — see docs/systems/web-persistent-agent-runs.md.

This script holds NO state of its own and writes no file anywhere that matters: every real effect (the run's log,
its small per-run cloud workspace, its final result) lives in the Worker's Durable Object, written through the
run's own token-authenticated routes (server/src/agent_runs.ts). This script only decides, for as long as it runs,
which message to send the model next and which tool call to make next — it calls the SAME public POST /api/chat
route the website's own browser already calls (same shape, no new model-calling code, no new secret), and for every
tool call the model makes, it calls back into the Worker instead of ever executing anything itself.

Env vars (set by .github/workflows/agent-run.yml from the repository_dispatch client_payload, never echoed):
  RUN_ID, RUN_TOKEN, RUN_TASK, RUN_INSTRUCTIONS, RUN_TOOLS (a JSON array of tool names)
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

API_BASE = os.environ.get("WONBA_API") or "https://wonba-api.s11901963.workers.dev"   # real, deployed public Worker
# (not a secret: site/config.js has the same URL); WONBA_API lets this be pointed at a local `wrangler dev` for
# testing (agent_probe.py/builder_probe.py already use the same env var name for the same purpose).
MODEL_TIER = "wonba-medium"
MAX_STEPS = 24
MAX_SECONDS = 9 * 60
HTTP_TIMEOUT = 90

# The real schema for the eight background-eligible tools only — a hand-kept mirror of the matching entries of
# SCHEMA in site/wonba-app.js (and of ELIGIBLE_BG_TOOLS in server/src/agent_runs.ts). Kept in sync by comment,
# same honesty note as the plan doc: if one changes, the other two must change with it.
TOOL_SCHEMA = {
    "list_files": ("List files/folders in this run's own cloud workspace", {"path": "string"}, []),
    "read_file": ("Read a text file from this run's own cloud workspace", {"path": "string"}, ["path"]),
    "write_file": ("Create or overwrite a text file in this run's own cloud workspace", {"path": "string", "content": "string"}, ["path", "content"]),
    "make_folder": ("Create a folder in this run's own cloud workspace", {"path": "string"}, ["path"]),
    "delete_path": ("Delete a file/folder from this run's own cloud workspace", {"path": "string"}, ["path"]),
    "create_website": ("Create a starter website folder (index.html, style.css, script.js) in this run's own cloud workspace", {"name": "string", "description": "string"}, ["name"]),
    "skill_create": ("Save a reusable skill (instructions only) for this run", {"name": "string", "title": "string", "description": "string", "instructions": "string", "triggers": "array"}, ["name", "instructions"]),
    "skill_list": ("List skills saved during this run", {}, []),
}


def _post(url: str, body: dict, timeout: int = HTTP_TIMEOUT) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                  headers={"Content-Type": "application/json", "User-Agent": "wonba-agent-run-ci"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}
    except Exception as e:  # network error, timeout, ...
        return 0, {"error": {"message": str(e)}}


def tool_spec(names: list[str]) -> list[dict]:
    out = []
    for n in names:
        if n not in TOOL_SCHEMA:
            continue
        desc, props, required = TOOL_SCHEMA[n]
        params = {"type": "object", "properties": {k: ({"type": "array", "items": {"type": "string"}} if t == "array" else {"type": t}) for k, t in props.items()}, "required": required}
        out.append({"type": "function", "function": {"name": n, "description": desc, "parameters": params}})
    return out


def call_tool(run_id: str, token: str, name: str, args: dict) -> dict:
    status, body = _post(f"{API_BASE}/api/custom_agents/runs/{run_id}/tool", {"token": token, "name": name, "args": args})
    if status != 200:
        return {"ok": False, "error": body.get("error", {}).get("message") if isinstance(body.get("error"), dict) else f"HTTP {status}"}
    return body


def finish(run_id: str, token: str, status: str, result: str) -> None:
    _post(f"{API_BASE}/api/custom_agents/runs/{run_id}/finish", {"token": token, "status": status, "result": result[:40000]})


def main() -> int:
    run_id = os.environ["RUN_ID"]
    token = os.environ["RUN_TOKEN"]
    task = os.environ.get("RUN_TASK", "")
    instructions = os.environ.get("RUN_INSTRUCTIONS", "")
    try:
        tools = json.loads(os.environ.get("RUN_TOOLS") or "[]")
    except json.JSONDecodeError:
        tools = []
    tools = [str(t) for t in tools if isinstance(t, str)]

    system = (
        "You are a background Custom Agent running unattended on WONBA's own infrastructure (no browser tab, no "
        "visitor's computer involved). Follow these instructions exactly:\n" + instructions +
        "\nYou may use ONLY these tools, which operate on this run's own small cloud workspace (not any real "
        "computer): " + (", ".join(tools) if tools else "(none — answer in words only)") +
        ". Any other tool is refused even if you try it. When the task is complete, answer in plain words with no "
        "further tool call; that final answer becomes this run's result."
    )
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
    spec = tool_spec(tools)
    started = time.time()

    for step in range(MAX_STEPS):
        if time.time() - started > MAX_SECONDS:
            finish(run_id, token, "failed", f"توقف بعد تجاوز الوقت المتاح ({MAX_SECONDS // 60} دقائق) دون إنهاء المهمة.")
            return 0
        body = {"model": MODEL_TIER, "messages": messages, "max_tokens": 4000, "temperature": 0.2}
        if spec:
            body["tools"] = spec
        status, data = _post(f"{API_BASE}/api/chat", body, timeout=HTTP_TIMEOUT)
        if status != 200:
            err = (data.get("error") or {}).get("message") if isinstance(data, dict) else None
            # a busy/failed model call is retried a small, fixed number of times before giving up for real
            time.sleep(5)
            status2, data2 = _post(f"{API_BASE}/api/chat", body, timeout=HTTP_TIMEOUT)
            if status2 != 200:
                finish(run_id, token, "failed", f"تعذّر الوصول إلى النموذج: {err or data2}"[:4000])
                return 0
            status, data = status2, data2
        choice = ((data.get("choices") or [{}])[0] or {}).get("message") or {}
        calls = choice.get("tool_calls") or []
        if not calls:
            finish(run_id, token, "done", choice.get("content") or "انتهى التشغيل دون نص نهائي.")
            return 0
        messages.append({"role": "assistant", "content": choice.get("content") or "", "tool_calls": calls})
        for c in calls:
            fn = (c.get("function") or {})
            name = fn.get("name") or c.get("name") or ""
            raw_args = fn.get("arguments", c.get("arguments", "{}"))
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            except json.JSONDecodeError:
                args = {}
            out = call_tool(run_id, token, name, args)
            messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": json.dumps(out, ensure_ascii=False)[:6000]})

    finish(run_id, token, "failed", f"توقف بعد {MAX_STEPS} خطوة دون إنهاء المهمة.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
