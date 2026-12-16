#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ASSETS="${SHAM_LOCAL_MODEL_DIR:-$HOME/sham-pro-lightning/assets}"
OUT="${SHAM_MOTION_ROWS_WORK:-$HOME/sham-pro-lightning/motion-rows-work}"
mkdir -p "$OUT"
for f in final_merged.pt sham_small_tokenizer.json image_tokenizer.pt motion_tokenizer.pt; do
  [ -s "$ASSETS/$f" ] || { echo "missing $ASSETS/$f; stage the v2 assets and train the motion tokenizer first" >&2; exit 2; }
done
if pgrep -af 'train_sham_v2_motion_rows.py' | grep -v 'pgrep -af' >/dev/null; then
  echo "Motion-row training is already active; leaving it untouched." >&2
  exit 4
fi
free_kb="$(awk '/MemAvailable:/ {print $2}' /proc/meminfo)"
[ "${free_kb:-0}" -ge 10485760 ] || { echo "Need at least 10 GiB available RAM for frozen-body CPU training; found ${free_kb:-0} KiB." >&2; exit 5; }

export SHAM_LIGHTNING_LOCAL_ONLY=1
export SHAM_LOCAL_MODEL_DIR="$ASSETS"
export SHAM_FACTORY_DIR="$HOME/sham-pro-lightning/training"
export SHAM_FETCH_ROOT="$SHAM_FACTORY_DIR/inputs"
mkdir -p "$SHAM_FETCH_ROOT"
export CUDA_VISIBLE_DEVICES=""
export TOKENIZERS_PARALLELISM=false
export PYTHONUNBUFFERED=1
export SHAM_TEXT_VOCAB="${SHAM_TEXT_VOCAB:-151936}"
cd "$ROOT"
python -m pip install --disable-pip-version-check -q "tokenizers<1" numpy pillow transformers sentencepiece datasets av
python -u scripts/transplant/train_sham_v2_motion_rows.py \
  --model_dir "$ASSETS" --out "$OUT" \
  --clips "${SHAM_MOTION_ROWS_CLIPS:-200}" \
  --rounds "${SHAM_MOTION_ROWS_ROUNDS:-2}" \
  --epochs "${SHAM_MOTION_ROWS_EPOCHS:-30}" \
  --minutes "${SHAM_MOTION_ROWS_MINUTES:-180}" --publish

[ -s "$ASSETS/motion_rows.pt" ] || { echo "Motion-row held-out gate did not publish a local asset; full video remains disabled." >&2; exit 6; }
echo "Gated Sham Pro motion_rows.pt saved to $ASSETS"
