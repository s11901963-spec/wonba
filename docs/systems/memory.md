# System 1: continuous accumulative memory, and System 5: background worker

Owner of this file: the memory agent. Status words: WORKING (runs and is tested), PARTIAL, MISSING.

## 0. What already existed (inspected on main 57f5c6a)

- `wonba/memory/store.py` (`MemoryStore`): a narrow, already-working long-term notes store. `remember()` /
  `search()` / `forget()` / `recent()` on a single `memories` table (`kind, content, norm, tags, project`), with
  Arabic-aware normalize/stem and FTS5 full text search, plus read-only `list_tasks`/`load_task`/`projects` and
  three tools (`memory_save`, `memory_search`, `task_list`). No categories, no confidence/importance, no
  confirmed-vs-inferred, no versions, no retrieval shaping, no UI, no background job to call it automatically.
  Kept as-is; nothing in it is renamed or removed, so its existing callers (agent tools, tests) keep working.
- `wonba/core/db.py`: shared SQLite helper (WAL, `kv`, `tasks`, `projects`, `memories`, `twin_snapshots`). No job
  queue table. I add my new tables from my own modules with `CREATE TABLE IF NOT EXISTS`, not by editing the
  shared `SCHEMA` string, so a parallel edit to db.py by another agent cannot conflict with mine.
- `wonba/core/redact.py`: secret-pattern redaction already used for tool output. Reused (not duplicated) as the
  first line of the memory block-list check.
- `wonba/llm/client.py` (`LLMClient.chat(...)`): real local/embedded model client. Used when `app.llm` is
  available and reports `available`; a deterministic keyword/pattern fallback is used otherwise, and every
  candidate records which path produced it (`method: "model" | "fallback"`).
- No background job queue anywhere in the repo (`grep` for job/queue classes found none outside
  `wonba/exec/sandbox.py`, unrelated).
- Desktop UI: 14 tabs in `wonba/ui/static/index.html`/`app.js`; none is a memory management panel. `/api/chat`
  (`wonba/ui/server.py`) starts a new agent task per message; it does not yet track a conversation id or an
  idle timer (that is the "conv" agent's area; this plan only needs a conversation id and a last-activity
  timestamp per conversation, so the hook into `_chat` is two lines).
- `wonba/memory/profile_rules.json`: a different agent's working-context profile (developer/designer/...).
  Not touched, not duplicated; my 8 categories below are the broader accumulative memory the spec asks for.

## 1. Requirement -> status -> plan

| # | Requirement | Before | Plan |
|---|---|---|---|
| 1.1 | Idle (60-120s) background analysis job, cancel/postpone on new message, manual trigger too | MISSING | `wonba/core/jobs.py` persistent `JobQueue` + idle-scanner thread; `MemoryStore.on_user_message()` touches activity and (re)schedules; `POST /api/memory/analyze` for manual trigger |
| 1.2 | What to remember (preferences, goals, tech knowledge, projects, decisions, workflows, tools, problems, solutions, skills-to-learn, corrections) | MISSING | `wonba/memory/extraction.py`: candidates classified into the 8 categories of 1.4, each tagged with which of these patterns matched |
| 1.3 | Filtering: useful/persistent/duplicate/contradictory/temporary/sensitive/project-vs-general, with importance/confidence/relevance/persistence/source/last-confirmed | MISSING | `wonba/memory/filter.py`: block-list (reuses `core/redact.py` + id/card patterns) refuses first; then token-overlap (Jaccard over stemmed tokens, documented, no embedding model required offline) dedup/merge/conflict logic |
| 1.4 | Real persistent DB, 8 categories, required fields, dup detection, merge, conflict resolution, retrieval, updates, version history, user correction, deletion | MISSING | New tables `memory_items` + `memory_versions` (SQLite, via `wonba/core/db.py`'s connection, created by `MemoryStore`) |
| 1.5 | Accumulative cross-conversation project memory, semantic-ish retrieval, no unrelated injection | MISSING | Project-tag + merge-on-related-topic (token overlap against existing items of the same `project`); `retrieve_for_context()` returns only top-N items whose tokens overlap the new message/project — real cross-conversation *semantic* linking (embeddings) is explicitly out of scope here; documented as PARTIAL |
| 1.6 | Memory interface: list/why/project/last-updated/confirmed-vs-inferred/temporary-vs-long-term, correct/delete/pin/disable toggle, activity view | MISSING | New desktop UI tab "الذاكرة" + `/api/memory/*` routes; master toggle stored in `kv` (`memory.auto_collect`), respected by the idle scheduler and by manual analyze |
| System 5 | Persistent job queue, statuses, retry, timeout, cancel, checkpoints, restart recovery, no duplicate jobs, logging | MISSING | `wonba/core/jobs.py`: `jobs` table (id, type, status, payload, checkpoint, retries, timeout, created/started/finished, conversation_id); worker thread + idle thread; `_recover_on_startup()` requeues/fails anything left `running` |
| System 6 (memory part) | Arabic UX lines only when true, background activity panel | PARTIAL before | Jobs/memory emit `app.events` events with the exact Arabic lines from the spec only when that action really happened; UI panel in the new tab reads `/api/memory/activity` |

## 2. Schema (SQLite, created by `MemoryStore.__init__` and `JobQueue.__init__`, additive, `IF NOT EXISTS`)

```
jobs(id TEXT PK, type TEXT, status TEXT,            -- queued|running|done|failed|cancelled
     payload TEXT, checkpoint TEXT, conversation_id TEXT,
     retry_count INT, max_retries INT, timeout REAL,
     created REAL, started REAL, finished REAL, error TEXT)

conversation_activity(conversation_id TEXT PK, last_message REAL, last_analyzed REAL, pending_job TEXT)
conversation_messages(id INTEGER PK, conversation_id TEXT, role TEXT, content TEXT, ts REAL, analyzed INT DEFAULT 0)

memory_items(id TEXT PK, category TEXT, content TEXT, norm TEXT, project TEXT,
             source_conversation TEXT, created REAL, last_updated REAL, last_confirmed REAL,
             confidence REAL, importance REAL, relevance REAL,
             status TEXT,        -- confirmed | inferred
             persistence TEXT,   -- long_term | temporary
             pinned INT DEFAULT 0, deleted INT DEFAULT 0, method TEXT)  -- method: model | fallback

memory_versions(id INTEGER PK, item_id TEXT, content TEXT, confidence REAL, importance REAL,
                 status TEXT, ts REAL, reason TEXT)   -- reason: created|updated|merged|corrected|deleted
```

The 8 categories (1.4): `user_profile`, `communication_preferences`, `technical_knowledge`, `project_memory`,
`long_term_goals`, `tool_skill_preferences`, `previous_solutions`, `temporary_working_context`.

## 3. Background worker design (System 5)

`JobQueue` (`wonba/core/jobs.py`), one SQLite table, one worker thread (polls `queued` jobs, FIFO, one at a
time to respect the 2-CPU budget), one idle-scanner thread (polls `conversation_activity` every ~2s, idle
threshold from `settings.get("memory.idle_seconds", 90)`, overridable per-test). `enqueue()` refuses to create a
second `queued`/`running` job of the same `type`+`conversation_id` (no duplicates). `touch_conversation()`
cancels the conversation's pending idle job (status -> `cancelled`) before re-arming the idle timer, so a new
user message postpones analysis rather than racing it. On process start, any job still `running` is requeued
(`retry_count += 1`) unless it already hit `max_retries`, in which case it is marked `failed` — never silently
dropped. Timeouts: the worker checks `time.time() - started > timeout` from a watchdog pass and marks the job
`failed` with `error="timeout"` (cooperative; handlers are expected to check `job.cancelled()` themselves for
true cancellation of in-flight work, which the idle-analysis handler does between extraction and storage steps).

## 4. What is explicitly partial / not reproducible here

- True semantic retrieval across conversations (embeddings/vector search) is not implemented; token-overlap on
  stemmed/normalized text is used instead and documented in `wonba/memory/filter.py`'s docstring.
- "Open a new conversation" in Test A/B is proven inside the desktop engine (new `conversation_id`, same
  SQLite `memory_items`), not across the real web app <-> Cloudflare server <-> desktop engine boundary, since
  this sandbox cannot reach the deployed site or server.
- The 60-120s real-world idle window is exercised in tests with a short override (`memory.idle_seconds`), never
  the literal 60-120s, to keep the suite fast on shared CPUs.
