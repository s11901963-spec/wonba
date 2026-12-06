# Project Execution Engine (`wonba/agent/pm.py`)

Turns any request into a persistent, resumable project. Register as `("pm", "wonba.agent.pm", "ProjectEngine")`.

## Storage (SQLite, same DB as the app)
- `pm_projects`: id, name, goal, status (active/done/failed/blocked), priority, created, updated, workspace.
- `pm_tasks`: id, project_id, seq, title, detail, priority, depends_on (JSON ids), stage (last completed), status
  (PENDING, RUNNING, DONE, FAILED, BLOCKED, INTERRUPTED, STUCK, SKIPPED), attempts, last_error, heartbeat_at,
  result (JSON: done_stages, per-stage records, exec result, history), started, finished.
- `pm_events`: append-only log of every stage transition with evidence JSON.

## Pipeline per task
UNDERSTAND, ANALYZE, PLAN, SEARCH_TOOLS, SEARCH_SKILLS, PREPARE_ENVIRONMENT, EXECUTE, OBSERVE, TEST, FIX, VERIFY, SAVE, REPORT.
State is saved after each stage. Stages with nothing real to do are recorded `skipped` with the reason (PLAN for atomic
tasks, FIX when tests pass, SEARCH_* with no match).
- EXECUTE calls `app.agent.run(detail)`; the orchestrator result (status, verified, evidence, modifications) is stored.
- TEST passes only if the status is `completed` and the orchestrator's verification gate says `verified`. VERIFY re-checks it.
- FIX: failed test loops back to EXECUTE until `pm.max_attempts` (default 3), then FAILED with `last_error`. Statuses
  that retrying cannot change (`denied`, `blocked`, `stopped`, `needs_model`) set the task BLOCKED immediately.
- SEARCH_SKILLS calls `app.skills.triggered` / `ensure_for` if present. SEARCH_TOOLS lists registered tools whose
  name/description match the task wording.

## Planning
With a model (`app.llm.available`, not offline) the model is asked for a JSON task list. Otherwise (or if the reply is
unusable) deterministic heuristics: numbered/bulleted lines, then separators `ثم`, `then`, `، و`, `;`; else one task.
Each task depends on the previous one and has a descending priority. Nothing is marked done at planning time.

## Scheduling, resume, stuck
- `run_next(project)` runs the highest-priority PENDING task whose dependencies are DONE/SKIPPED; `run_project` loops
  until done, blocked or failed and writes REPORT.md.
- On init, tasks left RUNNING become INTERRUPTED. `resume(project)` makes INTERRUPTED/STUCK tasks PENDING and continues from
  the first stage not in `done_stages` (an interrupted EXECUTE is re-run, so a model-driven task may repeat its work).
- `check_stuck()` flags RUNNING tasks whose heartbeat (updated on every stage) is older than `pm.stuck_minutes` (15).
  Heartbeat is per stage, so a single EXECUTE longer than the limit will be flagged.

## Report
`<workspace>/<project>/REPORT.md` plus an identical dict from `report(project_id)`, built only from tasks and events:
completed and failed tasks, evidence, files (orchestrator modifications and saved result files), errors, stages.
Per-task results are saved to `<workspace>/<project>/results/NN-<task>.json`.

## Tools
`pm_new_project`, `pm_run`, `pm_resume`, `pm_add_task`, `pm_update_task`, `pm_check_stuck`, `pm_report` (category write),
`pm_status` (read). `summary(project_id)` returns a UI-ready dict (counts, progress, tasks).
