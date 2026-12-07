"""Ask the live WONBA server one agent step exactly as the desktop app does (its real system prompt and tool list for
a request), and print what came back: tool calls, text, whether the free backup answered, or the error.

  WONBA_API=https://... python scripts/agent_probe.py "سوّ لي موقع لمطعم"
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from helpers import cleanup, make_app  # noqa: E402
from wonba.agent.prompts import system_prompt  # noqa: E402


def ask(api, body):
    req = urllib.request.Request(api.rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "WONBA-agent-probe"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=240) as r:
            return r.status, json.loads(r.read()), round(time.time() - t, 1)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), round(time.time() - t, 1)


def main():
    api = os.environ["WONBA_API"]
    goal = sys.argv[1] if len(sys.argv) > 1 else "سوّ لي موقع بسيط لمطعم فيه قائمة الطعام"
    app = make_app()
    try:
        orch = app.agent
        tools = [t.schema() for t in orch._select_tools(goal)]
        system = system_prompt(app, orch._context(goal))
    finally:
        cleanup(app)
    print(json.dumps({"goal": goal, "tools": len(tools), "tools_chars": len(json.dumps(tools)), "system_chars": len(system)}, ensure_ascii=False))
    for label, ts in (("all tools", tools), ("first 8 tools", tools[:8])):
        body = {"model": "wonba-medium", "messages": [{"role": "system", "content": system}, {"role": "user", "content": goal}],
                "tools": ts, "max_tokens": 1200, "temperature": 0.2}
        code, d, secs = ask(api, body)
        msg = ((d.get("choices") or [{}])[0].get("message") or {}) if isinstance(d, dict) else {}
        print(json.dumps({"case": label, "http": code, "seconds": secs, "backup": d.get("backup"),
                          "tool_calls": [(c.get("function") or {}).get("name") for c in (msg.get("tool_calls") or [])],
                          "text": (msg.get("content") or "")[:400], "error": (d.get("error") or {}).get("message")}, ensure_ascii=False))
        time.sleep(3)


if __name__ == "__main__":
    main()
