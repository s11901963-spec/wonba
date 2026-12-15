#!/usr/bin/env bash
# Runs *inside the rented GPU pod* (see docs/systems/gpu-training-bridge.md section 4 and
# scripts/gpu_train_ci.py:cmd_run, which passes this script's invocation as the pod's dockerArgs).
# It is the one place that genuinely needs a GPU in this whole bridge: baseline evaluation, the real LoRA
# training step, and candidate evaluation all run the model for real. Everything else (dataset search, the
# data engine, the decide/register step) stays on the free GitHub Actions runner that dispatched this pod,
# because none of it needs a GPU (see model-pipeline.yml, which this reuses unchanged).
#
# Usage (set by gpu_train_ci.py, not run by hand): gpu_train_pod_entry.sh <model> <task> <budget_minutes> <results_branch>
set -euo pipefail

MODEL="$1"; TASK="$2"; BUDGET_MINUTES="$3"; RESULTS_BRANCH="$4"
REPO_SLUG="s11901963-spec/wonba"

echo "== WONBA GPU training pod: $MODEL / $TASK, budget ${BUDGET_MINUTES}m, results -> $RESULTS_BRANCH =="

pip install -q -r requirements.txt transformers peft accelerate pillow torchvision 2>&1 | tail -5

mkdir -p run out/model results

# The exact dataset the orchestrator already built and vetted on the CPU runner is baked into this image's working
# tree (copied in before the pod was created) rather than re-built here, so the pod trains on the same hashed,
# license-checked, cleaned split the owner can already see in the workflow log -- never a second, divergent build.
python scripts/train/pipeline.py base-info --model "$MODEL" --out run/base.json
REVISION=$(jq -r .revision run/base.json)

echo "-- baseline evaluation (untrained model; this is why a GPU is worth renting for a model this size) --"
python scripts/train/eval_suites.py --model "$MODEL" --revision "$REVISION" \
  --tools-schema run/wonba_tools.json --heldout run/data/test.jsonl --suites tools,heldout,reasoning,coding \
  --out results/eval-base.json

echo "-- real LoRA weight training on this GPU --"
python scripts/train/train_lora.py --base "$MODEL" --revision "$REVISION" \
  --data run/data/train.jsonl --val run/data/validation.jsonl --out out/model --budget "$BUDGET_MINUTES" --no-merge
cp out/model/train-info.json results/train-info.json
(cd out/model/adapter && sha256sum -- * > ../../../results/adapter.sha256)

echo "-- candidate evaluation (same fixed items as the baseline) --"
python scripts/train/eval_suites.py --model "$MODEL" --revision "$REVISION" --adapter out/model/adapter \
  --tools-schema run/wonba_tools.json --heldout run/data/test.jsonl --suites tools,heldout,reasoning,coding \
  --out results/eval-tuned.json

echo "-- pushing results to $RESULTS_BRANCH (git push, authenticated with the GH_DISPATCH_TOKEN value injected as an env var -- never written to a file here) --"
git config user.name "wonba-bot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git checkout -q --orphan "$RESULTS_BRANCH" 2>/dev/null || git checkout -q "$RESULTS_BRANCH"
git rm -rfq . >/dev/null 2>&1 || true
mkdir -p adapter
cp -r out/model/adapter/* adapter/
cp results/eval-base.json results/eval-tuned.json results/train-info.json run/base.json .
cat > result.json <<JSON
{"ok": true, "model": "$MODEL", "task": "$TASK", "revision": "$REVISION", "t": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"}
JSON
git add -A
git commit -qm "GPU training pod result: $MODEL ($TASK)"
git push -q "https://x-access-token:${GH_DISPATCH_TOKEN}@github.com/${REPO_SLUG}" "HEAD:$RESULTS_BRANCH" --force
echo "== done =="
