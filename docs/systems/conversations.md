# System 1: conversations, conversation memory and the user's working context

Owner of this part: the conversation engine (web app, server sync, desktop engine hooks) and the conversation part of
monitoring (System 5). This file is the plan written before coding, then the reference for the functions other parts
call. Status words: WORKING (runs and is tested), PARTIAL, MISSING, NOT POSSIBLE HERE (with the reason).

## 1. What existed before this work (inspected on main c586ddd)

Where the code is:

- Web app (site/app.html + site/wonba-app.js, also the desktop wrapper when `S.full`): section "conversations"
  (`CH`, `CH_KEY = "wonba-chats"`, `chSave`, `chLoad`, `chAdd`, `chNew`, `chOpen`, `chRender`). The model's context is
  `S.hist`; `chatOnce()` and `runProvider()` send `S.hist.slice(-12)` plus the new message. `persist()` writes `S.hist`
  to localStorage `wonba-hist` (browser) or `.wonba/chat.json` (desktop wrapper).
- Server (server/src/index.ts): `handleChat()` answers `POST /api/chat` with one complete JSON answer after
  `routeChat()` tried the level's models in order (with fall-back, health notes and refunds). Accounts and sessions
  live in the Durable Object SQLite (server/src/store.ts, migrations 0001..0021: `users`, `sessions`, `usage`, ...).
  The app signs in through login.html, keeps the session token in localStorage `wonba.session` and sends it as
  `Authorization: Bearer` (`authSession()`, `serverJSON()` in site/wonba-app.js).
- Desktop engine (wonba/ui/server.py `_chat`): `POST /api/chat {message, level}` starts one agent task
  (`wonba/agent/orchestrator.py` `submit()` / `_llm_loop()`); every message is a new task with no earlier messages.
  The answer streams through `llm.chat(stream=True, on_delta=...)` as `assistant_delta` events on `GET /api/events`
  (SSE). SQLite: wonba/core/db.py (`kv`, `tasks`, `projects`, `memories`, ...). wonba/memory/store.py keeps notes.

### 1.1 New conversation

| Requirement | Existing code | Status before |
|---|---|---|
| New Chat creates a genuinely new conversation id | wonba-app.js `chNew()` clears `CH.cur`; the id (`chId()`, time + random) is made by `chAdd()` on the first message | PARTIAL: no id until the first message |
| Independent session, clean context | `chNew()` sets `S.hist = []` | PARTIAL: see the isolation bug below |
| Keep previous conversations intact | `CH.list` in localStorage (100 conversations, 400 messages each) | WORKING (this browser only) |
| Save messages automatically | `chAdd()` from `handle()` and from `onEngine()` | WORKING (this browser only) |
| Restore after restart | `boot()` -> `chLoad()`, `chOpen(CH.cur)` | PARTIAL: browser storage only, no copy on the account |
| Rename | none | MISSING |
| Delete with confirmation | `chRender()` delete button asks for a second click | WORKING (local only) |
| Search | `chRender()` filters titles and messages | WORKING |
| Switch | `chOpen()` | WORKING |
| Multiple projects | none for conversations (wonba/core/db.py `projects` is for code projects) | MISSING |
| Streaming | desktop engine: `assistant_delta` events, shown by `onEngine()`; server `handleChat()`: one JSON answer; browser keys through curl (`httpJSON()`): one answer | PARTIAL: engine path only |
| Edit and resend | none | MISSING |
| Regenerate | none | MISSING |
| Stop generation | `stopAll()` aborts `S.abort` and sets `S.halt`; `serverJSON()` does not pass the abort signal, so a server answer still arrives and is shown; `runProvider()` stops between tool steps; engine: `/api/stop` | PARTIAL |
| Own context per conversation, never mixed | `handle()` adds the answer with `chAdd()` and `S.hist.push()` to whatever conversation is open when the answer arrives | BUG: switching conversations while an answer is being written puts the answer, and the context, into the other conversation |

### 1.2 Persistent conversation memory

| Stored item | Existing code | Status before |
|---|---|---|
| Conversation id, user and assistant messages | localStorage `wonba-chats` `{id, title, at, msgs: [{r, t}]}` | PARTIAL: one browser only |
| Timestamps | one `at` per conversation | PARTIAL: none per message |
| Project associations | none | MISSING |
| Relevant files | `S.made` (files written in one turn, shown by `filesCard()`), not kept | MISSING |
| Summaries | none | MISSING |
| Important technical decisions | none | MISSING |
| Active and pending tasks | desktop `tasks` table (engine tasks), not linked to a conversation | PARTIAL (desktop only) |
| Server database | accounts and sessions only | MISSING |
| Desktop database | `.wonba/chat.json` holds the last 40 lines of `S.hist` only | PARTIAL |

### 1.3 Contextual user understanding

| Requirement | Existing code | Status before |
|---|---|---|
| Identify the working context (developer, frontend, backend, AI researcher, designer, entrepreneur, content creator, student, business operator) | none; `depthOf()` adapts only the length of an answer | MISSING |
| Never from one message; explicit statements and repeated evidence | none | MISSING |
| User can see, correct or change the profile | none | MISSING |
| Answers adapt (terminology, focus, recommendations) | fixed prompts `chatSys()` / `sys()` | MISSING |

### System 5, conversation monitoring

| Check | Status before |
|---|---|
| Message persistence | MISSING |
| Conversation isolation | MISSING |
| Memory correctness, context retrieval | MISSING |
| Streaming reliability | MISSING |

Privacy: no code reads conversations for model training today (wonba/evolution uses its own suites). There is no
recorded consent either way.

## 2. Plan

Code goes into new files owned by this part; the shared files get small hooks only.

New files:

- `site/assets/conversations.js` (+ `site/assets/conversations.css`): the conversation manager. It replaces the
  conversation section of wonba-app.js (which keeps thin wrappers with the same names `chAdd`, `chNew`, `chOpen`,
  `chLoad`, `chCur`, `chRender`, `chClear`, so the rest of the app is unchanged).
  - Store v2 in localStorage `wonba-conv-v2` (the old `wonba-chats` is migrated once, kept as it was):
    `{id, title, project, created, updated, msgs: [{r, t, at}], summary, summary_kind, decisions, tasks: {active,
    pending}, files, rev, synced}`.
  - A real id on New Chat (`c_` + time + random), shown at once; an empty conversation is not listed.
  - The conversation is bound when a message is sent: the answer always goes to the conversation it was asked in,
    and only that conversation's messages build the model context (fixes the bug above).
  - Rename (inline), delete with confirmation (kept), search (titles, messages, project), switch, projects (assign,
    filter, group), edit a sent message and resend from that point, regenerate the last answer, stop generation
    (aborts the request; the server path now passes the abort signal).
  - Summary when a conversation grows past 24 messages: asked from the model through the existing chat path
    (light level) when one is available, otherwise a deterministic extract; `summary_kind` is `model` or `extract`
    and the panel says which. Decisions, active and pending tasks and related files are kept per conversation.
  - Desktop wrapper (`S.full`): the store is also written to `WONBA_Workspace/.wonba/conversations.json`.
- `site/assets/profile.js`: the profile engine. Scores the nine working contexts from explicit statements ("أنا
  مطور", "I'm a designer") and from repeated evidence; one message alone never sets a role (an explicit statement
  needs one more supporting message, implicit evidence needs at least 3 messages in 2 conversations). Every point of
  evidence is kept (message excerpt, rule, conversation, time). The active profile adds a short instruction to the
  model's system message. The user sees, corrects (choose a role, remove evidence) or turns it off in Settings.
- `server/src/conversations.ts` + `server/migrations/0022_conversations.sql`: per-user tables `conversations`,
  `conversation_messages`, `user_profiles`. Routes (signed-in users only; a user only ever reads and writes rows with
  their own `user_id`): `GET /api/conversations`, `GET /api/conversations/<id>`, `POST /api/conversations/sync`,
  `POST /api/conversations/delete` (one, several, or all with a confirmation word), `GET /api/conversations/export`,
  `GET|POST /api/profile`. Limits: 300 conversations, 400 messages and 1 000 000 characters per conversation,
  30 000 characters per message, 20 MB per user. Only GET and POST, so the CORS rules stay as they are.
- `server/test/conversations.test.mjs`: sync, restore, isolation between two users, limits, delete, export.
- `wonba/memory/profile.py`: the same profile rules in Python for the desktop engine and the other systems
  (`get_profile()`); evidence from the desktop engine's messages; `training_allowed()` for the training pipeline.
- `wonba/memory/conversations.py`: desktop conversation store (SQLite tables in the desktop database) used by the
  desktop `/api/chat` when the web app sends a `conversation_id` and `history`, so the engine path has per-conversation
  context too.
- `site/assets/conv-monitor.js` checks (in the app): persistence (write then read back), isolation (every message
  of the open conversation belongs to it; an answer goes to the conversation it was asked in), restore (the open
  conversation after reload is the one before), server sync round trip for signed-in users. Failures are kept with
  evidence in localStorage `wonba-conv-monitor` and exposed by `window.WONBA.monitor`.
- Tests: `tests/test_conversations_browser.py` (Playwright: Test A, rename, delete, search, projects, edit,
  regenerate, stop, Test B in the browser), `tests/test_profile.py` (Python rules).

Hooks in shared files: two script tags in site/app.html; in site/wonba-app.js the conversation section becomes
wrappers, `handle()` binds the conversation id, the system message gets `WonbaConv.note()` (profile + summary), and
`serverJSON()` passes the abort signal; one route line in server/src/index.ts; one migration line in
server/src/store.ts; desktop `/api/chat` passes `conversation_id`/`history` (wonba/ui/server.py).

Streaming: the server router waits for one complete answer because it falls back to the next model when one fails,
checks the answer and refunds the balance when nothing answered. Streaming there means a provider stream per provider
kind (OpenAI-compatible SSE, Google SSE, the backup) and a fall-back that is only possible before the first word.
It is done last, and only if time allows; until then this file says exactly which paths stream.

Privacy: conversations are never used for model training unless the user turns on the explicit option in Settings;
it is off by default; the choice is stored with the profile (`training_opt_in`) and read through
`window.WONBA.trainingAllowed()` / `wonba.memory.profile.training_allowed()`.

## 3. Functions other parts call

Built and pushed (web app + server):

- `window.WONBA.getProfile()` (site/assets/profile.js): `{enabled, role, label, label_en, source, manual, roles,
  evidence, instruction, training_opt_in, updated}`. `role` is `null` until a role qualifies (never from one message).
- `window.WONBA.trainingAllowed()`: `true` only after the user turns on the explicit opt-in in Settings; `false` by
  default.
- `window.WONBA.conversations`: `currentId()`, `current()`, `get(id)`, `list()`, `projects()`, `newChat(opts)`,
  `open(id)`, `rename(id, title)`, `remove(id)`, `setProject(id, project)`, `setMeta(id, {decisions, pending_tasks,
  active_task, files})`, `contextNote()` (the text added to the model's system message for the active conversation and
  profile), `onChange(fn)`. Each conversation object: `{id, title, project, created, updated, messages, summary,
  summary_kind, decisions, tasks, files}`. Used by: the chat UI itself (site/wonba-app.js, via the thin wrappers
  `chAdd`/`chNew`/`chOpen`); the skills agent can read `WONBA.conversations.current()` and
  `WONBA.getProfile().role`/`.label_en` to shape what it suggests, and call `setMeta(id, {files: [...]})` after it
  writes files in the active conversation.
- `window.WONBA.monitor.conversations()`: `{checks: {persist, isolation, restore, sync, server}, failures: [...]}`
  (site/assets/conversations.js `monitor`), for the System 4/5 integration dashboard to surface.
- Server (signed-in users only, `Authorization: Bearer <session>`): `GET /api/conversations`, `GET
  /api/conversations/<id>`, `POST /api/conversations/get {ids}`, `POST /api/conversations/sync {items}`, `POST
  /api/conversations/delete {ids}` or `{all:true, confirm:"delete-all"}`, `GET /api/conversations/export`, `GET|POST
  /api/profile`. Limits in `server/src/conversations.ts` `LIMITS`.

Not yet built (document honestly so the coordinator can schedule it or accept the gap):

- `wonba/memory/profile.py` and `wonba/memory/conversations.py` (desktop/Python side) are MISSING: only
  `wonba/memory/profile_rules.json` exists (the shared rule data the web profile engine reads). The desktop engine's
  `/api/chat` still starts a fresh task with no `conversation_id`; `wonba.memory.profile.get_profile()` does not exist
  yet. Until it does, the profile and per-conversation memory apply to the web app and the server only, not to the
  Python desktop agent loop.
- Streaming for `POST /api/chat` on the server is still MISSING (one complete JSON answer only, for the reason given
  above); the desktop engine already streams (`assistant_delta` events), and the web app now binds those deltas to the
  conversation they were asked in.
- A conversation is synced to the account only while the tab is open (debounced); there is no background sync, retry
  queue persisted across restarts, or conflict UI beyond "the newer `updated` wins, the loser is refetched".
