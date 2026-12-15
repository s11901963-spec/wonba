# Showing the real steps of a Custom Agent run as a numbered checklist

Written before the code, as this project's own rule requires. Scope: the owner watched a Custom Agent run and
wants to **see** its real progress as it happens — a numbered, vertically-stacked checklist where each item lights
up only when a real step actually completes — for both run modes that already exist
(`docs/systems/web-custom-agents.md`, `docs/systems/web-persistent-agent-runs.md`). This is a UI/observability
layer on top of those two systems; it adds **no new kind of step**, it only surfaces steps that were already
really happening, and in one place (the background log) increases nothing because the log already is fine-grained
enough — see section 2.

## 1. What already happens, step by step, in each mode

**Foreground** (`runProvider()` in `site/wonba-app.js`, the loop used by `caRun()`): each iteration of its
`for (let step = 0; step < maxSteps; step++)` loop is one real model turn — a real HTTP round trip to the model,
whose response either contains tool call(s) or a final answer. Inside that same iteration, the `for (const c of
calls)` loop executes (or refuses, at the exact `if (allowed && !allowed.has(name))` / `if (!T[name])` gate) every
real tool call one at a time, synchronously, before moving on. These are **already discrete, already-happening**
events; nothing about them is invented by adding a checklist. So "a step", in foreground mode, is one of:
- a model turn returning (with or without tool calls) — label: "خطوة `<n>`: رد من النموذج"
- a real tool call that actually executed, successfully or not — label naming the real tool,
  e.g. "تنفيذ: `write_file`" (done/error state reflects the real `ok`/`error` the tool call actually returned)
- a tool call refused by the allow-list gate (same label, shown as a failed step, never hidden) — this is a real,
  already-enforced rejection, not a cosmetic failure
- the final step: the loop returns a result with no further tool call — label: "اكتمل"

**Background** (`server/src/agent_runs.ts` + `scripts/agent_run_ci.py`): `agent_run_ci.py`'s own step loop calls
`POST /api/custom_agents/runs/:id/tool` once per real tool call the model makes, and `handleAgentRuns` appends
**exactly one log entry per that call** — `appendLog(row.log, { kind: "tool", name, ok, error })` — before ever
returning the tool's result back to the CI script. This is already "one row per real tool call", not a coarser
start/done granularity. The run's `status` column (`queued` → `running` → `done`/`failed`/`dispatch_failed`) adds
three more real, already-persisted lifecycle transitions outside the tool-call log. So "a step", in background
mode, is one of:
- the run being accepted and dispatched to a GitHub Actions runner — label: "إرسال الطلب" (done once the run row
  exists with a `run_id`, shown as failed if the create call returned `dispatch_failed`)
- each `{kind:"tool", name, ok, error}` log entry, in the order the log already stores them — label naming the
  real tool, same as foreground
- the `{kind:"finish", status}` log entry / the run's final `status` — label: "اكتمل" or "فشل" with the real
  `result` text shown underneath

## 2. Decision: reuse existing granularity, no backend change needed

Per the task's two honest choices: **(a)** is not needed here, because the background log already stores one row
per real tool call (see the `appendLog` call inside the `toolM !== null` branch of `handleAgentRuns`, which runs
once per `/tool` request — i.e. once per real tool call the CI script makes). There was no coarser "only
start/done" granularity to fix. The one real gap was that nothing on the client **read** this already fine-grained
structure incrementally for display — `caLoadRuns()`/the run's "تحديث" button only ever showed the latest
`status` and the tail of `result`, discarding the per-step `log` the server already returns. This plan's only
server-facing change is therefore: keep sending `log` in `wireRun()` (already done, unchanged) and have the
client actually render it, polling the already-existing `GET /api/custom_agents/runs/:id` endpoint — no endpoint
shape change, no new column, no new log entry kind.

No invented phases (no "جاري التفكير...", no fake percentage, no fixed-size checklist padded to look busier than
the real log) are added anywhere in this feature.

## 3. UI

Both modes render through one shared function, `caRenderChecklist(container, steps, {live})`, where `steps` is an
array of `{ label, state }` (`state` ∈ `done | active | error | pending`) built directly from the real events above
— never from a guessed total step count. The list grows as real steps arrive; there is no pre-drawn "step 4 of 7"
placeholder for a step that has not happened yet, because the total is not knowable in advance (the model decides
how many tool calls it needs). The last rendered item is always either `active` (more may follow) or `done`/`error`
(the run finished).

- Foreground: a `<ol class="ca-steps">` is created right under the "`…يفكر`" bubble when `caRun()` starts, and
  `runProvider()` is given a new `opts.onStep(event)` callback (default no-op, so every other caller of
  `runProvider` — plain chat, `[[TASK]]` flows — is unaffected). `caRun()`'s `onStep` appends one `{label, state}`
  to a local array and re-renders the `<ol>` after every real event, so it updates with no network poll (it is
  the same process already running the loop).
- Background: while `caRunBox`/the "الطلبات الجارية" list is open, `caLoadRuns()` keeps its existing list but adds,
  for any run with `status` in `queued`/`running`, a `<ol class="ca-steps">` built from that run's `log` array
  (fetched via the existing per-run GET, already returning `log`), polled every 4 seconds for runs that are still
  in flight (stops polling once `status` is `done`/`failed`/`dispatch_failed`) — reusing the "تحديث" button's
  existing `caApi("GET", ...)` call, just applied on a timer and rendered as a checklist instead of one status
  line.

Visual language: matches `site/assets/tokens.css` — `--card`/`--panel` background, `--line`/`--line2` hairlines,
`--ink`/`--ink2`/`--mute` text roles, `--accent`/`--accent-text` only for the active step's marker and the done
checkmark, `--ok`/`--bad` for finished/errored steps, `--mono` for the tool name inside a label, `--r-card` radius.
No new colors are introduced.

## 4. Tests

- Server: extend `server/test` to create a run, call `/tool` twice with two distinct tool names, then assert the
  owner-diagnostic `GET /api/custom_agents/runs/:id` (or the user-facing GET) returns a `log` array of length 2
  (plus the eventual `finish` entry) **in order**, each with the real `name`/`ok` it was called with — i.e. the
  checklist's data source is verified end to end against the real Durable Object, not a mock.
- Client: `site/wonba-app.js` has no existing test harness (checked `package.json` at the repo root and under
  `server/`, and `tests/` — the latter is this project's Python suite for the desktop app and CI scripts, not a JS
  harness for the public site's browser script). Rather than inventing a new JS test framework for one function,
  `caRenderChecklist` and the `onStep` event shapes are written as small, pure functions with no DOM/network
  dependency beyond the container element, and are verified by a short Node script (run with `node`, no browser)
  that `require`s/evals the relevant section of `site/wonba-app.js` in isolation and feeds it synthetic but
  realistically-shaped events (the same `{kind, name, ok, error}` shapes `runTool`/`appendLog` really produce) —
  see the verification notes in the final report for exactly what this covered and what it did not (real
  rendering in an actual browser, matching the project's established "no live Worker/site reachable" limitation).
