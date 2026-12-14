# System 3: model weight evolution (inventory, training, evaluation, registry, dashboard) and model monitoring

Owner of this part: the "models" engineer. Written before coding, from the code on `main` at c586ddd (14 December 2026).
Status words: **WORKING** (code exists and a test or a CI run proves it), **PARTIAL**, **MISSING**,
**NOT POSSIBLE HERE** (with the reason).

## What already exists (read before changing anything)

| Piece | Where | What it really does |
|---|---|---|
| LoRA trainer | `wonba/evolution/trainer.py:main`, `load_model`, `lora_targets` | Real LoRA training of an open Hugging Face model on CPU or GPU, loss on answer tokens only, schedule sized to a time budget, saves the adapter and a merged model plus `train-info.json`. |
| Screen-step data | `scripts/train/make_dataset.py:example` | Generated screen-control steps (English and Arabic) with the correct next action; `--exclude` keeps the frozen screen suite out. |
| Scoring an open model | `scripts/train/evaluate.py:main`, `judge` | Greedy decoding of base or base+adapter on unseen screen steps: valid JSON, right action, fully right. |
| Federated rounds | `scripts/train/merge_adapters.py`, `.github/workflows/train-intensive.yml` | Up to 20 free runners train shares, adapters are averaged, the average is scored on the same unseen test. |
| CI training | `train-model.yml`, `train-compare.yml`, `train-intensive.yml` | Manual (workflow_dispatch) runs on GitHub's free CPU machines; reports go to the `shots` branch (`train/`). |
| Evolution lab | `wonba/evolution/lab.py:EvolutionLab` | Frozen suites with dev/test splits and hashes (`suites/*.jsonl`, built by `build_suites.py`), paired sign test, candidate versions of kinds `finetuned`, `model`, `agent`, `knowledge`, owner approval before production, regression check and restore of an approved version, dataset approval gate, `train()` on this computer when torch, transformers and peft are installed. |
| Lab in CI | `evolution-eval.yml` + `scripts/evolution_ci.py` | Measures a server level on the frozen test split and runs prompt and workflow experiments; reports to `shots/`. Scheduled weekly (Monday). |
| Daily level check | `levels-daily.yml` + `scripts/train/levels_daily.py` | The five server levels on 15 screen steps every day; `levels-history.json` on `shots`. |
| Server levels | `server/src/models.ts`, `server/src/fallback.ts`, `server/src/index.ts:handleModelsCheck` | The five levels are rows in the server database (owner-only); `/api/models/check` really calls every enabled model (owner only); Workers AI backup models in `AI_MODELS`. |
| Local models | `wonba/llm/providers.py` (`PRESETS`, `CATALOG`), `wonba/llm/embedded.py` (`CATALOG`, `EmbeddedModels`) | Provider presets, and the built-in llama.cpp engine with GGUF files (Qwen3.5 2B/4B/9B, Qwen3.6 35B-A3B, Apache-2.0) with sha256 checks. |
| Owner model screen | `site/wonba-owner-models.js` | The owner links the five levels to models and keys. |

Real past results (CI, `shots` branch, `train/`): Qwen3.5-0.8B scored 2.0% fully right on 100 unseen screen steps before
training and 91.0% after two federated LoRA rounds (`train-intensive` run 48083921659, 8 machines); Qwen3.5-2B went from
13.0% to 88.0%. These are adapters for one task (screen steps), not general strength. None of these runs is in a model
registry, none recorded the base model's revision, the adapter's sha256, the runner's hardware, a regression check on
other abilities, or a promote/reject decision.

## Requirement by requirement

### 3.1 Model inventory
| Requirement | Existing code | Status |
|---|---|---|
| Every model WONBA uses, with provider, architecture, open-weight or API-only, version, license, training capability, local or remote, hardware, context, role | Pieces are spread over `models.ts` (database rows), `fallback.ts:AI_MODELS`, `providers.py:PRESETS/CATALOG`, `embedded.py:CATALOG` (license, size, RAM, context for local files) | **PARTIAL**: no single inventory, no training capability, no architecture or context for server models |
| Never claim an API-only model can be trained | `lab.py` only trains `local_dir` models | **PARTIAL**: not stated anywhere a user sees |
| Owner-only | `/api/models/check` is owner-only | **PARTIAL** |

Plan: `wonba/evolution/inventory.py` (facts table with sources for each model family, functions `facts_for(model_id)`,
`local_inventory(app)`, `inventory(...)`) and `server/src/models-lab.ts` (the same facts for the server's real level rows,
owner-only route `GET /api/models/lab`). API-only models are marked "cannot be trained by WONBA" with the reason.

### 3.2 Training-eligible selection and hardware
| Requirement | Existing code | Status |
|---|---|---|
| Eligible models by license and architecture | `embedded.py:CATALOG` has licenses for local files only | **PARTIAL** |
| Detect CPU, RAM, GPU, VRAM, storage | `embedded.py:machine_ram_gb`, `lab.py:training_ready` (libraries and GPU yes/no) | **PARTIAL**: no VRAM, no disk, no CPU count in a record |
| Choose a feasible configuration (LoRA, QLoRA, SFT) | `trainer.py` low-memory switch only | **MISSING** |
| Refuse jobs that exceed resources, never paid cloud | none | **MISSING** |

Plan: `wonba/evolution/hardware.py`: `detect()` and `plan_training(params_b, hw, budget_minutes)`: full SFT only when the
memory holds weights, gradients and optimizer states; QLoRA only with a CUDA GPU and bitsandbytes; LoRA otherwise; a clear
refusal with numbers when even LoRA does not fit. `trainer.py` and the CI pipeline call it before training. Paid cloud is
never used; when the hardware is too small the refusal says so and asks the owner.

### 3.3 Training data engine
| Requirement | Existing code | Status |
|---|---|---|
| Approved sources (generated, verified, approved traces, licensed open datasets) | `lab.py:build_dataset` (generated screen steps, proven steps) + `approve_dataset` (approval gate) | **PARTIAL**: no open datasets, no traces |
| Search ready-made open datasets for a measured weakness (added 14 Dec) | none | **MISSING** |
| Cleaning, exact and near-duplicate removal, quality filter, formatting | `train-intensive.yml` removes exact test duplicates only | **MISSING** |
| Secret and personal-data detection that blocks a run | `wonba/core/redact.py` (redaction of tool output, not a gate) | **MISSING** |
| License record and check | none for data | **MISSING** |
| Contamination check against frozen test items | `make_dataset.py --exclude` (exact screen inputs) | **PARTIAL** |
| Fixed train/validation/test splits with hashes | suites have dev/test; training data has train/test only, no hashes | **PARTIAL** |
| Private conversations only with explicit opt-in (default off) | none | **MISSING** |

Plan: `wonba/evolution/datasets.py` (Hugging Face datasets API search, run in CI because this sandbox cannot reach
huggingface.co; records id, revision sha, license, size, gated; accepts Apache-2.0, MIT, BSD, CC-BY, CC-BY-SA, CC0,
ODC-BY, PDDL; refuses unknown or missing licenses; marks non-commercial licenses and does not use them for the product
model) and `wonba/evolution/data_engine.py` (readers for common tool-calling formats, cleaning, exact and near-duplicate
removal with character shingles, quality filter, contamination check against every frozen suite item, secret and
personal-data scan that removes rows and blocks the dataset when anything is left, hash-assigned train/validation/test
splits, manifest with sha256 of each split and the license of each source). Conversations are a source only when the
setting `training.use_conversations` is true (default false; the conversation engineer adds the switch).

### 3.4 Training pipeline
| Step | Existing code | Status |
|---|---|---|
| 1 select eligible base, 2 record version and checkpoint | `lab.py:base_model_version` (name only) | **PARTIAL**: no revision sha |
| 3 to 4 dataset and split | see 3.3 | **PARTIAL** |
| 5 baseline benchmarks | `evaluate.py` (screen steps only) | **PARTIAL** |
| 6 to 8 configure, train, save checkpoints | `trainer.py`, CI workflows (artifacts kept 30 to 90 days) | **WORKING** for screen steps; no sha256 of the adapter |
| 9 to 11 evaluate, compare with baseline, reject regressions | `train-intensive.yml` compares one task; `lab.py:compare` for configs | **PARTIAL**: no check of other abilities for trained weights |
| 12 approve and register | `lab.py:register` (local only) | **PARTIAL**: CI runs are not registered |

Plan: `.github/workflows/model-pipeline.yml` + `scripts/train/pipeline.py` on free GitHub runners: hardware record ->
dataset search for the weakest suite -> data engine -> baseline on frozen and held-out items -> LoRA training sized by
`hardware.plan_training` -> adapter artifact with sha256 -> the same items for the trained model -> decision (improves
and nothing important regresses) -> registry entry on the `shots` branch (`models/registry.json`). Deployment stays
behind the owner's approval.

### 3.5 Evaluation
| Requirement | Existing code | Status |
|---|---|---|
| Tasks relevant to WONBA (code, tools, reasoning, structured output, Arabic, English) | frozen suites in `wonba/evolution/suites/` | **WORKING** for API models through the lab; **MISSING** for local open models on tools (`LocalHFClient` passes no tools) |
| Fixed versioned sets, training and evaluation separate | suite hashes, dev/test splits | **WORKING** |
| Accuracy, regression rate, latency, tokens, resources | lab records score, seconds | **PARTIAL**: no tokens, no resource use |
| Promote only on measurable improvement without regression | `lab.py:regressed`, `sign_test` | **WORKING** for configs; **MISSING** for weights |

Plan: `scripts/train/eval_suites.py` scores a local open model (base or base plus adapter) on the frozen tools suite with
WONBA's real tool schemas, reasoning, coding (real unit tests in the sandbox) and the held-out split of the training data,
recording latency, generated tokens and peak memory. `model_registry.decide()` applies the lab's sign test and regression
rule.

### 3.6 Versioning and rollback
| Requirement | Existing code | Status |
|---|---|---|
| Registry with id, base, version, dataset version, config, checkpoint location, evaluations, status, previous version, rollback | `lab.py` registry (configs; `finetuned` versions only for local training) | **PARTIAL** |
| Never overwrite the original checkpoint | trainer writes into a new folder | **WORKING** locally, not recorded |
| Safe rollback | `lab.py:rollback` | **WORKING** for lab versions |

Plan: `wonba/evolution/model_registry.py`: append-only versions, base recorded by Hugging Face revision sha (the original
weights are never touched), adapters with sha256 per file, `decide`, `approve`, `rollback` (to the previous approved
version), `verify` (sha256 re-check).

### 3.7 Dashboard (owner only)
| Requirement | Existing code | Status |
|---|---|---|
| Active model, trainable models, jobs, datasets, checkpoints, evaluations vs baseline, approved and rejected, resources, errors | `site/evolution.html` (public lab history), desktop `/api/evolution/*` | **MISSING** as one owner-only view |
| Five kinds kept apart | lab kinds `finetuned/model/agent/knowledge` | **PARTIAL** |

Plan: `site/models-lab.html` + `site/assets/models-lab.js`, a part "تطوير النماذج" in the mind group, shown only to the
owner (owner key or the owner's account), data only from `GET /api/models/lab`. Five separate sections: WEIGHT TRAINING,
ADAPTER TRAINING, MEMORY IMPROVEMENT, SKILL ACQUISITION, PROMPT OPTIMIZATION; each shows real records or says plainly that
there are none. Hooks in shared files: one row in `shell.js`, one route line in `server/src/index.ts`.

### System 5: model monitoring
| Requirement | Existing code | Status |
|---|---|---|
| Model availability | `/api/models/check` (owner, by hand), `levels-daily.yml` (daily) | **WORKING** |
| Training failures | GitHub run status only | **MISSING** as a record |
| Evaluation regressions | `lab.py:regression_check` (lab versions) | **PARTIAL** |
| Checkpoint integrity | `embedded.py` sha256 on download | **MISSING** for trained adapters |
| Resource usage, inference errors | `model_log` table (ok, status), `/api/stats` | **PARTIAL** |
| Incidents recorded | none | **MISSING** |

Plan: `wonba/evolution/monitor.py` + `.github/workflows/models-monitor.yml` (daily, small): failed training runs from the
GitHub API, regressions from the registry, sha256 re-check of every registered adapter artifact, availability from
`levels-history.json`; each problem becomes an incident in `models/incidents.json` on `shots` with evidence and the
safe action (rejected candidates are never deployed; a broken checkpoint is marked unusable and the previous approved
version stays). The server endpoint adds today's inference errors from `model_log`.

## Scheduled self-improvement jobs (checked 14 December 2026)
- `levels-daily.yml`: runs every day (scheduled 03:17 UTC; GitHub starts it 11 to 16 hours late) and records real scores
  in `levels-history.json` (last entry 2026-12-13). Working.
- `evolution-eval.yml`: weekly on Monday; only two hand-started runs so far (7 December). Today's scheduled run has not
  started yet (other scheduled runs here start 11 to 16 hours late); checked again at the end of this work.
- `train-*.yml`: started by hand only, by design (hours of runner time). The last real runs are listed above.

## Test D (acceptance) plan
Eligible model: Qwen/Qwen3.5-0.8B (Apache-2.0, open weights, about 0.8 billion parameters). Hardware: recorded by
`hardware.detect()` on the GitHub runner. Weakness: tool choice (66.7%, the weakest suite in the last lab run). Data: a
ready-made tool-calling dataset found by the search step, with a permissive license, cleaned, deduplicated, checked for
contamination and personal data. Training: LoRA within a time budget. Evaluation: base and trained on the same frozen
and held-out items. Decision: reject on regression, otherwise wait for the owner's approval. Result: registered with
the run link, real numbers only. If CI limits stop it, the report says so with the run link.
