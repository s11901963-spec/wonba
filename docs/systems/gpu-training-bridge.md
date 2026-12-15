# A real cloud-GPU bridge for model training

Written before the code, as this project's rule requires. Scope: the project owner explicitly asked for real
training ("أبغى تدريب حقيقي — جهّز ربط بخدمة GPU سحابية" — "I want real training: set up a connection to a real
cloud GPU service"), after being told plainly that the coding sandbox has no GPU and cannot reach any GPU cloud
provider's API, so nothing here was run against a live provider; see section 6 for exactly what was and was not
verified.

## 0. What already exists (read this before assuming anything is missing)

This repository already runs **real** LoRA weight training today, for free, on GitHub Actions' own CPU runners:
`.github/workflows/model-pipeline.yml` (one model, one run) and `.github/workflows/train-intensive.yml` (many
runners training shards in parallel, averaged). Both call the exact same pipeline:
`scripts/train/pipeline.py` (base-info, search, data, plan, decide, register) and
`wonba/evolution/trainer.py`/`scripts/train/train_lora.py` (the actual training loop, which already runs on a GPU
automatically when `torch.cuda.is_available()`, and otherwise on CPU). The one real gap this fills: **GitHub's
free runners have no GPU and 16 GB of RAM**, so `wonba/evolution/model_facts.json` already states, for every open
model whose family is marked `"training": "lora"` (currently only the `qwen` family regex, which deliberately
excludes the API-only `qwen-max/plus/turbo/vl` variants), that only models up to roughly 2B parameters fit —
anything bigger is marked `"training": "not-here"` with the reason "needs more memory than the free CI runners
have". A real GPU changes that ceiling. This bridge's only job is to run **the same trainer, the same data engine,
the same registry/decision code** that already exists, on a rented GPU instead of a free CPU runner, for models
that are open-weight but too big for CPU-only CI. It does not invent a second training pipeline, a second
registry schema, or a second evaluation method.

## 1. Provider chosen: RunPod

Criteria: a clean REST/GraphQL API that a GitHub Actions script can call with no UI step, pay-per-second (not
pay-per-month) billing so a single small LoRA run costs a few dollars and not a provisioned-for-a-month box, and a
documented way to run an arbitrary container with a startup command on a GPU pod (not just a fixed hosted model).
**RunPod** fits: its public API (`https://rest.runpod.io/v2` for pod management, with a GraphQL endpoint for some
operations) lets a script create an on-demand GPU pod from a public Docker image with an override command,
bills per second while the pod runs, and lets the same script (or the owner, from RunPod's own dashboard) stop or
terminate a pod at any time. Other providers considered and set aside for this first wire-up, briefly: Lambda
Cloud's API historically covers only fixed-duration instance rental with less granular programmatic job control;
Vast.ai's API is also workable but RunPod's documented "one GPU pod, one container, one override command, pay per
second" shape maps most directly onto "run this one training script and shut down the moment it's done," which is
exactly what a single LoRA run needs — nothing more elaborate (no cluster, no managed training service) is
justified for one small adapter.

**This choice is not yet verified against a live account** (see section 6) — the project owner should confirm it
before the first real paid run, since they are the one who will sign up and pay.

## 2. Model chosen: Qwen (open), the `qwen` family already marked `"training": "lora"`

`wonba/evolution/model_facts.json`'s `qwen` entry is the only family in the file marked trainable at all
(`"training": "lora"`, excluding the API-only `qwen-max/plus/turbo/vl` ids which are a separate, non-open entry in
the same file), with the explicit note that only models "up to about 2B parameters" fit the free CPU runners. The
existing `model-pipeline.yml` already defaults to `Qwen/Qwen3.5-0.8B` (fits on CPU; used for the existing CPU
pipeline and in this project's own tests, e.g. `tests/test_model_pipeline.py`). For the **first real GPU run**,
this bridge keeps the same family and the same license (Apache-2.0, already accepted by
`wonba/evolution/datasets.py:license_decision`) but targets a model from that family too big for the CPU-only
path — a 7B-parameter Qwen open-weight model (e.g. `Qwen/Qwen2.5-7B-Instruct`; the exact id/revision is resolved
at run time by the existing `pipeline.py base-info` step, which already refuses gated or unlicensed models before
anything is spent). A 7B LoRA run fits comfortably on one affordable consumer-class GPU (16-24 GB VRAM) and is
small and cheap enough for a first real test, while being genuinely impossible on the free CPU runners — the
honest reason this bridge needs to exist at all.

## 3. The one secret, and exactly where it lives

**`RUNPOD_API_KEY`** — a GitHub Actions **repository secret** (Settings → Secrets and variables → Actions →
"New repository secret" on `s11901963-spec/wonba`), never a Cloudflare Worker secret. The Worker never calls
RunPod directly and never sees this key — it only fires a `repository_dispatch`, exactly like the existing skills
and agent-run bridges, using the secret it already has (`GH_DISPATCH_TOKEN`). Only the new GitHub Actions workflow
(`gpu-train.yml`, running as a disposable Ubuntu runner, not the Worker's V8 isolate) reads `RUNPOD_API_KEY`, to
call RunPod's API. **No value is ever written to this repository, a commit, or a log** — only this name, exactly
like `GH_DISPATCH_TOKEN` is documented by name only in `web-skills-bridge.md`.

A second, already-existing secret is reused, not duplicated: the training pod itself needs a way to push its
results back to GitHub once it finishes (the pod has no standing connection back to the Actions runner that
created it — RunPod pods are independent VMs). The orchestrator passes the **value** of the already-configured
`GH_DISPATCH_TOKEN` to the pod as a runtime environment variable through RunPod's own API (never written to a
file, a commit, or a workflow log — RunPod's env mechanism is the same shape GitHub Actions' own `secrets` context
already is: a value injected at process start, not persisted by this project). The pod uses it only to `git push`
its results to a dedicated `gpu-runs/<run-id>` branch, the same "commit results to a named branch" shape
`web-skills-bridge.md` and `model-pipeline.yml`'s `register` job already use for `shots`.

## 4. End-to-end flow

1. **Trigger** (owner only): the owner-only `models-lab` page gets one new action, "ابدأ تدريباً حقيقياً على
   معالج رسومي سحابي" (start real training on a cloud GPU), gated exactly like the rest of that page
   (`x-owner-key` / owner session — `isOwner()` in `server/src/index.ts`). It posts
   `{model, task, budget_minutes, dry_run}` to a new owner-only route, `POST /api/models/gpu_train`
   (`server/src/gpu-train.ts`, mirroring `server/src/skills.ts`'s shape exactly: reads `GH_DISPATCH_TOKEN`, fires
   `repository_dispatch` with `event_type: "gpu-train"`, answers at once with a request id — never waits for the
   run). If `dry_run` is true, the dispatch still happens, but the workflow stops after printing the cost
   estimate (section 5) and never creates a pod — this is the "estimate cost before committing to a real paid
   run" guardrail, run for real on the Actions runner (so it reflects the real budget/model inputs), not simulated
   client-side.
2. **`.github/workflows/gpu-train.yml`** (`repository_dispatch: gpu-train`, also `workflow_dispatch` for manual
   runs/testing by the owner): checks out the repo, resolves the base model's revision/license/size exactly like
   `model-pipeline.yml`'s `prepare` job (`pipeline.py base-info` — refuses a gated or non-open-weight model before
   anything is spent), searches and builds the training dataset the same way (`pipeline.py search` + `data`, the
   existing data engine — license checks, cleaning, contamination removal, fixed splits with hashes, all reused
   unchanged), then calls `scripts/gpu_train_ci.py`.
3. **`scripts/gpu_train_ci.py`** (the orchestrator — runs on the free Actions runner, which still has no GPU; its
   job is coordination only):
   - Computes the cost estimate (section 5) from the requested GPU type and `budget_minutes`. If `dry_run`, writes
     the estimate to the run's status output and stops here (exit 0, no pod, no spend).
   - Otherwise, refuses to continue if the estimate exceeds a conservative per-run ceiling (`$10` by default,
     overridable only by an explicit `confirm_cost: true` in the dispatch payload, a deliberate extra click of
     friction for anything above the default) — see section 5.
   - Calls RunPod's API to create one on-demand GPU pod from a public, verifiable PyTorch+CUDA base image, with an
     override start command that: clones this repository at the exact commit the workflow is running (so the pod
     runs the identical `wonba/evolution/trainer.py`, not a copy that could drift), installs
     `requirements.txt` + CUDA-enabled `torch`, downloads the already-built training/validation/test splits (passed
     to the pod, not re-built there, so the pod trains on the exact same hashed dataset the orchestrator already
     vetted), runs `scripts/train/eval_suites.py` for the **baseline** (untrained model), then
     `scripts/train/train_lora.py` for the **real LoRA weight update** (this is the one step that genuinely needs
     a GPU: a 7B model's forward/backward passes), then `eval_suites.py` again for the **candidate**, hashes every
     adapter file (`wonba.evolution.model_registry.hash_dir`, the registry's own function — not a second hashing
     routine), and `git push`es the adapter files + `train-info.json` + both evaluation JSONs to
     `gpu-runs/<run-id>` on this repository, using the `GH_DISPATCH_TOKEN` value passed to it as an environment
     variable (section 3).
   - Sets a hard job timeout (section 5) and polls the pod's status and the `gpu-runs/<run-id>` branch for the
     results file; the **instant** results appear, or the timeout is reached, or the pod itself reports failure
     (whichever comes first), the orchestrator calls RunPod's terminate-pod API — the kill-switch, always run,
     success or failure, so a stuck or runaway pod is never left billing unattended (section 5).
   - On success: fetches the pushed files from `gpu-runs/<run-id>` (a plain `raw.githubusercontent.com` read, the
     same mechanism `skills.ts`/`models-lab.ts` already use to read the `shots` branch — the repository is
     public, so this needs no token), re-verifies every file's sha256 against what the pod itself recorded
     (`model_registry.hash_dir` again, run a second time, independently, by the orchestrator — not trusting the
     pod's own claim), then runs the **existing, unmodified** `pipeline.py decide` and `pipeline.py register`
     steps — the exact same statistical sign-test decision and the exact same registry writer
     `model-pipeline.yml`'s `register` job already uses — and pushes the updated `models/registry.json` to
     `shots`, so it shows up on `models-lab.html` with zero UI changes, exactly like a CPU-trained version does
     today.
   - On failure or timeout: writes a `status: "failed"` record (never a fabricated "trained" one) with the real
     reason, and the registry is **not** touched — nothing about this path lets a failed or incomplete GPU run
     ever show up as a trained version.

## 5. Guardrails against real money being spent unexpectedly

- **Hard job timeout / max GPU minutes**: the dispatch payload's `budget_minutes` (owner-set, conservative
  default **60 minutes**) is enforced twice — once inside the pod itself (`train_lora.py --budget` already stops
  training and saves whatever was learned so far when the time budget is reached, exactly as it does on CPU
  today, see `wonba/evolution/trainer.py`'s own budget loop) and once by the orchestrator's own wall-clock poll
  loop (`budget_minutes * 1.25 + 15` minutes of grace for setup/teardown, after which it force-terminates the pod
  regardless of what the pod itself reports) — so a pod that hangs, or whose own in-process timeout somehow
  fails, is still killed from outside.
- **Cost estimate before any paid run (the closest honest approximation buildable without a live key)**: a true
  preflight "ask the provider what this will cost" call cannot be tested here (no key, no network to RunPod from
  this sandbox) and RunPod's on-demand-pod API does not expose a "quote" endpoint distinct from its published
  rate card, so the estimate is computed as `published_hourly_rate[gpu_type] × (budget_minutes / 60)`, using a
  small, clearly-commented table of RunPod's publicly listed per-GPU-type hourly prices as they stood when this
  was written (`scripts/gpu_train_ci.py`'s `GPU_RATES_USD_PER_HOUR`, with every entry noting "published rate at
  authoring time; RunPod's own pricing page is the source of truth and may have changed since" — never presented
  as a live, confirmed quote). This number is always computed and always shown (dispatch response and workflow
  log) before a pod is created, in both `dry_run` and real modes.
- **Per-run cost ceiling**: a run whose estimate exceeds `$10` is refused outright unless the dispatch payload
  explicitly sets `confirm_cost: true` (the owner has to ask for it a second, explicit way) — implemented and
  covered by a unit test (section 6).
- **Kill-switch, both automatic and manual**: automatic, as above (orchestrator always terminates the pod in a
  `finally`-equivalent step, success or failure). Manual, documented here for the owner: RunPod's own web
  dashboard (console.runpod.io → Pods) lists every running pod with a "Stop"/"Terminate" button that takes effect
  immediately and stops billing at that second — this needs no code from this project, only the owner's own
  RunPod login, and is the fastest real option if something looks wrong while a job is running. A second, scripted
  option: re-running `scripts/gpu_train_ci.py --terminate <pod-id>` (a small subcommand added for exactly this,
  using the same `RUNPOD_API_KEY`) from a manual `workflow_dispatch` of `gpu-train.yml`, for when the owner is not
  at a computer with the RunPod dashboard open but can trigger a GitHub Actions run.

## 6. What is verified, and what is not (read before trusting any of section 4 against a live account)

**Verified, for real, in this sandbox** (unit tests, `tests/test_gpu_train.py` and `tests/` additions — see the
test run in the final report): the cost-estimate math (rate table × minutes, the `$10` ceiling and the
`confirm_cost` override) against fixed numbers; that `gpu-train.yml` is syntactically valid YAML
(`yaml.safe_load`); the registry round-trip for a record shaped exactly like a real GPU run would produce (base
model, adapter kind, checkpoint with real sha256 hashes computed by `model_registry.hash_dir` over real temp
files, baseline/candidate evaluations, and `decide()`/`paired()`/`sign_test()`/`regressed()` — the registry's own
functions, not reimplemented); that the existing `pipeline.py decide`/`register` commands accept such a record
unchanged (they already do — this bridge adds no new fields the registry or `models-lab.html` do not already
know how to show).

**Not verified, and cannot be from this sandbox** (no RunPod account exists yet, no API key, and this sandbox's
outbound network reaches only package registries and GitHub through its proxy — RunPod's API is unreachable even
if a key existed): that RunPod's GraphQL/REST schema used in `scripts/gpu_train_ci.py` (pod creation fields,
status polling shape, terminate call) matches the live API exactly — it is written from RunPod's public API
documentation as best known at authoring time, not exercised against a real response; that a real pod actually
boots the chosen Docker image, clones the repo, trains for real, and pushes results back within the time/cost
budget; that the hourly rates in `GPU_RATES_USD_PER_HOUR` still match RunPod's current pricing page. **All of
this needs the project owner to: (1) create a RunPod account and add billing, (2) add `RUNPOD_API_KEY` as
described in section 3, (3) trigger one real, small, owner-approved first run (`dry_run: true` first to see the
real cost estimate, then a real run) and report back whatever actually happens, which is the only way the
RunPod-facing parts of `scripts/gpu_train_ci.py` can be corrected against reality** — a GitHub Actions log from
that first run, good or bad, is the next real piece of evidence this bridge needs, not more guessing from a
sandbox that cannot reach RunPod at all.
