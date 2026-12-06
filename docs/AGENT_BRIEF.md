# Brief for parallel engineering agents (read fully before working)

Project: WONBA, a local AI agent that really controls Windows/Linux/iPad computers, plus a SaaS platform (`wonba/saas`).
Root: the repository folder. Python 3.13, standard library first. Optional dependencies are imported lazily inside functions
(psutil, PIL, pyautogui, pywinauto, playwright, openpyxl, python-docx, python-pptx are installed here).

## Hard rules (from the owner)
- Real implementations only: no fake data, no simulated results, no placeholder or dead buttons, no UI that claims a feature works when it does not.
- Never claim a test passed unless you ran it. Report exact counts.
- No secrets or API keys in code or config files. Read them from environment variables or the existing local secrets mechanism (`wonba/llm/providers.py`).
- Dangerous, destructive, install, download, publish, send-data actions must go through the approval system (categories below).
- Do not replace the project with another repository. Third-party code must have a compatible license and be documented in docs/THIRD_PARTY.md (append, do not rewrite).
- User-facing text: Arabic first (the codebase already does this), English where the surrounding code uses English.

## Architecture you plug into
- `wonba/app.py`: `App` builds every module as `Cls(app)` from the `MODULES` list. **Do not edit app.py, cli.py or other agents' files.**
  In your final report, give the exact tuple(s) to add, e.g. `("pm", "wonba.agent.pm", "ProjectEngine")`; the lead adds them.
  Until then, your tests can build the app with `make_app(...)` and construct your module directly: `mod = MyModule(app)` then `mod.register_tools(app.tools)` (check how `App` exposes the registry/executor in app.py).
- Tool contract (`wonba/agent/tools.py`): `Tool(name, description, parameters_json_schema, handler(args, ctx) -> dict, assess=None, categories=("read",), group="...", platforms=(...), summary=lambda a: "...", network=False)`.
  Modules expose `register_tools(self, reg)` and call `reg.register(Tool(...))`. Tools are executed through `ToolExecutor`, which validates, assesses risk, asks approval, audits and redacts.
- Approval categories (`wonba/config.py`): MANDATORY_ALWAYS = delete, install, download, network_send, publish, system_change, privileged, persistence, destructive, obfuscated, service_control (always a separate approval). ALWAYS_BLOCK = credential, wonba_state. Mark internet tools `network=True` (they are disabled in offline mode).
- Risk analysis for shell text: `wonba/core/risk.py` (`analyze_command`, `assess_path`). Audit log: `wonba/core/audit.py`. Undo/quarantine: `wonba/core/undo.py`. SQLite helper: `wonba/core/db.py` (see how `wonba/memory/store.py` creates tables and queries).
- Existing modules worth reading before you write code: `wonba/memory/store.py` (short, good example), `wonba/skills/manager.py`, `wonba/agent/orchestrator.py` (agent loop, direct `/commands`, memory injection), `wonba/dev/projects.py` (code-project templates/build/test), `wonba/device/agent.py` (device agent that pairs with the SaaS), `wonba/saas/server.py` (`@route` decorator, `ApiError`, auth modes).

## Tests
- Framework: pytest (unittest style is fine). Helpers: `tests/helpers.py` (`make_app(approve=True|False|callable, modules=None, offline=False)`, `cleanup(app)`).
- Tests must not need the internet: start local stub servers (pattern: `tests/test_models_skills.py`, `ThreadingHTTPServer` on port 0) and point configurable base URLs at them.
- Run your tests: `python3 -m pytest -q tests/<your_file>.py`.
- Before finishing run the whole suite: `bash scripts/test.sh` (it also runs compileall). Other agents work in parallel on other files; if something unrelated fails, report it, do not "fix" their files.

## Your final report (max 25 lines)
Files created/changed, tools added (names), MODULES tuple(s) to register, exact test results (yours and full suite), what is real vs. what could not be verified here (for example: needs Windows, needs internet), and known limitations.
