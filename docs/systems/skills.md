# System 2: skill discovery, acquisition and the skill tree (plus skill monitoring from System 5)

Owner: the "skills" engineer. This file maps every requirement of System 2 (2.1 to 2.5) and the skill part of
System 5 to the code that covers it, with an honest status, then the plan and the functions other parts can call.

Status words: WORKING (runs and is tested), PARTIAL (some of it exists), MISSING (not there), NOT POSSIBLE HERE
(cannot run in this build sandbox; the reason is given).

## Inspection: what existed on main at c586ddd

Files: `wonba/skills/manager.py` (SkillManager), `discovery.py` (GitHub client), `vetting.py` (static scan),
`registry.py` (SQLite registry of remote installs), `auto.py` (task domains, agent tools), `builtin/<name>/`
(35 built-in skills; 27 name their source, 2 carry a LICENSE file), desktop UI `wonba/ui/static/app.js` (skills tab,
flat list), web app `site/wonba-app.js` (skills kept in localStorage `wonba-skills`, flat list).
The agent loads skills in `wonba/agent/orchestrator.py:_context()`: `skills.ensure_for(goal)` then
`skills.instructions_for(goal)` go into the system prompt.

### 2.1 Dynamic skill tree

| Requirement | Existing code | Status |
|---|---|---|
| Categories | none (desktop list is flat; `ui/server.py:_brain` puts every skill under one "skills" node) | MISSING |
| Individual skills | `manager.py:SkillManager.list`, `GET /api/skills` | WORKING |
| Subskills | none | MISSING |
| Dependencies | only Python modules: `skill.json requires` -> `list()["missing_requirements"]` | PARTIAL |
| Versions | `skill.json version`; `registry.py:history` for remote installs | PARTIAL |
| Source repositories | `registry.py` rows for remote installs; a free-text `source` URL in 27 built-ins | PARTIAL |
| Installation status | enabled/disabled only (`manager.py:is_enabled`); no installed/active/failed/update available | PARTIAL |
| Test results | `manager.py:selftest` runs on demand; results are not stored (desktop keeps them in memory) | PARTIAL |
| Capability descriptions | `description` in skill.json / SKILL.md frontmatter | WORKING |
| Required permissions | none | MISSING |
| Last update | `skill_registry.updated_at` for remote installs only | PARTIAL |
| Compatibility information | `missing_requirements` only | PARTIAL |
| Interactive, persistent, adapts to the user's goals | none | MISSING |

### 2.2 GitHub discovery engine

| Requirement | Existing code | Status |
|---|---|---|
| GitHub official API | `discovery.py:Discovery.search_repos, repo_info, commit_sha, tree, raw` | WORKING |
| Search files, not only repository names | repository search with the task words + "SKILL.md"/"agent-skills", then git trees list each SKILL.md (`skill_dirs`); no code search | PARTIAL |
| Repository quality, recent maintenance | stars and `pushed_at` feed the score (`Discovery.score`); archived, size, open issues ignored | PARTIAL |
| Dependencies, installation requirements, compatibility | not read | MISSING |
| License | `vetting.py:normalize_license, license_allowed` (frontmatter or repo license; a LICENSE file in the skill folder is not read) | PARTIAL |
| Security risks, file contents | `vetting.py:vet` (binaries, tools.py, curl-pipe-sh, credential stores, eval of downloads...) on the downloaded files | WORKING |
| Agent skills / instruction files | SKILL.md folders only | WORKING |
| Libraries, plugins, framework integrations, workflows, docs, code examples | not searched | MISSING (not in this round: the product installs instruction skills; code is install-on-approval only) |

### 2.3 Acquisition workflow

| Step | Existing code | Status |
|---|---|---|
| 1 Identify | `auto.py:match_task_domains` (keyword domains) | PARTIAL |
| 2 Search | `auto.py:discover_for_task`, `manager.py:search` | WORKING |
| 3 Inspect | `manager.py:inspect_remote` (downloads the exact commit, vets it, does not install) | WORKING |
| 4 Evaluate | vetting risk and license; quality and maintenance are not gates | PARTIAL |
| 5 Acquire | `manager.py:install_remote -> _write_install` (approval, commit pinned) | WORKING |
| 6 Integrate | installed folder becomes a normal skill, but triggers are only its name, brand mentions are not rewritten, no NOTICE/attribution is written | PARTIAL |
| 7 Test | `manager.py:structural_test` (referenced files exist) and an optional declared `test:` command; no context check, no functional check, nothing stored | PARTIAL |
| 8 Register | `registry.py:record_install` (source, commit, license, risk, versions) | PARTIAL (no status, no evidence) |
| 9 Monitor | `manager.py:check_update` on demand only | PARTIAL |
| ACTIVE only after verification | installs are enabled at once | MISSING |

### 2.4 Skill architecture

| Requirement | Existing code | Status |
|---|---|---|
| Unique id | the folder name only | PARTIAL |
| Name, description, instructions | skill.json + SKILL.md | WORKING |
| Source, version | see 2.1 | PARTIAL |
| Dependencies, permissions, input schema, output schema | none | MISSING |
| Execution handler | implicit: SKILL.md text goes to the prompt (`instructions_for`); `tools.py register()` adds tools (`_load_tools`) | PARTIAL |
| Tests | declared `test:` command (remote), `selftest` (local) | PARTIAL |
| Installation status | enabled flag | PARTIAL |
| Skill registry | `registry.py:SkillRegistry` (remote installs only) | PARTIAL |
| Skill loader | `manager.py:discover, list, _load_tools` | WORKING |
| Dependency manager | none | MISSING |
| Execution engine | `instructions_for` (prompt) + `agent/tools.py:ToolRegistry` for tools.py tools | PARTIAL |
| Validation system | `structural_test`, `vetting.vet` | PARTIAL |
| Update mechanism | `manager.py:update_remote` (re-vet, approval, old version kept) | WORKING |
| Rollback mechanism | `manager.py:rollback` + `registry.py:archive_active/activate` | WORKING |
| No untrusted code on the host | remote `tools.py` is refused; scripts never run by themselves; a declared test runs through the terminal approval | WORKING |
| Approval for privileged operations | `app.guard` on every install and update | WORKING |
| Licenses and attribution | allow-list only; no attribution file for remote installs | PARTIAL |

### 2.5 Automatic growth

| Step | Existing code | Status |
|---|---|---|
| 1-4 Understand the task, required capabilities, compare, missing | `auto.py:ensure_for` (domains vs `triggered`) | PARTIAL |
| 5 Search external resources | `skill_discover` tool exists; nothing calls it by itself | PARTIAL |
| 6 Acquire and integrate | `ensure_for` creates WONBA's own template skills from a fixed dict, not external ones | PARTIAL |
| 7 Test, 8 update the tree | none | MISSING |
| 9 Run the original task | the orchestrator continues | WORKING |
| No inflated counts, evidence per capability | no evidence is stored | MISSING |

### System 5: skill monitoring

| Requirement | Existing code | Status |
|---|---|---|
| Repository availability | none | MISSING |
| Skill execution, skill failures | `selftest` on demand, nothing recorded | PARTIAL |
| Dependency compatibility | `missing_requirements` at list time | PARTIAL |
| Security issues | vetting at install time only | PARTIAL |
| Version updates | `check_update` on demand | PARTIAL |
| Detect, evidence, cause, safe repair, test, verify, record, roll back | none | MISSING |

### Limits of this sandbox (measured, not assumed)

- GitHub search endpoints (`/search/repositories`, `/search/code`) and `raw.githubusercontent.com` answer here.
  Per-repository REST endpoints (`/repos/{owner}/{repo}`, `/commits`, `/git/trees`) answer 403 for repositories that
  are not attached to this session (a policy of the sandbox, not of GitHub). Git reads over HTTPS (`git ls-remote`,
  a blob-less shallow clone) work. Plan: the product keeps the REST path and gains a git transport used when the
  REST path is refused or rate limited (GitHub allows 60 REST requests an hour without a token; git reads are not
  counted against it). Both are "supported repository access".
- No language model is reachable here (no model server, Hugging Face and the WONBA server are blocked), so the
  functional check in this sandbox runs through the agent with the labelled stand-in model, and the evidence says so.
  The same check uses the real configured model on a user's machine. NOT POSSIBLE HERE: a real-model functional check.

## Plan

New modules (owned by this system), each small and documented:

1. `wonba/skills/spec.py`: the standard format. `normalize(meta, folder, builtin)` returns the full manifest
   `{format, id, name, title, description, version, source{repo, path, commit, license, url}, dependencies{skills,
   python, tools}, permissions, input_schema, output_schema, handler, tests, status, triggers}`; old skill.json files keep
   loading (missing fields are derived), `migrate(folder)` writes the new fields for user skills, `validate(folder)`
   checks format, SKILL.md, referenced files, permissions and schemas.
2. `wonba/skills/deps.py`: dependency manager. `resolve(manager, name)` gives install order, missing skills, missing
   Python modules and tools, and cycles.
3. `wonba/skills/adapt.py`: integration rewrite. Mentions of other assistants' brand names in text files become
   "the assistant"; LICENSE/NOTICE/COPYING files stay byte-identical; a NOTICE.md records source, commit, license
   and what was adapted. After the rewrite no mention may remain or the integration fails.
4. `wonba/skills/evidence.py`: tables `skill_evidence` (every test run: kind, ok, detail, model kind, date) and
   `skill_incidents` (monitoring), plus a per-skill status (installed / active / failed / update available / disabled).
5. `wonba/skills/lifecycle.py`: the 9-step pipeline. A downloaded skill is installed DISABLED, then validated
   (format), its instructions must reach the agent's context for a matching task, and a functional check runs a small
   task through the orchestrator (real model when one answers, otherwise the stand-in model, labelled). Only then the
   status becomes ACTIVE and the skill is enabled; otherwise it stays FAILED with the evidence.
6. `wonba/skills/discovery.py` (extended): code search for `filename:SKILL.md` when a token is set; otherwise
   repository search plus git trees; quality fields (stars, last push, archived, size, license, open issues);
   git transport fallback; LICENSE file detection in `vetting.py`.
7. `wonba/skills/tree.py`: the tree, built only from installed skills, the registry and stored evidence:
   categories -> skills -> subskills (a skill's own reference documents, or skills declaring `parent`), each with
   dependencies, version, source, status, last test, permissions and last update. Ordered by the user's goals
   (`wonba.memory.profile.get_profile()` when it exists, else the current task's domains). Needed but missing
   capabilities are listed apart as "not installed", never as skills. No percentages.
8. `wonba/skills/growth.py`: automatic growth. For a task: capabilities needed, covered ones, missing ones; for a
   missing one, discovery, then the approval card (real vetting shown), then acquire -> test -> register -> tree;
   then the task runs. Called from `SkillManager.ensure_for` (the orchestrator already calls it), so no agent change.
9. `wonba/skills/monitor.py`: checks sources for new commits (update available, never auto-applied), repository
   availability, a vetting re-check of the installed files, dependencies, stored failures; records incidents; a
   failed or unsafe skill is disabled and can be rolled back. Runs on a schedule while the desktop UI runs.
10. UI: `wonba/ui/skill_routes.py` (`/api/skill-engine/*`), `wonba/ui/static/skilltree.js` (desktop) and
    `site/skills-tree.js` (web app). Shared files get only a route import, a script tag and a container.
11. Tests with a local stub (`tests/test_skill_system.py`), and Test C run for real against GitHub
    (`scripts/skills_test_c.py`; output in `docs/evidence/skills/`).

## Acquisition status machine (fold-in of the second specification)

On top of the vetting risk levels (low/medium/high, unchanged, computed during `under_review`), every acquisition
attempt now also goes through an explicit, forward-only status machine, recorded in the new
`skill_pipeline_runs` table (`wonba/skills/evidence.py`: `STAGES`, `start_run`, `set_run_stage`, `run`,
`runs_for`, `stage_of`): `discovered -> under_review -> approved -> downloaded -> integrating -> testing -> active`,
with `failed` reachable from any stage, and `disabled` / `update_available` applied later by the monitor. A stage
can never move backwards except into `failed`; `set_run_stage` raises `ValueError` if asked to. The run is created in
`lifecycle.SkillPipeline.acquire()` (`discovered`, then `under_review` once the files are fetched and vetted, `failed`
if vetting refuses or approval is denied) and carried through `SkillManager.install_remote`/`_write_install`
(`approved` right after the approval gate passes, `downloaded` immediately after since the bytes are already in hand,
`integrating` once the text is neutralized and the manifest built, `testing` right before `pipeline.verify()` runs,
then `active`/`failed` from its result). One row per acquisition attempt; `evidence.run(run_id)` / `runs_for(name)`
read the current row, which the events bus also announces as `skill_stage`.

**WONBA never pushes to the user's own GitHub repositories.** `discovery.py` and `gitsource.py` only read: repo/code
search, git trees, commits and raw file contents, or an anonymous shallow git clone as a fallback transport. No
module in `wonba/skills/` calls any GitHub write endpoint (`POST`/`PATCH`/`PUT`/`DELETE` against the GitHub API, or
`git push`), and the acquisition pipeline only ever writes to the local skill folder under the user's own data
directory. This was asked to be folded in conceptually from the second specification; it needed no new code because
the module already has no such capability — this note records that explicitly.

## Functions other parts can call

- `app.skills.tree(goals=None) -> dict`: the tree (`wonba.skills.tree.build_tree`).
- `app.skills.plan_growth(goal, profile=None) -> dict`: capabilities, covered, missing, candidates (no install).
- `app.skills.grow(goal, task_id="") -> dict`: discovery + approval + acquire + test + register for the missing ones.
- `app.skills.pipeline.acquire(repo, path="", ref="", name="", task_id="") -> dict`: one skill, all 9 steps, evidence.
- `app.skills.pipeline.verify(name, llm=None) -> dict`: format + context + functional check, stored.
- `app.skills.monitor.check(name=None) -> dict`, `app.skills.monitor.incidents(limit=50) -> list`.
- `app.skills.evidence.for_skill(name) -> dict`: source commit, license, adaptation, tests and dates.
- HTTP (desktop engine, token required): `GET /api/skill-engine/tree`, `GET /api/skill-engine/evidence/<name>`,
  `POST /api/skill-engine/plan`, `POST /api/skill-engine/acquire`, `POST /api/skill-engine/verify/<name>`,
  `POST /api/skill-engine/monitor`, `GET /api/skill-engine/incidents`.
- Browser: `window.WONBA_SKILLS.tree()` returns the same tree shape (from the engine when connected, otherwise from
  the browser's own skills, marked untested).
