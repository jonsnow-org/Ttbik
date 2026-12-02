#!/usr/bin/env bash
# Build the no-ModelScope CPU image for a persistent host with /data/model populated.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TAG="${1:-sham-v2:local-cpu}"
CTX="$(mktemp -d)"
trap 'rm -rf "$CTX"' EXIT
mkdir -p "$CTX/app"
export SHAM_SITE=ai                     # package the international Sham v2 identity
python3 "$ROOT/scripts/transplant/stage_sham_v2_studio.py" "$CTX/app"
cp "$ROOT/hosting/sham-v2/Dockerfile.local" "$CTX/Dockerfile"
cp "$ROOT/hosting/sham-v2/requirements.local.txt" "$CTX/app/requirements.local.txt"
"${DOCKER:-docker}" build -t "$TAG" "$CTX"
echo "built $TAG (local model expected at /data/model)"
