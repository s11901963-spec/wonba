# Persistent (background) Custom Agent runs on the public website

Written before the code, as this project's own rule requires. Scope: **only** the complaint actually raised — "I
have to stay on the website 24 hours or it rejects the request" — for Custom Agent runs (see
`docs/systems/web-custom-agents.md`). This is Part 1 of a larger "survive browser/app closure" idea; nothing here
tries to make a *desktop*-style long task (`run_command` against the user's own PC) survive a closed tab, because
that is physically impossible from cloud infrastructure (see section 2).

## 1. What exists today, and the exact gap

`docs/systems/web-custom-agents.md` already states the key fact: the Worker (`server/src/index.ts`) has no
filesystem or subprocess, so the only place a Custom Agent's tool calls were ever executed was the **visitor's own
browser**, inside `runProvider()`'s loop in `site/wonba-app.js`. That loop only exists while the tab is open — close
it, and the run stops existing, model call included. That is the literal mechanism behind the user's complaint.

This project already has a proven answer to "the Worker cannot execute something itself, so hand it to something
that can, and poll a status record" — the skills bridge (`docs/systems/web-skills-bridge.md`):
`POST /api/skills/request` fires a `repository_dispatch` to `.github/workflows/skill-acquire.yml`, which runs
`scripts/skill_acquire_ci.py` on a real, disposable GitHub Actions Ubuntu runner, and writes one JSON status record
the website polls (`GET /api/skills/status`). GitHub Actions runners do not care whether a browser tab is open. This
plan reuses that exact shape for Custom Agent background runs, with one addition explained below.

## 2. The hard physical boundary (restated in code and in the UI, not just here)

Nothing that runs on WONBA's own cloud infrastructure (a GitHub Actions runner, the Cloudflare Worker, its Durable
Object) can ever reach back into the *visitor's own personal computer* once the tab is closed — there is no
standing connection to their machine. So of the real, currently-registered tools (`TOOLS` in `wonba-app.js`):

- `run_command`, `start_process`, `stop_processes`, `open_path`, `system_info` only mean something against a real
  machine (the browser sandbox, or the desktop app over `S.eng`/`S.desk`) that the visitor is sitting at. A
  background run has no visitor sitting at anything. These tools **cannot** be offered in background mode, full
  stop — not "simulated", not "run against some other machine instead": refused.
- `check_website` and `preview_html` are defined, today, as "parse this HTML with the browser's own `DOMParser`"
  and "show this in WONBA's own preview pane" (`checkSite`/`preview` in `wonba-app.js`) — both are inherently a
  *visible UI action in a live tab*, not a background-able computation. Reimplementing a second, parallel HTML
  checker server-side just to claim a green checkmark on this list would be exactly the "quietly reimplements a
  different, weaker thing and calls it the same feature" dishonesty this project forbids, so these two are left
  **out** of background mode rather than faked.
- `list_files`, `read_file`, `write_file`, `make_folder`, `delete_path`, `skill_create`, `skill_list`,
  `create_website` are different: on the website today their effects already live in a small virtual store (the
  browser's `S.vfs`/`S.skills`, saved to `localStorage`) that is not "the visitor's computer" at all — it is already
  a sandboxed, named, keyable store of small text files. The *exact same shape* can honestly live in the Durable
  Object instead of `localStorage`, scoped to one background run, persisted exactly the way `custom_agents.ts`
  already persists an agent definition per `user_id`. Nothing about these eight tools' real meaning requires the
  visitor's own machine; a result written to this per-run store is real, inspectable and still there whenever the
  user comes back — which is the actual thing asked for.

So the boundary implemented here is exactly: **a Custom Agent is eligible for background mode only if every tool in
its allow-list is one of those eight** (`ELIGIBLE_BG_TOOLS`, defined once, in both `server/src/agent_runs.ts` and
`site/wonba-app.js`, kept in sync by comment, the same "two copies, kept honest on purpose" shape
`web-custom-agents.md` already uses for the tool catalogue). An agent whose allow-list includes even one
machine-only tool is simply never offered the "تشغيل في الخلفية" (run in background) checkbox — the UI says, in
plain Arabic, exactly which tool makes it ineligible and why (section 5) — and the server independently refuses a
background-run request for such an agent too (never only a client-side check), the same fail-closed shape the
existing per-call allow-list check already uses.

This also means background mode's `write_file`/`read_file`/etc. are **not** the same storage as a live tab's
`S.vfs` — a background run's files live in its own run record in the Durable Object, not in the browser that
started it. This is stated in the run's own UI, not left implicit: the result is "what the agent produced in its
own cloud workspace for this run", not "your browser's files changed while you were away".

## 3. Architecture chosen: GitHub Actions as the step-loop driver, the Worker+DO as the only place state lives

Two shapes were considered:

- **Durable Object Alarms** (`state.storage.setAlarm()` + an `alarm()` handler): the Worker's own `Store` class
  (`server/src/store.ts`) never calls `setAlarm` today, and nothing in this repository's test harness
  (`server/test/worker.test.mjs`, a real `wrangler dev` process) exercises one. Before ruling this out, it was
  actually tried, for real, in this sandbox: a small throwaway Durable Object (same SQLite-backed shape as
  `Store`, a separate `wrangler dev` instance, not this repository's own code) called `ctx.storage.setAlarm(Date.now()
  + 1500)` from one request and genuinely observed its `alarm()` handler run and write state ~1.5s later, read back
  by a second request (`no` immediately after scheduling, `yes:<real timestamp>` after waiting) — so the mechanism
  itself does work locally, not just "in theory". It was still not chosen for the loop driver, for a real, stated
  reason: an alarm only drives the *next tick* of a Durable Object, each a fresh, short Worker invocation under the
  Workers free-tier's own wall-clock-per-request limits — turning that into a multi-step, multi-minute agentic tool
  loop (calling a model, waiting for its answer, calling a tool, repeating) means re-deriving, inside the alarm
  handler, a second, separately novel continuation/retry machinery that nothing in this codebase has ever run before,
  on top of a mechanism that was only just verified today, in a throwaway sandbox, outside this project's own test
  suite. A GitHub Actions runner, in contrast, is one single long-lived process that can simply hold the loop in
  memory for its whole duration (minutes), exactly like `scripts/skill_acquire_ci.py` already does today, proven
  end to end against the live GitHub API (not only locally). Given a fully proven alternative already exists in this
  exact codebase, alarms were left unused for the loop driver — a choice between two working mechanisms, not a
  retreat from an untested one.
- **GitHub-Actions-bridge** (chosen): the identical, already-proven shape as the skills bridge. A GitHub Actions
  runner is a real, disposable Ubuntu VM that can run for hours unattended, is already wired up
  (`GH_DISPATCH_TOKEN`, already a documented secret name, reused — no new secret), and this repository already has
  two real, tested examples of exactly this pattern working end to end against the live GitHub API (section 4 of
  `web-skills-bridge.md`).

The one difference from the skills bridge: **the GitHub Actions runner here is only the loop driver (which model
message to send next, which tool call to make next) — it holds no state and writes no files of its own that matter.**
Every actual effect (the run's log, its small per-run workspace, its final result) is written to the Durable Object
through new Worker endpoints, because (section 2) that is the one place this project's existing bridge pattern
left state in a throwaway runner disk before (`web-skills-bridge.md` section 0's own postmortem on exactly that
mistake, fixed by committing to `main` instead) — here there is no `main`-worthy artifact to commit (a background
run's scratch files are not "a permanent part of WONBA" the way an acquired skill is), so the fix is to never let
the state exist only on the runner's disk in the first place: the runner calls back into the Worker for every
single effect, and the Worker is both the source of truth and the enforcement point.

### The pieces

1. **`server/migrations/0024_agent_runs.sql`** + **`server/src/agent_runs.ts`** (new): one table,
   `custom_agent_runs (user_id, id, agent_id, token, task, instructions, tools, status, log, workspace, skills,
   result, created, updated)`. `token` is a per-run random capability string generated at creation (18 random
   bytes, base36), known only to (a) the row itself and (b) the one `repository_dispatch` payload sent to start
   that run's Actions job — it is never returned to the browser, and the browser is never the thing that presents
   it; it exists purely so the one real, remote process allowed to drive this one run's state forward (that one
   Actions job) can authenticate itself without a new, long-lived, project-wide secret. `instructions`/`tools` are
   a **snapshot** of the agent's instructions/allow-list at the moment the run was created (so editing or deleting
   the agent definition afterward can never change what an in-flight run is allowed to do).
2. **New routes**, all under `/api/custom_agents/runs...`, mirroring the existing `/api/custom_agents` naming:
   - `POST /api/custom_agents/runs` (signed-in user; body `{agent_id, task}`): loads the caller's agent, refuses
     (400, plain Arabic, names the disallowed tool) if any tool in its allow-list is outside `ELIGIBLE_BG_TOOLS`;
     otherwise creates the run row, fires the `repository_dispatch` (event type `agent-run`, same GitHub API call
     shape `skills.ts`'s `requestSkill` already makes, same `GH_DISPATCH_TOKEN`), and replies with the run id at
     once (never waits for the run). If `GH_DISPATCH_TOKEN` is not configured, or GitHub refuses the dispatch
     call, the row is still created (so the honest "queued vs never dispatched" distinction is itself inspectable
     later) but its `status` is set to `dispatch_failed` and the reply says plainly that background execution is
     not configured yet on this deployment — never a silent "queued" lie.
   - `GET /api/custom_agents/runs` (signed-in user): the caller's own runs, newest first — the "الطلبات الجارية"
     listing.
   - `GET /api/custom_agents/runs/<id>` (signed-in user, owner-scoped): one run's status, log, workspace file
     names and final result.
   - `POST /api/custom_agents/runs/<id>/tool` (no session; authenticated by the run's own `token` in the body):
     the **real, server-side enforcement point** for this path, mirroring exactly what the per-call check inside
     `runProvider()` already does for the live-tab path: a tool name outside **both** the run's own snapshot
     allow-list **and** `ELIGIBLE_BG_TOOLS` is refused (`{ok:false,error:...}`, HTTP 200, fed back to the model
     exactly like any other tool failure — never a thrown 403, because the caller here is a trusted driver script,
     not an attacker to be bounced; the *model* is the untrusted actor whose tool call is being checked) and never
     executed. An allowed tool is executed for real against that run's own `workspace`/`skills` JSON columns
     (`list_files`/`read_file`/`write_file`/`make_folder`/`delete_path`/`skill_create`/`skill_list`/
     `create_website`, the last reusing the exact `index.html`/`style.css`/`script.js` template strings
     `site/wonba-app.js`'s `siteFiles()` already writes, ported once, verbatim, to TypeScript so the two never
     silently drift in what a "new website" contains).
   - `POST /api/custom_agents/runs/<id>/finish` (same token auth): marks the run `done` or `failed` with its final
     result text.
   - Per-run caps, enforced server-side (not just trusted to the runner script): at most 60 tool calls per run, at
     most 300 KB of combined workspace content, at most 200 log entries — past any of these a tool call is refused
     with a plain "تجاوز الحد" message, never silently truncated without saying so.
3. **`.github/workflows/agent-run.yml`** (new) + **`scripts/agent_run_ci.py`** (new): `repository_dispatch` on
   `agent-run`, same shape as `skill-acquire.yml`. The script is the loop driver only: it calls the **existing
   public** `POST https://wonba-api.s11901963.workers.dev/api/chat` (the exact same route the browser already
   calls, with the exact same request shape — reusing it rather than duplicating any model-calling code or any
   model-provider secret into GitHub Actions, which this task's rules explicitly ask for) with a system prompt
   built from the run's `instructions` plus a fixed sentence naming the allowed tools (mirroring `agentBlock` in
   `wonba-app.js`), and a `tools` schema filtered to the run's allow-list (a small, hand-kept Python mirror of the
   relevant entries of `SCHEMA` in `wonba-app.js` — the eight background-eligible ones only, commented as a mirror
   that must be kept in sync, same honesty note as section 2's `ELIGIBLE_BG_TOOLS`). For every `tool_calls` entry
   the model returns, the script calls `POST .../api/custom_agents/runs/<id>/tool` (never executes anything
   itself) and feeds the JSON result back as the tool message, the same loop shape `runProvider()` already uses.
   It stops at whichever comes first: no more `tool_calls`, 24 steps, or 10 minutes — then calls
   `.../finish`. A model request that itself fails (provider busy, network) is retried a small, fixed number of
   times before the run is marked `failed` with the real error text, never silently abandoned with no status
   change.

### What calling the public `/api/chat` from here means, honestly

This is the **same, already-public, unauthenticated route** any anonymous website visitor already calls, with the
same daily weighted budget (`server/src/index.ts`, `limits()`/`spend()`, keyed by the caller's IP for an anonymous
caller). A GitHub Actions runner's calls land on that same anonymous bucket, **shared across every background run
in flight at once**, because adding a second credential (an owner-key-equivalent GitHub Actions secret) to make
background runs bill as unlimited was deliberately not done here: it would mean *every* background run, for every
user, draws from the project owner's own paid/elevated quota with no per-run or per-user ceiling of its own beyond
the caps in section 3 above, which is a bigger, separate decision than this task asked for. **This is a real,
stated capacity limit, not a bug**: several background runs active at once, or a popular feature, can exhaust the
shared anonymous daily budget faster than live chat traffic alone would, causing some runs to fail on a model call
with the same plain "busy, try later" message any visitor already sees today. See section 7 for the one-line fix
available to the project owner if this turns out to matter in practice.

## 4. Tool-eligibility boundary (the precise list, restated plainly)

From the real, currently-registered `TOOLS` catalogue in `site/wonba-app.js`:

| Tool | Eligible for background mode? | Why |
|---|---|---|
| `list_files` | yes | reads the run's own per-run workspace (DO-backed), not the visitor's disk |
| `read_file` | yes | same |
| `write_file` | yes | same |
| `make_folder` | yes | same |
| `delete_path` | yes | same |
| `skill_create` | yes | writes into the run's own per-run `skills` store, same shape as the browser's `S.skills` |
| `skill_list` | yes | reads the same |
| `create_website` | yes | writes the same three starter files into the run's own workspace |
| `check_website` | **no** | its real meaning is "parse with the browser's own `DOMParser`" — not reimplemented server-side to avoid a second, divergent checker (section 2) |
| `preview_html` | **no** | its real meaning is "show in WONBA's own preview pane" — inherently a live-tab UI action |
| `run_command` | **no** | only means something against a real machine a visitor is sitting at |
| `start_process` | **no** | same |
| `stop_processes` | **no** | same |
| `open_path` | **no** | same |
| `system_info` | **no** | same |

## 5. UI (Arabic, honest about the boundary at the moment it matters)

In the "تشغيل" (run) panel for a Custom Agent (`caRunBox` in `site/app.html`/`wonba-app.js`):

- If every one of the agent's allowed tools is in the eligible list above: a checkbox, "تشغيل في الخلفية (يستمر
  العمل حتى بعد إغلاق الصفحة)", unchecked by default (today's live-tab behavior stays the default, unchanged). When
  checked and run, the site calls `POST /api/custom_agents/runs`, shows the real run id, and a short note: "هذا
  يعمل الآن على خادم مستقل عن هذه الصفحة؛ تابعه من «الطلبات الجارية» أدناه أو بالأمر `/agentstatus <المعرّف>` — قد
  يستغرق دقائق، لا ثوانٍ."
- If not every tool is eligible: no checkbox at all; instead a short, specific line naming the exact disallowed
  tool(s) by name and saying plainly: "هذا الوكيل يستخدم أداة (<اسم الأداة>) لا تعمل إلا وأنت أمام جهازك، فلا يمكن
  تشغيله في الخلفية — فقط أثناء بقاء الصفحة مفتوحة." Never a vague "not supported".
- A new "الطلبات الجارية" list under the Custom Agents tab: the signed-in user's own background runs (agent name,
  task text, status, last update), each with a "تحديث" (refresh) button calling `GET
  /api/custom_agents/runs/<id>` and showing the real log/result once `done`/`failed`.
- `/agentstatus <id>` slash command, same UX family as `/skillstatus` (`HELP_AR` gets one more line).

## 6. What was actually verified vs. what was not (fill in honestly as work proceeds; do not round up)

See the final hand-back message for the concrete, line-by-line list: what `node --test` (`server/npm test`, a real
`wrangler dev` + its Durable Object SQLite) actually exercised, what `npx tsc --noEmit` confirmed, what was only
read and reasoned about, and which live dependencies (the deployed Worker, the real GitHub API, a real
`repository_dispatch` run) could not be exercised from this sandbox and are therefore not claimed to work beyond
"the code and the locally-run tests say it should."

## 7. What the project owner can still decide (not blocking, not assumed)

1. **Whether to raise background runs out of the shared anonymous budget** (section 3's capacity note) by adding a
   second Cloudflare Worker secret the Actions runner also holds (e.g. a repository secret, name only, such as
   `WONBA_API_OWNER_KEY`, holding the *same value* as the existing `OWNER_KEY` Worker secret) so
   `scripts/agent_run_ci.py` can send `x-owner-key` on its `/api/chat` calls and bill as unlimited instead of
   anonymous. This was left undone because it is a real, separate trade (every background run would then draw on
   the owner's own unlimited quota with only this plan's per-run caps as a ceiling) that the project owner should
   make deliberately, not something this task's narrow complaint ("let my run keep going") requires by itself.
2. Same as the skills bridge: `GH_DISPATCH_TOKEN` must already be set as a Cloudflare Workers secret for
   background runs to actually dispatch (reused, not a new secret) — until then `POST /api/custom_agents/runs`
   creates the row but reports `dispatch_failed` plainly, exactly like `requestSkill`'s existing `503` today.
