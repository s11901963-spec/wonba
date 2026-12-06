# WONBA module contracts (shared by all builders)

Shared, already written and tested (DO NOT EDIT; report needed changes instead):
`wonba/config.py`, `wonba/core/*` (events, audit, redact, risk, approval, stop, undo, db), `wonba/agent/tools.py`,
`wonba/app.py`, `tests/helpers.py`, `tests/test_core.py`.

## Global rules
- Python >= 3.10, stdlib first. Optional deps (psutil, PIL, pyautogui, pywinauto, winpty, playwright, dulwich, openpyxl)
  are imported lazily inside functions; a missing dep disables that feature with a clear error, never crashes import.
- Every module class is constructed as `Cls(app)` (see `wonba/app.py` MODULES) and exposes `register_tools(registry)`.
  Never do slow work or call other modules in `__init__`.
- `app` gives: settings, platform ("windows"|"linux"|"macos"|"ios"), caps, data_dir, workspace, events (EventBus),
  audit (AuditLog), stop (StopController), db (DB), approvals, undo (UndoJournal), tools, executor, offline,
  llm (LLMClient or None), and the other modules (may be None if they failed to load -> handle it).
- Tools: `wonba.agent.tools.Tool(name, description, parameters, handler(args, ctx)->dict, assess=fn(args,ctx)->Assessment
  | categories=(...), group=..., platforms=(...), summary=fn(args)->str, network=bool)`. The ToolExecutor does
  validation, approval, audit, redaction. Handlers return dicts; return `{"ok": False, "error": ...}` on failure.
- Internal risky steps NOT invoked through a tool (pipelines, UI buttons) must call
  `app.guard(action, assessment, summary, details, task_id)` (raises PermissionError when refused).
- Risk: `wonba.core.risk.analyze_command(cmd, cwd, workspace, data_dir)` and `assess_path(path, op, workspace, data_dir, cwd)`.
- Honesty: never emit an event/result for something that did not happen. Terminal output shown to the user must be the
  real bytes of a real process. Headers/annotations are separate event fields, never injected into output.
- Offline: tools that need the internet set `network=True`; `app.offline` blocks them.
- Emergency stop: modules with running work implement `on_stop(reason)` (called by App) and check `app.stop.stopped`.
- Tests: `tests/test_<area>.py`, unittest style, use `from helpers import make_app, cleanup`
  (`make_app(approve=True|False|callable, modules=[...])`). Real execution only; skip (unittest.skip) what cannot run
  here (e.g. Windows-only) and never fake a pass. Run: `python3 -m pytest tests/test_<area>.py -q`.
- Environment here: Linux, 2 CPU, Python 3.13, node 22/npm, git, Xvfb, tesseract (ara+eng), Google Chrome for Testing
  (`/usr/bin/google-chrome`) + playwright (python), llama-server built at `build/llama/bin/llama-server (next to the repository)`.
  Internet: PyPI, npm registry, github.com git clone, api.github.com/search OK; huggingface, nodejs.org, python.org,
  codeload.github.com blocked.

## A - Live execution engine (`wonba/exec/`)
`terminal.py: class TerminalManager(app)`
- `run(command, shell="auto", cwd=None, timeout=None, env=None, task_id="", title="", background=False,
  preapproved=False, sandbox=None) -> dict{ok, command_id, session_id, exit_code, status, output(tail<=20000 chars,
  ANSI stripped), output_path, duration, pid, backend}`. If not preapproved: risk-analyse + `app.guard`.
  background=True returns at once with status "running".
- `open_shell(shell="auto", cwd=None) -> dict{session_id,...}` (interactive real shell), `write(session_id, data)`,
  `resize(session_id, cols, rows)`, `kill(session_id, reason) -> dict`, `kill_all(reason)`, `on_stop(reason)`,
  `sessions() -> list`, `read(session_id, offset=0) -> dict{data, offset, status, exit_code}`,
  `wait(session_id, timeout) -> dict`, `history(limit=50) -> list` (commands table).
- Backends: POSIX pty (setsid, kill process group), Windows ConPTY via pywinpty (`winpty.PtyProcess.spawn(argv, cwd,
  env, dimensions)`, read/isalive/exitstatus/terminate) + Job Object kill-tree, pipes fallback, in-process python (iOS).
  Shells: windows powershell(pwsh>powershell.exe, UTF-8 prefix)/cmd(chcp 65001)/bash(Git Bash); posix bash/sh/pwsh.
- Events: `term_start{session_id, command_id, kind, command, shell, cwd, pid, backend, title, task_id}`,
  `term_output{session_id, data, offset}` (batched ~30 ms), `term_exit{session_id, command_id, exit_code, status, duration}`.
  Full output saved to `data_dir/terminal/<command_id>.log`; record in `commands` table.
- Tools: run_command, terminal_read, terminal_stop, terminal_list, code_run(language: python|node|powershell|bash, code).
`sandbox.py`: scrub_env, SandboxPolicy, POSIX rlimits preexec, WindowsJob (ctypes Job Object: memory, kill-on-close,
UI limits), windows_sandbox_available/run_in_windows_sandbox (.wsb, mapped folders, networking off, done-file polling).
`inproc.py`: `run_python(code, cwd, timeout, stop_event, on_output) -> (exit_code, output)` with cooperative stop (settrace).

## B - Developer workflows (`wonba/dev/`)
`toolchain.py: class Toolchain(app)`: `detect(names=None) -> {name: {installed, path, version}}` (python, node, npm,
git, pwsh, winget, code, blender, dotnet, java, go, docker); `plan_install(name)`; `install(name, task_id="",
offline_installer=None) -> dict` (winget on Windows, official archives + SHA256 where published, or a local installer
file for offline use; runs visibly through app.terminal; verifies with detect after `refresh_path()`);
`download(url, dest, sha256=None) -> dict` (streamed, emits `download_progress{url, done, total}`). Tools: tool_check,
tool_install.
`github.py: class GitHub(app)`: `search(query, limit=10)`, `clone(url, dest=None, depth=1, task_id="")` (git CLI via
terminal, fallback dulwich), `download_zip(repo_or_url, ref=None, dest=None)` (safe extract: no traversal, size and
file-count limits), `analyze(path) -> dict` (types, manifests, deps, scripts, entry points, install/run/test commands,
tree summary). Tools: github_search, github_clone, github_download_zip, project_analyze.
`projects.py: class ProjectManager(app)`: templates static-site, vite-site, node-web (zero-dep), python-cli;
`create(name, template, description="", files=None)`, `install(name)`, `start(name)` (dev server in background via
terminal, waits for port, returns url), `stop(name)`, `test(name)` (unit tests + HTTP checks + real browser checks via
playwright/Chrome or Edge when available, console errors, clickable elements) -> evidence list,
`open_browser(name_or_url)`, `fix_loop(name, fixer=None, max_rounds=3)` (default fixer asks app.llm for SEARCH/REPLACE
edits), `build_website(name, description, template="vite-site", task_id="")` full pipeline emitting
`task_step{task_id, step, title, status, detail}`, `list()`, `on_stop`. Owns the `projects` table. Tools:
project_create, project_install, project_start, project_stop, project_test, project_open, project_list, website_build,
http_check.

## C - Windows control, vision, digital twin (`wonba/control/`, `wonba/twin/`)
`files.py: class FileController(app)`: list_dir, read_text, write_text (undo + `file_changed` event), edit
(SEARCH/REPLACE blocks), mkdir, move, copy, delete (quarantine via undo), search (glob + content), info.
Tools: fs_list, fs_read, fs_write, fs_edit, fs_mkdir, fs_move, fs_copy, fs_delete, fs_search, fs_info.
`system.py: class SystemController(app)`: process_list/kill (critical-process protection, tree), service_list/control,
app_launch (Windows: App Paths, Start-menu .lnk, Get-StartApps/shell:AppsFolder; mac `open -a`; linux which),
open_url/open_path, system_info, Windows settings with undo (dark mode, file extensions, hidden files, user env var,
wallpaper) registering undo kinds. Tools: process_list, process_kill, service_list, service_control, app_launch,
open_url, system_info, setting_get, setting_set.
`desktop.py: class DesktopController(app)`: screenshot, mouse move/click/drag/scroll, type_text (Windows Unicode
SendInput; pyautogui elsewhere), key_press/hotkey, window_list/focus (pywinauto UIA), ui_tree with element refs,
ui_click/ui_set_text, ocr (Windows.Media.Ocr via winrt; tesseract CLI), find_text, observe; guard: typing into a
terminal window is risk-analysed as a command, typing into credential prompts is blocked. Tools: screen_observe,
screen_find_text, mouse_click, mouse_move, mouse_scroll, keyboard_type, key_press, window_list, window_focus,
ui_click, ui_set_text.
`twin/twin.py: class DigitalTwin(app)`: inventory, snapshot, diff, predict_impact(action), monitor/health.
Tools: system_inventory, twin_snapshot, twin_diff, predict_impact, health_check.

## D - Local AI, orchestration, memory, skills (`wonba/llm/`, `wonba/agent/`, `wonba/memory/`, `wonba/skills/`)
`llm/client.py: class LLMClient` with `from_settings(settings)`, `health()`, `list_models()`, `capabilities(model)`,
`chat(messages, tools=None, stream=False, on_delta=None, json_schema=None, stop_event=None) -> ChatResult(content,
tool_calls[ToolCall(id,name,arguments)], finish_reason, usage, reasoning)`, `embed`, `pull`; text tool-call fallback
parser. Works with Ollama, llama-server, OnDevice LLM (iPad, Bearer key, port 11434), any local OpenAI-compatible API.
`agent/orchestrator.py: class Orchestrator(app)`: `submit(goal)->task_id` (background, one at a time), `run(goal)`,
`direct(line)` (slash commands, no model needed: /run /ps /cmd /open /url /ls /cat /mkdir /write /site /clone
/search /test /undo /stop /tools /install /health /help), offline natural-language fallback (rule-based Arabic+English
intents for: create file/folder with content, open program, list/read file, run command, build site) when no model,
`resume(task_id)`, `tasks()`, verification gate, final report built from real tool outcomes, `on_stop`.
Events: `task_status{task_id,status,verified}`, `task_step`, `assistant_message{task_id,text,final}`, `assistant_delta`.
`memory/store.py: class MemoryStore(app)` (Arabic-normalised FTS5, tasks persistence; reads projects table).
`skills/manager.py: class SkillManager(app)` + `skills/builtin/*` (website-builder, excel via openpyxl,
blender background scripts, github-workflow, windows-automation). Tools: memory_save, memory_search, task_list,
skill tools.

## E - UI, CLI, packaging, iPad, docs
`ui/server.py: class UIServer(app, host, port)` stdlib HTTP + SSE, token auth, Host/Origin checks, CSP; endpoints for
status, events (SSE), chat, approvals, stop/resume, terminal (sessions, shell, input, resize, kill, output),
commands, files, audit (+verify), undo, tasks, skills, models/config/offline, twin, projects, screenshots.
`ui/static/` chat, live terminal (xterm.js vendored, no CDN), file explorer, execution monitor, command log,
approvals, skills manager, undo, settings, STOP button. `cli.py` + `__main__.py`. scripts (run/test/bench .sh +
.ps1, fetch_third_party), packaging (PyInstaller, Inno Setup, CI), iPad setup, docs, third_party/repos.json.
