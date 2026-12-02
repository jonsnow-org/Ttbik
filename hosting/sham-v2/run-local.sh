#!/usr/bin/env bash
# Start a recovered Sham v2 checkpoint from persistent local storage, without ModelScope.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
RUNTIME="${SHAM_LOCAL_RUNTIME_DIR:-$ROOT/.sham-v2-local-runtime}"
DATA="${SHAM_LOCAL_DATA_DIR:-/data}"
MODEL="${SHAM_LOCAL_MODEL_DIR:-$DATA/model}"

export SHAM_SITE=ai                     # stage the international Sham v2 identity; never route to Sham v1 or Nova
[ -d "$MODEL" ] || { echo "Missing local model directory: $MODEL" >&2; exit 2; }
[ -s "$MODEL/final_merged.pt" ] || { echo "Missing $MODEL/final_merged.pt" >&2; exit 2; }
[ -s "$MODEL/sham_small_tokenizer.json" ] || { echo "Missing $MODEL/sham_small_tokenizer.json" >&2; exit 2; }
LOCAL_TOKEN="${SHAM_LOCAL_API_TOKEN:-}"
[ "${#LOCAL_TOKEN}" -ge 32 ] || { echo "Set SHAM_LOCAL_API_TOKEN to a random secret of at least 32 characters" >&2; exit 2; }

python "$ROOT/scripts/transplant/stage_sham_v2_studio.py" "$RUNTIME"
export SHAM_MS_MODEL="Jonjithup/sham-v2"          # keeps v2/Pro routing identity; no ModelScope fetch in local mode
export SHAM_LOCAL_MODEL_DIR="$(cd "$MODEL" && pwd)"
export SHAM_LOCAL_TLDM_HEAD="${SHAM_LOCAL_TLDM_HEAD:-$MODEL/sham2_heads.pt}"
export SHAM_BANK=0
export SHAM_ALLOW_TEXT_ONLY=1       # the available Kaggle backup contains no image/audio tokenizers
export SHAM_GGUF="${SHAM_GGUF:-0}"               # enable only after disk/RAM benchmarking
export SHAM_GGUF_V2="${SHAM_GGUF_V2:-0}"
export GRADIO_SERVER_NAME=0.0.0.0
export GRADIO_SERVER_PORT="${PORT:-7860}"
cd "$RUNTIME"
exec python app.py
