# System: Custom Agents (user-defined agents, built on the real orchestrator)

Owner of this part: `wonba/agent/custom_agents.py` (new), with small, additive hooks into `wonba/agent/tools.py`,
`wonba/agent/orchestrator.py`, `wonba/app.py`, `wonba/core/db.py`, `wonba/ui/server.py` and
`wonba/ui/static/{index.html,app.js}`. This file is the plan written before coding, then the reference for the
functions other parts call. Status words: WORKING (runs and is tested), PARTIAL, MISSING, NOT POSSIBLE HERE (with the
reason). Nothing below is claimed working unless it was actually run with `pytest`/`unittest` in this worktree.

## 1. What already existed (inspected on `agent-customagents`, based on `origin/main` @ f409397)

WONBA already has a full, tested agent core in `wonba/agent/`:

- `tools.py`: `Tool` (name, description, JSON-schema parameters, handler, `assess` risk function, `group`,
  `platforms`, `network`), `ToolRegistry` (register/get/list, filterable by group/platform/offline), `ToolExecutor`
  (validates args, runs the tool's risk `Assessment`, asks `app.approvals` for a decision, executes, redacts,
  records to `app.audit`, emits `tool_start`/`tool_end` events). This is the **single** place every tool call in
  WONBA goes through, whoever is calling it (chat agent, Genesis, Project Engine, offline intents, direct `/commands`).
- `orchestrator.py` (`Orchestrator`): the model-driven tool loop for one task — builds a system prompt
  (`prompts.system_prompt`), picks a tool subset (`_select_tools`, by keyword group hints, there are too many tools to
  always send all of them to a small model), lets the model call tools through `ToolExecutor`, requires a real
  verification step after any file/system change (`_needs_verification`), and produces a report built only from real
  tool outcomes (`_report`, `report_text`) — never from the model's unverified claims. Also handles offline intents
  (`intents.py`, regex-based, no model needed) and direct `/commands`.
- `budget.py`: `plan(goal, settings)` turns a goal into `{"long", "hours", "max_steps", "deadline"}` — a normal task
  gets `agent.max_steps` steps; a task that asks for "اشتغل عليها 10 ساعات" / "work on this for 10 hours" (or generic
  "طول الليل" / "all night" phrasing) gets an hours-based deadline instead, capped by `agent.max_hours`. `over(budget)`
  tells the loop when the deadline passed.
- `genesis.py` (`Genesis`): goal → model plan with a proof per task → user approval (`start()`) → autonomous run on
  the persistent Project Engine (`pm.py`) within a time budget, pausable/resumable, with a fact-only report and an
  `improve()` step. This is the existing "build me a whole project" feature; it is a different shape from what was
  asked here (one standing, user-named, reusable agent with a *fixed, user-chosen tool subset*, invoked by name from
  chat), so Custom Agents is a new, smaller module that *reuses* `Orchestrator`/`ToolExecutor`/`budget.py` rather than
  copying or replacing any of this.
- `wonba/core/db.py` (`DB`): a tiny SQLite wrapper (`execute`, `query`, `one`, `kv_get`/`kv_set`) with a fixed
  `SCHEMA` string run once at startup (`CREATE TABLE IF NOT EXISTS ...`). Modules that need their own table add it
  the same way `genesis.py` uses `kv_get`/`kv_set`, or (like `tasks`/`projects`/`memories`) get a real table in
  `SCHEMA`.
- `wonba/app.py` (`App`): builds every subsystem in a fixed `MODULES` list (attr, module path, class name); a module
  that fails to import does not crash the app (`module_errors`); after construction, every module with
  `register_tools(reg)` is called once to add its tools to the shared `ToolRegistry`.
- `wonba/ui/server.py` + `wonba/ui/static/{index.html,app.js}`: a small stdlib HTTP server (`@route(method, pattern)`
  handlers returning JSON) and a single-file desktop UI with tabs (chat, 🚀 Genesis, memory, models, ...). Genesis's
  routes (`/api/genesis...`) and its tab are the closest existing pattern for a new "create → list → run" feature.

No custom-agent concept (named, user-authored, tool-restricted, reusable agent) existed anywhere in the repo before
this change — confirmed by `grep -ri "custom.agent" wonba/ server/ site/` returning nothing before this work.

## 2. What "custom agent" means here, precisely

A Custom Agent is a **stored definition**, not a new execution engine:

```
{id, name, instructions, tools: [tool_name, ...], budget_level: "normal"|"long", hours: float|None, created, updated}
```

- `name`: chosen by the user, used to look the agent up from chat ("استخدم وكيل كذا عشان...").
- `instructions`: free text the user writes — what this agent is for and how it should behave. Injected as part of
  the system prompt when the agent runs (on top of WONBA's own safety rules in `prompts.SYSTEM`, which are **never**
  removed or weakened for a custom agent).
- `tools`: a subset of the names in the **real**, currently-registered `ToolRegistry` (`app.tools.list(...)`), chosen
  at creation time from an endpoint that returns the actual tool catalogue — never a hand-written/fake list. A
  custom agent can only ever **narrow** what WONBA's owner can already do; it can never add a tool, a risk category,
  or an approval bypass that does not already exist in `tools.py`/`core/risk.py`.
- `budget_level`: `"normal"` (the ordinary `agent.max_steps` loop) or `"long"` (an explicit hours budget via
  `budget.py`, same mechanism Genesis/the main agent already use for "work on this for N hours").

Running a custom agent means: build one `Orchestrator` task whose system prompt is the agent's instructions (plus
WONBA's base rules) and whose tool schemas sent to the model are restricted to the agent's `tools` — **and** whose
every tool call is checked again at execution time against that same list, inside `ToolExecutor.execute()` itself, so
restriction holds even if the model (or a bug) tries to call something else. This is the one new mechanism added to
`tools.py`: an optional `ctx.extra["allowed_tools"]` set, checked before risk/approval/execution, mirroring the
already-existing `ctx.extra["assess_extra"]` / `["summary_prefix"]` hook convention used by desktop/screen control.
Everything else (approvals, risk assessment, audit log, redaction, undo journal) is the existing, unmodified
`ToolExecutor` path.

## 3. Design / functions exposed

### `wonba/agent/tools.py` (small hook, existing contract)

- `ToolExecutor.execute(...)`: before validating args, if `ctx.extra.get("allowed_tools")` is a set and the tool name
  is not in it (and is not `task_done`), return `ToolOutcome(..., ok=False, status="denied",
  error="tool '<name>' is not allowed for this custom agent")` — no handler call, no risk assessment needed. This is
  the actual enforcement point; everything above it (the model, `_select_tools`) is just UX (which tools are
  *offered*), this is what makes the restriction *real*.

### `wonba/agent/orchestrator.py` (small hooks, existing loop)

- `Orchestrator.run_custom(agent: dict, allowed_tools: list[str], message: str, task_id=None) -> dict`: builds a task
  the same way `run()`/`submit()` do, but:
  - sets `task["custom_agent"] = {"name": ..., "tools": allowed_tools}` so `_call()` passes
    `ctx.extra["allowed_tools"]` through to `ToolExecutor`.
  - pre-seeds `task["messages"]` with a system message = `prompts.system_prompt(app, [agent_block])` where
    `agent_block` states the agent's name, its user-written instructions, and the exact allowed tool list (so the
    model does not even try disallowed tools) — then runs it exactly like any other task (`_execute` →
    `_llm_loop`/`_offline`/`_direct`, unchanged).
  - for `budget_level == "long"`, sets `task["budget"]` directly from `budget.py`'s own shape (same dict `_llm_loop`
    already understands) instead of relying on `budget.plan()` guessing hours from free text.
- `Orchestrator._select_tools` / `_call`: when `task.get("custom_agent")` is set, the schemas sent to the model are
  exactly the agent's allowed tools (+ `task_done`), and `ctx.extra["allowed_tools"]` is passed to every tool call for
  that task.

### `wonba/agent/custom_agents.py` (new module, registered in `app.py`'s `MODULES`)

- `CustomAgents(app)`: creates its own `custom_agents` SQLite table (`CREATE TABLE IF NOT EXISTS`, same pattern as
  other modules' private tables) on construction.
- `available_tools() -> list[dict]`: the real, current tool catalogue (`name`, `description`, `group`, `categories`)
  from `app.tools.list(...)` — this is what the creation UI/endpoint must use, never a hard-coded list.
- `create(name, instructions, tools, budget_level, hours=None) -> {"ok": bool, "id"|"error"}`: validates the name,
  the instructions, that `budget_level` is one of `("normal", "long")`, and that every requested tool name is
  currently a real, registered tool (`unknown tool(s): [...]` otherwise) and non-empty.
- `list()`, `get(id)`, `find_by_name(name)`, `update(id, **fields)`, `delete(id)`: CRUD over the table, with the same
  tool-name re-validation on update.
- `run(id, message, task_id=None) -> dict`: loads the stored agent, **re-intersects** its stored tool list with the
  tools that actually exist right now (`self._valid_tool_names()` — a tool can disappear between WONBA versions; a
  stale agent must never silently gain capability, so a missing tool is just dropped, not treated as "allow all"),
  and calls `app.agent.run_custom(...)`.
- `register_tools(reg)`: adds two tools to the shared registry so the **existing** chat orchestrator (not a new NLU
  layer) can invoke a custom agent by name:
  - `custom_agent_list`: lists the user's agents (so the model can tell the user what exists / ask which one).
  - `custom_agent_run(name, message)`: looks the agent up by name and calls `CustomAgents.run(...)`. This is how
    "استخدم وكيل كذا عشان يسوي كذا" ends up actually running the named agent — the main chat loop is itself an
    `Orchestrator` loop with tool-calling, so it picks this tool like any other, with no new intent parser.

### UI (desktop app only — see §5 for what is honestly NOT done)

- `wonba/ui/server.py`: routes `GET /api/custom_agents` (list + available tools for the picker),
  `POST /api/custom_agents` (create), `GET /api/custom_agents/<id>`, `POST /api/custom_agents/<id>` (update),
  `POST /api/custom_agents/<id>/delete`, `POST /api/custom_agents/<id>/run`. POST-based update/delete (not
  PUT/DELETE) matches the existing pattern in this file (e.g. `/api/memory/items/<id>/correct`,
  `/api/memory/items/<id>/delete`), so the hook into this shared file is a handful of lines, not a new convention.
- `wonba/ui/static/index.html` / `app.js`: one new tab "🧩 الوكلاء المخصصة" (Custom Agents) next to the existing
  🚀 Genesis tab, same visual pattern: a creation form (name, instructions textarea, a checkbox list built from the
  real `/api/custom_agents` tool catalogue — not a static list in the HTML, budget level + hours), and a list of
  existing agents with Run / Edit / Delete.

## 4. Tests (`tests/test_custom_agents.py`)

Following the repo's existing test style (`tests/helpers.make_app`, real subsystems, only the human approver is
faked): create an agent, prove the tool restriction is enforced **at actual execution**, not just hidden from a
picker (an agent created without `fs_write` must get a real `denied` `ToolOutcome` if something tries to call
`fs_write` for it — tested by calling the orchestrator/executor directly with that task, not by inspecting the UI),
update/delete, and a real run of an agent that is allowed to use `fs_write` that actually writes a file to disk and
is verified by reading it back.

## 5. Honest status / limits (fill in truthfully once the code exists — do not claim anything not actually run)

- Website (`site/`, `server/`): **not implemented in this change** beyond, at most, a tiny link/hook if one can be
  added without restructuring files owned by other agents (see the restriction list in the task brief: `site/app.html`,
  `site/wonba-app.js`, `server/src/index.ts` get at most one additive line each, and only if it does not risk breaking
  something already working there). The feature is primarily a **desktop app** (`wonba/ui`) feature, like Genesis.
- Tool restriction is enforced at the `ToolExecutor` level (real), but it does not retroactively protect a tool that
  is already mid-execution; it only blocks disallowed tools from starting.
- A custom agent's time budget reuses `budget.py`; "long" mode still respects `agent.max_hours` and the global stop
  button exactly like every other task (see `orchestrator.py`'s existing stop/approval handling) — no separate
  unattended execution path was built.
