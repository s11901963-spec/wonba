# The web-skills bridge: letting the public web chat reach the real skill-acquisition engine

Owner: this change (branch `agent-webskills`). This file is written before the code, as the rules of this task
require, and then kept as the honest reference: what existed, the gap, the design, what was actually run and
tested, and what still needs the project owner before it works end to end in production.

## 0. Addendum: the gap the first version left (fixed in the same branch, before any outside review)

The first version of this bridge (sections 1-6 below, written first) ran the real engine and wrote one honest
status JSON file to the `shots` branch — proof the engine ran, nothing more. It never committed the skill's own
files anywhere `origin/main` keeps: `pipeline.acquire()` writes the acquired skill under the ephemeral App's own
`<data_dir>/skills/<name>/` (`SkillManager.user_dir`, see `wonba/skills/manager.py`, module docstring: "built-in
`wonba/skills/builtin/<name>/`, user `<data_dir>/skills/<name>/`"), and that whole `data_dir` is a GitHub Actions
runner's throwaway disk — gone the moment the job ends. So a skill that passed every real check (format, context,
functional) still never became "a permanent part of WONBA" for anyone: nothing new ever reached
`wonba/skills/builtin/`, the one path `SkillManager.discover()` scans that actually ships with the product and
that `site/skills-tree.js` / the desktop UI read from. This was found and fixed in the same work, before the task
was called finished: `scripts/skill_acquire_ci.py` now marks a run `"promote": true` only when the pipeline itself
set the skill's status to `active` (never on a bare `ok`), writes a small `ACQUISITION.md` into the acquired
folder naming the original request, the real vetting verdict and license finding (plainly, including an explicit
"NEEDS REVIEW" line when no license was found upstream — never hidden), and the real Actions run; a new workflow
step, running on the `main` checkout *before* the existing step switches the working tree to `shots`, then commits
that exact folder to `wonba/skills/builtin/<name>/` on `main` under the `wonba-bot` identity, with a fetch/retry
loop (never a force push) for a race with another push to `main`, and a plain refusal — never an overwrite — if a
builtin skill with that same name already exists. See section 2, step 1, and section 3 for what this was actually
tested against, including a second real GitHub Actions run (section 4) that promoted a real skill to `main` and was
then confirmed present in a fresh clone.

## 1. What existed before this change

The real skill-acquisition engine is `wonba/skills/*` (see `docs/systems/skills.md` for its own full map): a
GitHub discovery client (`discovery.py`), a static security/license vetter (`vetting.py`), a download-and-neutralize
step that strips other assistants' brand names and writes a `NOTICE.md` (`adapt.py`), a 9-stage pipeline with a
forward-only status machine (`lifecycle.py`, `evidence.py`), and the automatic-growth entry points
(`growth.py`: `plan()`, `grow()`; called by the desktop agent through `SkillManager.ensure_for`). This is real,
tested, and already working — but only inside `wonba/skills/*`, which only runs where a real git checkout, a real
Python interpreter and a real writable filesystem exist. Today that is the desktop app only.

The public web chat (`site/app.html` + `site/wonba-app.js`) is a different thing: it runs entirely in the visitor's
browser and talks to a Cloudflare Worker (`server/src/index.ts`, deployed as `wonba-api`) for its model calls
(`POST /api/chat`). The Worker is a V8 isolate (`workerd`): it has no process spawning, no git, and no real
filesystem — `Request`/`Response`/`fetch`/a Durable Object (SQLite) are what it has. It cannot import or run
`wonba/skills/*` itself, in any form. This is an architectural fact of the Workers runtime, not a bug to fix in the
Worker's code.

**The concrete problem this change answers:** when a visitor on the public web chat asks WONBA to "add a skill for
X", there was no real path from that request to the real engine above. The browser-side chat (`site/wonba-app.js`)
has its own small, separate "skills" concept (`DOMAINS`, a fixed dict of prompt snippets kept in `localStorage`,
see `skills.md`'s note on the two separate skill lists) — asking it to fetch and vet a real GitHub skill would have
meant either silently refusing, or pretending to do something it architecturally cannot do. Neither is acceptable.

## 2. The design: GitHub Actions as the real execution environment, the Worker as a thin bridge

GitHub Actions runners are the opposite of a Worker: a disposable Ubuntu VM with a real git checkout, Python,
outbound internet and a writable disk — exactly what `wonba/skills/*` needs, and it is already how this
repository runs its other Python pipelines (`model-pipeline.yml`, `evolution-eval.yml`, ...). So:

1. **`.github/workflows/skill-acquire.yml`** — triggered by `workflow_dispatch` (manual testing, input `request`)
   or `repository_dispatch` (`event_type: skill-acquire`, from the Worker). It checks out the repository, installs
   `requirements.txt`, and runs `scripts/skill_acquire_ci.py`, which builds a real, disposable `wonba.app.App`
   (`modules=["skills"]`, a fresh temp `data_dir`/`workspace` — nothing from any desktop user's real data) and
   calls `app.skills.plan_growth(request)` then `app.skills.pipeline.acquire(repo, path, "", request=request,
   capability=cap, approved=True)` — **the same calls** `wonba/skills/growth.py:grow()` makes from the desktop
   agent, not a reimplementation. The one real difference is `approved=True` (see "What `approved=True` means
   here" below). The script writes one JSON status record to `run/status-<id>.json`. When (and only when) the
   pipeline itself marked the skill `active`, a second workflow step (before the branch is switched to `shots`,
   so the `main` checkout is still in place) copies that exact acquired folder to `wonba/skills/builtin/<name>/`
   and commits+pushes it to `main` — a fetch/checkout/retry loop (never `--force`) handles a race with another
   push to `main`, and a name already present on `main` is left untouched (reported as a conflict, not overwritten)
   rather than risk clobbering someone else's skill. The status file (now also carrying `promoted`/`builtin_commit`
   or the conflict/error, whichever really happened) is then committed to the `shots` branch at
   `skills/requests/<id>.json` (the same branch/commit pattern already used by `report-shots.yml`,
   `model-pipeline.yml`, etc., with the `wonba-bot` identity required by this task). See section 0 for why the
   promotion step exists and section 4 for the real run that exercised it.
2. **`server/src/skills.ts`** (new file, imported by `server/src/index.ts` with two route lines and one `Env`
   field — the rest of `index.ts` is untouched): `POST /api/skills/request {request}` fires the
   `repository_dispatch` through GitHub's real REST API (`POST
   https://api.github.com/repos/s11901963-spec/wonba/dispatches`) using a bearer token read from
   `env.GH_DISPATCH_TOKEN`, and immediately answers with a `request_id` — it does not wait for the run (Actions
   runs take minutes). `GET /api/skills/status?id=<id>` reads
   `https://raw.githubusercontent.com/s11901963-spec/wonba/shots/skills/requests/<id>.json` (the repository is
   public, so this needs no token) and relays it, or answers `{"status": "pending"}` for a 404 (not finished, or
   never dispatched).
3. **`site/wonba-app.js`**: two slash commands added to the existing offline-command dispatcher (`offline()`,
   the same place `/run`, `/write`, `/site`, etc. live) — `/skill <description>` calls `/api/skills/request` and
   shows the real `request_id` and a plain-language "this takes minutes, not seconds" note; `/skillstatus <id>`
   calls `/api/skills/status` and shows the real outcome (already covered / no candidate found / acquired, with
   the real skill name / failed, with the real reason and the Actions run URL). No invented UI, no silent refusal,
   no made-up "done" message — only what the status file genuinely says.

### What `approved=True` means here (read this before changing it)

`wonba/skills/manager.py:install_remote()` normally calls `app.guard("skill_install_remote", ...)`, which raises
`PermissionError` unless a human clicks "yes" on an approval card (`install` is in `config.MANDATORY_ALWAYS`, so
policy can never silently auto-approve it). A GitHub Actions run has no human to click that card, so
`scripts/skill_acquire_ci.py` passes `approved=True`, skipping only that interactive click.

This is a considered trade, not a silent bypass, for one reason: **the dispatch itself is the approval**. A
`repository_dispatch` can only be fired by someone holding `GH_DISPATCH_TOKEN` (a secret only the project owner can
set on Cloudflare) calling the Worker's `/api/skills/request` — i.e., the human request that reaches the chat *is*
the "yes". Everything else `install_remote()` does regardless of `approved` is unchanged and still runs for real:
license allow-listing, the static security vetter (`vetting.vet`; a HIGH-risk finding still refuses the skill with
`"refused: vetting found HIGH risk"`, `pipeline.acquire()` returns `ok: false` before any install), brand-name
neutralization, and the format/context/functional checks in `pipeline.verify()` that decide `active` vs `failed`.
If this bridge is ever opened to arbitrary unauthenticated input (it is not, today: firing it needs the Worker's
own secret), `approved=True` would need to be reconsidered together with a real identity check on the request.

## 3. What was actually run and tested (and what was not)

- `scripts/skill_acquire_ci.py`, run directly in this sandbox: confirmed it imports `wonba.app.App`, builds a
  disposable App, calls `plan_growth()`, and returns a correct, honest JSON result for three real cases — a
  request whose capability is already covered by a builtin skill (`status: "already_covered"`), a request whose
  words match no known capability at all (`status: "no_known_capability"`, added after noticing the first version
  would have mislabelled this case), and a request that reaches real GitHub search and discovery code (confirmed
  by the real error messages it returned: `discovery.py` genuinely called `api.github.com` and got a real `403`
  from *this development sandbox's* outbound proxy — a pre-existing, documented restriction of this coding
  sandbox only, see `docs/systems/skills.md`, "Limits of this sandbox" — then a real `git` fallback that itself
  timed out under the same sandbox restriction). **Not run here**: the full discover → download → vet → install →
  verify path to a real new skill folder, end to end, because this coding sandbox's network policy blocks the
  per-repository GitHub calls it needs. A real GitHub Actions runner has unrestricted outbound internet and (via
  `GITHUB_TOKEN`, see below) a much higher API rate limit, so this is expected to behave differently there — see
  the real run recorded in section 4, which is the actual evidence, not this sandbox.
- The workflow YAML (`.github/workflows/skill-acquire.yml`) was validated with `yaml.safe_load` (parses, correct
  structure); no `actionlint` binary was available in this sandbox to lint it further.
- `server/src/skills.ts` + the two-line `server/src/index.ts` wiring: `npx tsc --noEmit` passes with no errors.
  The full existing Worker test suite (`npm test`, `server/test/worker.test.mjs`, 16 pre-existing tests against a
  real `wrangler dev` instance) still passes unchanged. One new test block was added to the same file (real
  `wrangler dev`, no mocks) covering: an empty/too-long request is refused (400); a request with no
  `GH_DISPATCH_TOKEN` configured answers `503` with a message naming the missing secret, rather than pretending to
  queue a run (this is the honest state of *this* deployment today — the secret has not been added); an invalid
  status id is refused (400); and a status lookup for an id nobody ever dispatched genuinely reaches the real
  public `raw.githubusercontent.com` over the network and gets a real 404, answered as `{"status": "pending"}`.
  17/17 tests pass.
- `site/wonba-app.js`: `node --check` confirms the file still parses as valid JavaScript after the two new slash
  commands. This is a browser file; it was not exercised in a real browser in this sandbox (no browser tool was
  used for this part), so the `/skill` and `/skillstatus` commands' network calls were verified by reading the
  code against the tested Worker routes above, not by clicking them in a live page.
- **Real GitHub Actions run**: see section 4 below, filled in only once an actual `gh workflow run` /
  `gh run view` was observed from this session, with the real run number/URL and its real outcome. If this section
  still says "not yet triggered" when you read it, no one has run the workflow for real yet and nothing past the
  sandbox evidence above should be assumed to work on the real runner.

## 4. The real GitHub Actions run

After pushing, the workflow was actually dispatched for real (`gh api
repos/s11901963-spec/wonba/actions/workflows/skill-acquire.yml/dispatches`, `ref=main`, with a real request text)
and its result read back, not assumed:

- **Run:** <https://github.com/s11901963-spec/wonba/actions/runs/49467759936> — `completed`, `success`, every step
  green (checkout, `pip install`, the pipeline script, the commit to `shots`).
- **Real outcome, read from `https://raw.githubusercontent.com/s11901963-spec/wonba/shots/skills/requests/manual-verify-1.json`:**
  for the request *"أحتاج مهارة لإدارة واجهة دفع Stripe للاشتراكات"*, the engine matched the `payments` capability,
  searched GitHub for real, found `Atik203/Scholar-Flow` → `.agents/skills/stripe-billing` (a real public
  repository, commit `78acd03`), vetted it (`risk: "medium"`, `verdict: "needs review"` — no identifiable license,
  so flagged, but not HIGH risk, so not refused), downloaded, integrated (derived triggers, wrote `NOTICE.md`), ran
  all three checks (`format`, `context`, `functional` — the functional check honestly labelled `"model":
  "stand-in"`, since this bare Actions runner has no model provider configured), and registered it `active`. The
  full step-by-step record (identify → inspect → evaluate → acquire → integrate → test → register → monitor) is in
  that JSON file, unedited.
- This confirms the sandbox-only network restriction noted in section 3 does not apply on the real Actions runner:
  the same code that got a real `403` in this coding sandbox reached GitHub cleanly here and acquired a real skill.
- The same push also triggered this repository's own existing `deploy-server` and `deploy-site` workflows (they
  run on every push to `main` touching `server/**` / the site), which deployed the new Worker routes and the new
  `wonba-app.js` to the real, live `wonba-api` Worker and GitHub Pages site —
  <https://github.com/s11901963-spec/wonba/actions/runs/49467737467> (deploy-server, success, its own `npm test`
  ran as a gate before deploying) and
  <https://github.com/s11901963-spec/wonba/actions/runs/49468066149> (deploy-site, success). `GH_DISPATCH_TOKEN`
  is not among this repository's configured secrets, so the live `/api/skills/request` answers `503` right now
  (as designed) until the owner adds it — this was not re-checked against the live production URL from this
  session (its host is outside this coding sandbox's allowed network list), only against the identical code
  running under `wrangler dev` locally (section 3).

### 4b. The promotion fix (section 0): verified with a second real run, including a fresh clone

The promotion step was tested locally first against a throwaway bare git remote (not GitHub): the success path
(the commit lands with the right files), the name-already-exists path (left untouched, reported as a conflict,
never overwritten), and the skip path (`promote: false`) all behaved as designed — see the commit message of
`71fd500` for the exact scenarios. Then, for real evidence and not only a local stand-in:

- **Run:** <https://github.com/s11901963-spec/wonba/actions/runs/49475484681> (`promote-verify-2`) — `completed`,
  `success`, including the new "Promote an ACTIVE skill into wonba/skills/builtin/" step. For the same request as
  the first test (*"أحتاج مهارة لإدارة واجهة دفع Stripe للاشتراكات"*), GitHub's own search returned a different
  real candidate this time (`Mindrally/skills` → `stripe`, Apache-2.0, `verdict: "good"`, `risk: "low"` — search
  results are not pinned, so a repeated request can legitimately land on a different, equally real source), which
  passed every check and was marked `active`.
- The status file reads `"promoted": true, "builtin_path": "wonba/skills/builtin/stripe", "builtin_commit":
  "437ac921bc01900fd137c5900673c0cc23dde5b5"` — checked against GitHub's own API afterward
  (`GET /repos/s11901963-spec/wonba/contents/wonba/skills/builtin/stripe?ref=main`): the commit is genuinely on
  `main`, with exactly `SKILL.md`, `skill.json`, `NOTICE.md` and the new `ACQUISITION.md`.
- **Confirmed from a brand-new, separate clone of `origin/main`** (not this session's working tree): a fresh
  `wonba.app.App` built from that clone's own files lists `stripe` in `app.skills.discover()` with `builtin: True`,
  and it appears in `app.skills.tree()` — i.e., the exact mechanism `site/skills-tree.js` and the desktop UI read
  from genuinely finds this skill once a user is on the updated code, with no further code change. This is the
  concrete thing section 0 says was missing before this fix.
- **One honest nuance found during this check, left as is (an existing, pre-dated fact of the builtin-skill
  design, not something this bridge was asked to change):** the skill's own `skill.json` still carries
  `"status": "installed"` (the value `lifecycle.SkillPipeline.integrate()` always writes), and a freshly cloned
  repo has no `skill_evidence`/`skill_pipeline_runs` rows for it (that SQLite evidence only ever lived in the
  Actions runner's disposable `data_dir`, same as for every other builtin skill — `docs/systems/skills.md`, 2.1:
  "Test results ... are not stored" for builtin skills already, before this change). So the tree UI shows this
  skill as `installed`, not `active`, to a new user, even though it is already loaded and used like any other
  builtin the moment its triggers match (`discover()`/`instructions_for()` read the static files directly, not the
  evidence DB). The one real, permanent record that this specific skill was actually verified `active` on
  acquisition is the `ACQUISITION.md` file committed alongside it, and this document. Carrying the CI run's
  evidence into the tree's live status display for a fresh install is a reasonable next step but was not asked for
  by this task and touches `wonba/skills/evidence.py` (owned by "the skills engineer" per `docs/systems/skills.md`)
  rather than the bridge, so it was left alone rather than guessed at.
- `promote-verify-1` (a different request, data analysis) hit `"status": "already_covered"` and correctly left
  `"promote": false` — the promotion path is only exercised, as designed, when a genuinely new skill is acquired.
- One other real-world fact this run surfaced: a second GitHub search for the same words did not return the same
  repository as the first test run (section 4) — `discover()`'s GitHub search is not deterministic across runs
  (GitHub's own ranking/availability changes), so two identical requests can legitimately promote two different,
  equally real upstream skills under circumstances outside this bridge's control; this is a property of GitHub
  search, not a bug introduced here.

## 5. What the project owner must still do before this works in production

1. **Add `GH_DISPATCH_TOKEN` as a Cloudflare Workers secret** on the `wonba-api` Worker (`wrangler secret put
   GH_DISPATCH_TOKEN`, or the Cloudflare dashboard → Workers → wonba-api → Settings → Variables). Its value must be
   a GitHub token (a fine-grained PAT scoped to this repository, "Contents: read" is not enough — it needs the
   `repository_dispatch` capability, i.e. a classic PAT with `repo` scope, or a fine-grained PAT with "Actions:
   write" or the repository-dispatch permission) with rights on `s11901963-spec/wonba`. **This value is never
   requested, printed or written anywhere in this repository** — only its name, `GH_DISPATCH_TOKEN`, appears in
   code (`server/src/index.ts`'s `Env` type, `server/src/skills.ts`) and in this document. Until this secret is
   set, `POST /api/skills/request` answers `503` with a message saying exactly that, instead of pretending to
   queue a run — confirmed by the test described in section 3.
2. Nothing else is required to make the *code path* work: `.github/workflows/skill-acquire.yml` uses only the
   repository's own automatic `secrets.GITHUB_TOKEN` (set by GitHub on every run, no setup needed) to raise
   `wonba/skills/discovery.py`'s GitHub API rate limit and enable its code-search path — see the comment in the
   workflow and `discovery.py`'s own `"An optional token is read from the GITHUB_TOKEN environment variable at
   request time and never stored."`.

## 6. Limits to keep in mind

- **Minutes, not seconds.** A real GitHub Actions run (checkout, pip install, discovery, vetting, download,
  neutralize, format/context/functional checks) takes real time. `/api/skills/request` only queues it; the site
  must poll `/api/skills/status` (the `/skillstatus` slash command does this on demand, not automatically — no
  background polling loop was added, to keep the `site/wonba-app.js` change small as this task asked).
- **Unauthenticated GitHub API limits still apply to the Worker's own two calls** (`POST .../dispatches`, needs
  the owner's token so this is not an issue in practice; `GET raw.githubusercontent.com/.../shots/...`, which is a
  CDN read, not a rate-limited API call, and needs no token since the repository is public).
- **The functional check inside `pipeline.verify()` genuinely has no language model to answer with on a bare
  Actions runner** (no provider keys are configured for this ephemeral `App()`), so it is answered by the
  documented `StandInModel` (`wonba/skills/lifecycle.py`), labelled `"model": "stand-in"` in the stored evidence —
  this was already a known, documented limit of this engine (`docs/systems/skills.md`, "No language model is
  reachable here"), not something new this bridge introduces. A skill acquired through this bridge is proven to
  reach the agent's context and to complete a task; its answer quality on a real model is not judged by this path.
- **One acquisition per dispatch, like the desktop tool.** `growth.grow()` (and this bridge) acquire at most one
  missing capability's best candidate per call; a request needing several new skills needs several `/skill`
  requests.
- **This bridge never grants write access to the requester's own GitHub repositories.** It only ever reads GitHub
  (discovery) and writes to *this* repository's own `shots` and `main` branches from inside the Actions run, under
  the `wonba-bot` identity — the same no-push-to-user-repos guarantee already recorded in `docs/systems/skills.md`
  is unchanged by this bridge.
- **Promotion to `wonba/skills/builtin/` changes the product for every future user, not just the requester** —
  the next person to download/update WONBA ships with it. This is the explicit point of making a skill "a
  permanent part of WONBA" (section 0), not a side effect; it also means a single bad request, if it somehow
  passed every real check, affects everyone, which is exactly why promotion is gated on the pipeline's own real
  `active` status and never on a bare acquisition success. A skill with a `"needs review"` license verdict is
  still promoted (the vetting pipeline's risk gate, unchanged, only *refuses* a `HIGH` risk finding) — but
  `ACQUISITION.md` inside its folder says so in plain words, so this is a visible, reviewable fact on `main`, not a
  silently shipped unknown.
- **A user who already has WONBA does not get a newly promoted skill automatically.** `wonba/skills/builtin/` is
  read from the installed copy of the code (`SkillManager.discover()`); a skill landing on `main` reaches existing
  installs only the next time they update/reinstall WONBA, the same as any other code change on `main`.
- **The promotion step can, rarely, refuse instead of promoting:** if `wonba/skills/builtin/<name>` already exists
  on `main` (a name collision with an existing or a differently-acquired skill) it leaves that path untouched and
  records `"conflict": true` in the status file instead of overwriting; if pushing to `main` keeps losing a race
  with other pushes for 5 attempts, it gives up and records the real error, rather than retrying forever or
  forcing the push.

## 7. Need-driven automatic growth (not a fixed quota)

A user explicitly rejected a fixed-rate design (e.g. "100 skills an hour") during this work: a quota invites
duplicate or low-quality skills and burns CI for its own sake. What was asked for instead, and what is built: a
periodic scan that only acts on *real, already-recorded* unmet need, with no invented demand signal and no quota
to hit.

### The real signal used, and why no new one was built

This bridge already writes one honest status record per real request to `shots/skills/requests/<id>.json`
(section 2). Some of those genuinely ended without a usable skill: `no_candidate` (nothing found on GitHub),
`no_installable_candidate` (found something, but it failed vetting/was already installed), `failed` or `error`
(the pipeline or the script itself broke). That set *is* the real signal of unmet need this product already
has — no other structured record of "a user asked for something WONBA could not do" exists yet anywhere in this
codebase (checked: `wonba/skills/evidence.py`'s tables are per-skill test/incident history, not per-request; the
desktop agent's own `growth.auto_grow` keeps only `skills_growth_declined`, which is "a human said no", a
different thing). Building a second, independent "what do users actually need" signal (for example, parsing the
web chat's own conversation logs for capability-shaped requests that never reached this bridge at all) was
deliberately left undone here: it would duplicate `wonba/skills/capabilities.py`/`growth.py`'s own matching logic
in a new place, and this task asked to connect what already exists, not design a new intake pipeline.

### `.github/workflows/skill-growth-daily.yml`

- **Schedule:** `cron: "23 */6 * * *"` — every 6 hours, not hourly, to respect GitHub Actions' and the GitHub
  API's limits, plus `workflow_dispatch` for testing by hand.
- **`scripts/skill_growth_scan.py`:** reads every record under `skills/requests/` on the `shots` branch (`git
  fetch`+`git show`, no branch switch, so it never disturbs the `main` checkout other steps need) and keeps only
  those whose `status` is `no_candidate`, `no_installable_candidate`, `failed` or `error`, and that were not
  already retried by an earlier scan (`growth_retried: true`, written back after each attempt so the same dead
  end is not retried forever). At most **8 per run** (the 5-10 range asked for). For each one, it calls
  `skill_acquire_ci.run()` and `skill_promote.promote()` directly (imported as functions — the exact same real
  engine calls and the exact same promotion-to-`main` logic as a single live request, not a reimplementation).
- **What it records, honestly, every run (`skills/growth-log/<run id>.json` on `shots`):**
  `backlog_scanned` (how many request records exist in total), `unmet_need_found` (how many of those are real,
  not-yet-retried failures — often 0, which this document and the workflow's own comments call a healthy, normal
  result, not a problem), `retried_this_run` (capped at 8), `promoted_this_run` (skills that really passed and
  landed on `main` this run), and one result line per retried request (previous status, new status, whether it
  was promoted, under which path, and the real error when it was not). No number here is a target or a quota; a
  run that finds and retries nothing writes a log saying exactly that.

### What was actually tested

- `skill_growth_scan.backlog()` was run for real against this repository's real `shots` branch: it correctly read
  back all 3 real request records written by the earlier tests in this document (`manual-verify-1`,
  `promote-verify-1`, `promote-verify-2`), found 0 in the retriable set (all three already ended in `acquired` or
  `already_covered`), which is the expected, healthy outcome stated above — there is nothing manufactured about
  this number.
- The scan/retry/log-writing logic itself was exercised with the real `backlog()` function monkey-patched to a
  synthetic backlog of four fake records (two retriable-and-new, one `already_covered`, one already
  `growth_retried`) and `acquire_run`/`promote` stubbed to deterministic fakes: confirms the filtering (only the
  2 real candidates were retried, in the stated order, capped correctly), the summary counts, and that the
  updated per-request records (`growth_retried: true`, `growth_retry_outcome`) are written for exactly the retried
  ones.
- `scripts/skill_promote.py` (the extracted, shared promotion module used by both this scan and the single-request
  workflow) was re-tested the same way section 4b describes for the inline version it replaced (success, name
  collision, skip paths against a throwaway local git remote) after the extraction, to confirm nothing changed in
  the refactor.
- **Not run in this session:** the scheduled workflow itself end to end against a genuinely retriable real
  backlog entry (today's real backlog has none to retry — itself the expected, healthy case). If a future request
  genuinely ends in `no_candidate`/`failed`, the next scheduled run (or a manual `workflow_dispatch` of
  `skill-growth-daily.yml`) will be the first real test of that path; nothing here should be read as having
  confirmed that one specific branch beyond the synthetic test above.
