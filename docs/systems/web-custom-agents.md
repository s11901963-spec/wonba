# Custom Agents on the public website (plan, written before the code)

Owner of this part: `server/src/custom_agents.ts` (new) + a small hook in `server/src/index.ts` and
`server/migrations/0023_custom_agents.sql` + `server/src/store.ts` (server side, Durable Object SQLite), and
`site/app.html` + `site/wonba-app.js` (client side). Status words below: WORKING (run and tested), PARTIAL,
MISSING, NOT POSSIBLE HERE (with the reason). Nothing is claimed working unless it was actually run.

## 1. What already exists (read before designing anything)

- **Desktop**: `wonba/agent/custom_agents.py` + `wonba/agent/tools.py` (`ctx.extra["allowed_tools"]` checked inside
  `ToolExecutor.execute` before any risk/approval/handler call) + `wonba/agent/orchestrator.py`
  (`Orchestrator.run_custom`) + `wonba/ui/server.py` (`/api/custom_agents...`) + `wonba/ui/static/{index.html,app.js}`
  (see `docs/systems/custom-agents.md`). A custom agent there is `{id, name, instructions, tools, budget_level,
  hours}`; running it builds one real `Orchestrator` task whose tool schemas and whose every tool call (even if the
  model tries something else) are restricted to `tools`, inside the engine's own Python process on the user's
  computer, which has a real filesystem and can run subprocesses.
- **The website is a fundamentally different execution shape.** `server/src/index.ts` is a Cloudflare Worker: no
  filesystem, no subprocess, no persistent process per user — it already proves (`handleChat`/`models.ts`) that it
  *can* make one LLM call and return the reply, and (`store.ts`, a Durable Object's own SQLite) that it can keep
  small per-user rows, the same way `conversations.ts` already does for signed-in people's chat history. What the
  Worker **cannot** do is execute a tool call itself (`open_path`, `run_command`, `write_file`, ...): on the website
  those tools (`site/wonba-app.js`, the `T` object, ~line 226 onward, and the `TOOLS`/`SCHEMA` catalogue built from
  it) run **in the visitor's own browser** — either against a small in-memory/localStorage "virtual" filesystem
  (`S.vfs`), against the real desktop app over `S.eng` (the local bridge at `http://127.0.0.1:8765`, see
  `connectEngine`), or (for `run_command`/`start_process`/`system_info`) against the full desktop shell when the
  page is opened inside the installed WONBA app (`S.full`, `S.desk.*`). **The agentic tool loop itself
  (`runProvider` in `wonba-app.js`, ~line 556) already runs entirely in the browser too**: it calls the model
  through `/api/chat` (or the user's own OpenAI-compatible endpoint), reads back `tool_calls`, and for each one
  calls `T[name](args)` directly — there is no server-side tool dispatcher to extend on the website, because none
  exists today; the one that exists lives in the browser's own closure.

  This matters for the "allow-list enforced even if the model tries" security property asked for: on the website
  the *one real place a tool call is ever turned into an action* is that `for (const c of calls) { ... T[name](args)
  ... }` loop inside `runProvider`. So that is where the restriction has to be checked for it to be real, exactly
  the way `ToolExecutor.execute()` is the one real place on desktop. A server-side "run" endpoint that itself
  tried to execute tools would either (a) be fake (claim to run a tool with no filesystem to run it against), or
  (b) have to re-implement the whole browser-only execution surface inside the Worker, which contradicts the
  product's own architecture (this Worker never touches a visitor's computer). Neither is honest, so this plan
  does **not** add a server-side "run" endpoint.

## 2. What "custom agent" means on the website

A stored definition only, same shape philosophy as desktop, kept on the signed-in user's account (same scoping
as `conversations.ts`: everything keyed by `user_id`, one person never sees another's):

```
{id, name, instructions, tools: [tool_name, ...], created, updated}
```

- `tools` is chosen from the **real, currently-registered** client-side tool catalogue (`TOOLS` in `wonba-app.js`:
  `list_files`, `read_file`, `write_file`, `make_folder`, `delete_path`, `run_command`, `start_process`,
  `stop_processes`, `open_path`, `system_info`, `create_website`, `check_website`, `preview_html`, `skill_create`,
  `skill_list`, plus the smaller extras pushed onto `TOOLS` later in the file) — never a hand-written/fake list,
  the same honesty rule the desktop plan already states. A custom agent can only ever **narrow** this set; it can
  never add a tool, and every tool call still goes through the website's existing risk classifier
  (`classify`/`guardRun`, the same "ask the user before anything destructive" gate every other path already uses)
  — a custom agent's allow-list is an *extra* restriction layered in front of that gate, never a way around it.
- No `budget_level`/`hours`: the website's task loop already has its own fixed step ceiling
  (`maxSteps` in `runProvider`, 40 or 150 for an explicit long task) and no multi-hour background scheduler exists
  on the client (the tab would have to stay open; there is no server-side worker process to run it unattended).
  This is a real, acknowledged scope cut versus desktop's `"long"` budget level, not a silent omission.
- Running an agent means: the existing `runProvider(text, provider, bubble)` loop runs exactly as it does for any
  other task, except (a) the system prompt is built from the agent's `instructions` instead of the general WONBA
  system prompt, and states the exact allowed tool list (UX only — it stops the model from even trying), (b) the
  tool schemas (`toolSpec`) sent to the model are filtered down to the agent's `tools`, and (c) — **the actual
  enforcement point** — inside the per-call loop, before `T[name](args)` is ever invoked, the name is checked
  against the agent's allow-list and denied (`{ok:false, error:"tool '<name>' not allowed for this custom agent"}`,
  fed back to the model exactly like any other tool failure, no handler call) if it is not in it, the same fail-closed
  shape as `ToolExecutor.execute`'s check on desktop, and it runs even if the model never saw that tool offered
  (`toolSpec` filtering is UX; this check is the real gate, so a model that free-forms a disallowed `tool_calls`
  entry anyway is still refused).

## 3. Design

### Server (`server/src/custom_agents.ts`, new; small hook in `index.ts`)

Mirrors `conversations.ts`'s shape (same `Db`/`Stmt`, same per-`user_id` scoping, same `z` validation style):

- `CREATE TABLE custom_agents (user_id INTEGER, id TEXT, name TEXT, instructions TEXT, tools TEXT /* JSON array */,
  created INTEGER, updated INTEGER, PRIMARY KEY (user_id, id))` — migration `0023_custom_agents.sql`, registered in
  `store.ts`'s `MIGRATIONS` list like every migration before it.
- `handleCustomAgents(req, db, path, caller, h)`, routed from `index.ts` next to `handleConversations`, for:
  - `GET /api/custom_agents` — list the caller's agents (id, name, instructions, tools, created, updated) +
    `available_tools`: the real names the client says it has (sent by the client in the request, since the Worker
    has no browser and cannot know the catalogue itself — see "what `available_tools` really is" below).
  - `POST /api/custom_agents` — create (name 1-80 chars, instructions 1-4000 chars, tools: array of up to 40
    strings matching `^[a-z][a-z0-9_]{0,39}$`, each checked against the `known` list the client sent — a tool name
    the server has never heard of before is accepted anyway (it is just a label kept on the row; the client enforces
    membership against the *real* catalogue at run time, which is the one place that matters), limits: 30 agents
    per account, mirroring `LIMITS.conversations`'s style).
  - `GET /api/custom_agents/<id>`, `POST /api/custom_agents/<id>/update`, `POST /api/custom_agents/<id>/delete`.
  - No `/run`: see section 1 for why.
- Why accepting any client-claimed tool name instead of a hardcoded server-side list: the Worker is not the
  authority on what tools exist in a given build of the website (that catalogue lives and changes in
  `wonba-app.js`, which the Worker never loads or executes) — so the server stores names as opaque strings
  (format-checked, not meaning-checked) and the **browser**, which does own the real `TOOLS` table, is the only
  place that can and does check membership before ever calling `T[name]`. This is stated plainly in the code
  comment, not hidden.

### Client (`site/wonba-app.js` + `site/app.html`)

- A new nav tab `data-t="agents"` → "الوكلاء المخصصة" (same Arabic label the desktop tab already uses, no emoji,
  matching this site's plain nav-button style), with: a list of the signed-in user's agents (name, instructions
  preview, tool count, run / edit / delete buttons), a create/edit form (name, instructions textarea, a checkbox
  list built from the real `TOOLS` array — `name` + its `description`, LTR-isolated like the existing tool picker
  fix for desktop, `d13f20a`), and a small run panel (message box → result, reusing the same message-rendering
  helpers the chat tab already has, `mdToHtml`/`addMsg`-style).
- Signed-in only (`authSession()`/`lsGet("wonba.session")`, same gate `conversations.js` already uses): an
  anonymous visitor sees a short note instead of the form, same tone as `conversations.ts`'s own 401 message.
- The site also has a second, independent navigation shell (`site/assets/shell.js`, five groups on a rail,
  `tests/test_shell.py`) that is not derived from `app.html`'s own `<nav>` — it has its own hardcoded `GROUPS` list
  mapping a route (`mind/agents`) to a section id (`#agents`) via `show(part)`. The new tab is added there too, as
  a part of the `"mind"` group (`العقل`, next to `skills`), and `tests/test_shell.py`'s rail-row count (a real,
  counted assertion, not a guess) is updated from 18 to 19 with the same "+1: ..." comment style the previous entry
  already used.
- `caRun(agent, text)`: resolves the current provider (`curProv()`), then calls a **new parameter** on
  `runProvider` — `runProvider(text, p, bubble, { systemPrefix, allowedTools })` — instead of duplicating the whole
  tool loop. `systemPrefix` replaces the normal `sys()` system prompt with the agent's instructions (plus a short,
  fixed line stating the allowed tools, so the model does not even try the others); `allowedTools`, when given, is
  a `Set<string>` that (a) filters `toolSpec` down to just those tools before it is sent to the model and (b) is
  checked, tool call by tool call, immediately before `T[name](args)` would run — a name outside the set is refused
  with `{ok:false, error:...}` fed back as the tool result, exactly like an unknown tool name already is, and
  `T[name]` is never called. This is additive: calling `runProvider` the old way (no fourth argument) behaves
  exactly as before, so the ordinary chat/task path is untouched.

## 3b. Smaller, secondary addition: a real skills list on the website (`/skills`)

Separate from Custom Agents, and smaller: the website only ever had the text commands `/skill <description>` and
`/skillstatus <id>` (`site/wonba-app.js`, `skillRequest`/`skillStatusCheck`), which ask the real skill-acquisition
bridge to *add* a skill — there was no way to see what WONBA can already do. `server/src/skills.ts` gets one more
function, `builtinSkills()`: a plain `GET https://api.github.com/repos/<repo>/contents/wonba/skills/builtin?ref=main`
(the GitHub Contents API, a Worker can call it directly, no git/subprocess needed), returning the real directory
names only (filtered to `type === "dir"`), cached 5 minutes in module memory. Routed as `GET /api/skills/list`. The
client gets a `/skills` command (and a `HELP_AR` line) that prints that real list. This is read-only and does not
touch the skill-acquisition engine or the GitHub Actions bridge at all.

## 4. What was actually verified vs. not (filled in after the code — do not claim more than this)

See the final hand-back message for the concrete list (local code read-through vs. anything actually executed,
e.g. `node --test` in `server/`, which runs a real `wrangler dev` + its Durable Object SQLite, and `pytest` against
a real headless Chrome for `site/assets/shell.js`). The live Cloudflare Worker and the live GitHub Pages site are
unreachable from this sandbox (network denied) and are not claimed to work merely because the code reads correctly.
`GET /api/skills/list`'s one live dependency, `api.github.com`, was itself not reachable from inside the local
`wrangler dev`/workerd process in this sandbox during this work (`raw.githubusercontent.com`, used by the older
`/api/skills/status`, was reachable from the same process) — the new server test reports this plainly
(`(skipped: GitHub was not reachable from this test run: 502)`) instead of asserting a result either way; the code
path itself (request shape, caching, filtering to `type === "dir"`) was exercised against the real GitHub API
directly from a plain `curl` in this sandbox (200, real directory listing), just not through `wrangler dev`.

## 5. Update: background ("persistent") runs

Section 2 above said "No `budget_level`/`hours`: ... no multi-hour background scheduler exists on the client (the
tab would have to stay open)". That gap (the exact complaint that closing the tab kills an in-progress Custom
Agent run) is now closed for the subset of agents whose tools make this honest — see
`docs/systems/web-persistent-agent-runs.md` for the full design, the precise tool-eligibility boundary, and what
was verified. Nothing above this section was changed by that work.
