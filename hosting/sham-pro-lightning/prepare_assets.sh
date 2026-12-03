#!/usr/bin/env bash
set -euo pipefail

# Run inside the newly dedicated Sham Pro Lightning Studio. This stages only the
# audited Sham v2 body and matching text tokenizer from the canonical Kaggle
# checkpoint dataset. Image/audio codecs are trained/resumed separately by
# ai-system/lightning/tokenizer_job.py; this script never copies old Sham 1 files.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ASSETS="${SHAM_LOCAL_MODEL_DIR:-$HOME/sham-pro-lightning/assets}"
mkdir -p "$ASSETS"
export SHAM_LOCAL_MODEL_DIR="$ASSETS"

if ! command -v kaggle >/dev/null 2>&1; then
  python -m pip install --disable-pip-version-check kaggle
fi
if [ ! -f "$HOME/.kaggle/kaggle.json" ] && [ -z "${KAGGLE_API_TOKEN:-}" ] && { [ -z "${KAGGLE_USERNAME:-}" ] || [ -z "${KAGGLE_KEY:-}" ]; }; then
  echo "Kaggle credentials are missing; configure them privately in this Studio, then rerun." >&2
  exit 2
fi

fetch_file() {
  local dataset="$1" filename="$2" target="$ASSETS/$2"
  if [ -s "$target" ]; then echo "cached $filename ($(stat -c%s "$target") bytes)"; return; fi
  local tmp="$ASSETS/.download-$filename"
  rm -f "$tmp" "$tmp.zip"
  kaggle datasets download -d "$dataset" -f "$filename" -p "$ASSETS" -q
  if [ -f "$ASSETS/$filename.zip" ]; then
    python - "$ASSETS/$filename.zip" "$ASSETS" "$filename" <<'PY'
import sys, zipfile
archive, out, wanted = sys.argv[1:]
with zipfile.ZipFile(archive) as z:
    matches=[n for n in z.namelist() if n == wanted or n.endswith("/"+wanted)]
    if len(matches)!=1: raise SystemExit(f"expected exactly one {wanted} in archive, found {len(matches)}")
    info=z.getinfo(matches[0])
    if info.file_size <= 0: raise SystemExit("empty archive member")
    with z.open(matches[0]) as src, open(out+"/"+wanted+".partial","wb") as dst:
        while True:
            b=src.read(8*1024*1024)
            if not b: break
            dst.write(b)
    import os
    os.replace(out+"/"+wanted+".partial", out+"/"+wanted)
PY
    rm -f "$ASSETS/$filename.zip"
  fi
  [ -s "$target" ] || { echo "missing or empty staged file: $target" >&2; exit 3; }
  echo "staged $filename ($(stat -c%s "$target") bytes)"
}

# The primary Sham v2 donor checkpoint is distinct from the old Sham 1 archive.
fetch_file "jonsnowjonsnow/sham-v2-checkpoint" "final_merged.pt"
fetch_file "jonsnowjonsnow/sham-v2-checkpoint" "sham_small_tokenizer.json"
# Image/audio codecs are not borrowed from Sham 1 or another line. The following
# Lightning-local tokenizer_job either resumes the exact v2 codec datasets or
# trains the canonical full-size codecs on real media and saves them locally.

python - "$ASSETS" <<'PY'
from pathlib import Path
import hashlib, json, sys
root=Path(sys.argv[1])
required=("final_merged.pt","sham_small_tokenizer.json")
manifest={}
for name in required:
    p=root/name
    if not p.is_file() or p.stat().st_size <= 0: raise SystemExit(f"missing/empty {name}")
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(8*1024*1024),b""): h.update(b)
    manifest[name]={"bytes":p.stat().st_size,"sha256":h.hexdigest()}
(root/"lightning_asset_manifest.json").write_text(json.dumps({"model":"Sham Pro v2","source":"Kaggle verified Sham v2 body dataset","files":manifest},indent=2))
print("Sham Pro v2 body and text-tokenizer staging gate passed; image/audio codecs are trained or resumed by the dedicated local tokenizer stage.")
PY
