#!/usr/bin/env bash
set -Eeuo pipefail

# Stage Sham Pro only from its canonical private ModelScope CN repositories.
# This never touches Sham 1, Kaggle, old workspaces, or Nova assets.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ASSETS="${SHAM_LOCAL_MODEL_DIR:-$HOME/sham-pro-lightning/assets}"
mkdir -p "$ASSETS"
chmod 700 "$ASSETS"
export SHAM_LOCAL_MODEL_DIR="$ASSETS"

if [[ -z "${MODELSCOPE_API_TOKEN:-}" && -z "${MODELSCOPE_TOKEN:-}" ]]; then
  echo "ModelScope CN credentials are missing; set MODELSCOPE_TOKEN privately in this Studio." >&2
  exit 2
fi
python -m pip install --disable-pip-version-check --no-warn-script-location "modelscope-hub==0.7.2"
python "$ROOT/hosting/modelscope-cn/stage_sham_pro_assets.py" "$ASSETS"

for filename in final_merged.pt sham_small_tokenizer.json sham2_heads.pt sham2_results.json sham2_heads_body_sha256.txt; do
  [[ -s "$ASSETS/$filename" ]] || { echo "Missing canonical Sham Pro source asset: $filename" >&2; exit 3; }
done
echo "Sham Pro ModelScope CN source assets and head/body provenance verified."
