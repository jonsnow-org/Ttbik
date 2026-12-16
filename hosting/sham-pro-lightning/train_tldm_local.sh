#!/usr/bin/env bash
set -euo pipefail

# CPU-only, local-only Sham Pro T-LDM head training. No ModelScope reads/writes.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BASE="${SHAM_PRO_LIGHTNING_HOME:-$HOME/sham-pro-lightning}"
ASSETS="${SHAM_LOCAL_MODEL_DIR:-$BASE/assets}"
LOG="${SHAM2_TRAIN_LOG:-$BASE/sham2-tldm-train.log}"
mkdir -p "$ASSETS" "$(dirname "$LOG")"
for f in final_merged.pt sham_small_tokenizer.json; do
  [ -s "$ASSETS/$f" ] || { echo "missing $ASSETS/$f; run prepare_assets.sh first" >&2; exit 2; }
done

# Do not interrupt a running model or trainer.
if pgrep -af 'train_sham2.py|run_sham2\(|sham2_local_train' | grep -v 'pgrep -af' >/dev/null; then
  echo "A Sham training process is already active; leaving it untouched." >&2
  exit 4
fi

free_kb="$(awk '/MemAvailable:/ {print $2}' /proc/meminfo)"
[ "${free_kb:-0}" -ge 8388608 ] || { echo "Need at least 8 GiB available RAM for the frozen Sham Pro body; found ${free_kb:-0} KiB." >&2; exit 5; }
df -Pk "$ASSETS" | awk 'NR==2 {if ($4 < 10485760) {print "Need at least 10 GiB free disk"; exit 1}}'

export SHAM_LIGHTNING_LOCAL_ONLY=1
export SHAM_LOCAL_MODEL_DIR="$ASSETS"
export SHAM_LIGHTNING_ARTIFACT_DIR="$ASSETS/artifacts"
export SHAM_FETCH_ROOT="$BASE/training/inputs"
export TLDM_WORK="$BASE/training/tldm"
mkdir -p "$SHAM_FETCH_ROOT" "$TLDM_WORK"
export SHAM_TLDM_LOCAL_ONLY=1
export SHAM_TLDM=1
export SHAM_TRAINER_JOB=tldm
export SHAM_TRAINER_NAME=sham2
export CUDA_VISIBLE_DEVICES=""
export TOKENIZERS_PARALLELISM=false
export PYTHONUNBUFFERED=1
export SHAM2_DTYPE="${SHAM2_DTYPE:-bf16}"
export SHAM2_SEEDS="${SHAM2_SEEDS:-3}"

cd "$ROOT/ai-system/modelscope-trainer"
python -m pip install --disable-pip-version-check -q "tokenizers<1" numpy pillow transformers sentencepiece
echo "Starting Sham Pro T-LDM head training on Lightning CPU; ModelScope is disabled." | tee -a "$LOG"
python -u -c 'import app; print(app.run_sham2(hours=float(__import__("os").environ.get("SHAM2_HOURS","3.0"))))' 2>&1 | tee -a "$LOG"

[ -s "$ASSETS/sham2_heads.pt" ] || { echo "No gated Sham Pro head was published locally; inspect $LOG. This is not a deployment-ready Sham Pro." >&2; exit 6; }
echo "Sham Pro T-LDM head staged at $ASSETS/sham2_heads.pt"
