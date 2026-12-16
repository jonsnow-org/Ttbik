#!/usr/bin/env bash
set -Eeuo pipefail

# Resumable, full Sham Pro provisioning on its own newly assigned Lightning CPU Studio.
# Rerun this same command after Lightning's mandatory recycle: passed stages are
# reused and unfinished local stages resume from their dedicated checkpoints.
# Every asset and work directory is scoped to SHAM_PRO_LIGHTNING_HOME; no legacy
# training workspace, ModelScope download path or running process is reused/stopped.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BASE="${SHAM_PRO_LIGHTNING_HOME:-$HOME/sham-pro-lightning}"
ASSETS="${SHAM_LOCAL_MODEL_DIR:-$BASE/assets}"
TRAIN="${SHAM_FACTORY_DIR:-$BASE/training}"
ROWS_WORK="${SHAM_MOTION_ROWS_WORK:-$TRAIN/motion-rows-work}"
LOG="$BASE/provision.log"

fail() { printf '[sham-pro-publish] BLOCKED: %s\n' "$*" >&2; exit 42; }
log() { printf '[sham-pro-publish] %s\n' "$*" | tee -a "$LOG"; }
has() { [[ -s "$1" ]]; }

[[ -f "$ROOT/ai-system/modelscope-sham/app.py" ]] || fail "Run from a clean Ttbik checkout."
[[ -f "$ROOT/ai-system/modelscope-trainer/app.py" ]] || fail "Sham T-LDM trainer app is missing."
[[ -f "$ROOT/ai-system/colab/sham_small/serve.py" ]] || fail "Canonical v2 runtime is missing."
[[ "$(uname -m)" == "x86_64" ]] || fail "This CPU runtime requires x86_64."
[[ "$(nproc)" -ge 4 ]] || fail "At least four CPU cores are required."

mkdir -p "$ASSETS" "$TRAIN/inputs" "$TRAIN/tldm" "$TRAIN/motion" "$ROWS_WORK" "$BASE/artifacts"
chmod 700 "$BASE" "$ASSETS" "$TRAIN" "$ROWS_WORK"

# Force the local-only training contract in every child, irrespective of stale Studio environment.
# ModelScope credentials remain available only through the source-staging step below.
export SHAM_PRO_LIGHTNING_HOME="$BASE"
export SHAM_LOCAL_MODEL_DIR="$ASSETS"
export SHAM_LIGHTNING_LOCAL_ONLY=1
export SHAM_TLDM_LOCAL_ONLY=1
export SHAM_LIGHTNING_ARTIFACT_DIR="$BASE/artifacts"
export SHAM_FACTORY_DIR="$TRAIN"
export SHAM_FETCH_ROOT="$TRAIN/inputs"
export TLDM_WORK="$TRAIN/tldm"
export SHAM_MOTION_ROWS_WORK="$ROWS_WORK"
export SHAM_HEAD_SOURCE=modelScope
export SHAM_BANK=0
export SHAM_GGUF_V2=0
export SHAM_TLDM=1
export SHAM_PRO_REQUIRE_FULL=1
export SHAM_LIGHTNING_REQUIRE_AUTH=1
export CUDA_VISIBLE_DEVICES=""
export TOKENIZERS_PARALLELISM=false
export PYTHONUNBUFFERED=1

# Authenticate the current Studio identity before any download or training begins.
python3 "$ROOT/ai-system/lightning/verify_studio_target.py" sham-pro

# Idempotent re-entry after a completed deploy: verify the existing local service
# and reprint its owner-only secret commands without starting a second server.
TOKEN_FILE="$BASE/sham-pro.token"
ENDPOINT_FILE="$BASE/endpoint.url"
PID_FILE="$BASE/server.pid"
if [[ -s "$TOKEN_FILE" && -s "$ENDPOINT_FILE" && -s "$PID_FILE" ]]; then
  EXISTING_PID="$(cat "$PID_FILE")"
  if [[ "$EXISTING_PID" =~ ^[0-9]+$ ]] && kill -0 "$EXISTING_PID" 2>/dev/null; then
    TOKEN_VALUE="$(cat "$TOKEN_FILE")"
    if curl --silent --show-error --fail --max-time 8 -H "Authorization: Bearer $TOKEN_VALUE" http://127.0.0.1:7861/gradio_api/info >/dev/null; then
      ENDPOINT_VALUE="$(cat "$ENDPOINT_FILE")"
      log "An authenticated Sham Pro process is already serving at $ENDPOINT_VALUE; leaving it untouched."
      printf '/secret AI_SHAM_V2_LIGHTNING_TOKEN %s\n' "$TOKEN_VALUE"
      printf '/secret AI_SHAM_V2_LIGHTNING_URL %s\n' "$ENDPOINT_VALUE"
      exit 0
    fi
    fail "An existing Sham Pro PID is alive but the authenticated status endpoint did not answer. The process was left untouched; inspect $BASE/server.log."
  fi
fi

# Kaggle credentials are needed only if the canonical v2 body/text-tokenizer have to be staged.
# A fully cached Sham Pro workspace can resume its remaining local stages without re-authenticating Kaggle here.
if ! has "$ASSETS/final_merged.pt" || ! has "$ASSETS/sham_small_tokenizer.json"; then
  if [[ -z "${KAGGLE_API_TOKEN:-}" && ! -s "$HOME/.kaggle/kaggle.json" && ( -z "${KAGGLE_USERNAME:-}" || -z "${KAGGLE_KEY:-}" ) ]]; then
    fail "Kaggle credentials are missing and the canonical Sham v2 body/text-tokenizer are not cached. Configure them privately in this Studio."
  fi
fi

# Refuse accidental co-location with Nova or another model/trainer. Never kill anything.
python3 - "$ROOT" <<'PY'
import glob, os, sys, shutil
root = os.path.realpath(sys.argv[1])
found = []
for entry in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        pid = int(entry.split("/")[2])
        if pid in {os.getpid(), os.getppid()}:
            continue
        raw = open(entry, "rb").read().replace(b"\0", b" ").decode("utf-8", "ignore")
        if root in raw and any(name in raw for name in (
            "modelscope-coder/app.py", "modelscope-sham/app.py",
            "train_sham2.py", "train_sham_v2_motion_rows.py", "motion_job.py",
        )):
            found.append((pid, raw[:180]))
    except Exception:
        pass
if found:
    for pid, cmd in found:
        print(f"protected process pid={pid}: {cmd}")
    raise SystemExit("A model/training process is already active. Nothing was stopped.")
mem = {}
for line in open("/proc/meminfo"):
    if line.startswith(("MemTotal:", "MemAvailable:")):
        k, v, *_ = line.split()
        mem[k[:-1]] = int(v) * 1024
free = shutil.disk_usage(os.path.expanduser("~")).free
print(f"Preflight: RAM available {mem.get('MemAvailable',0)/2**30:.1f} GiB; disk free {free/2**30:.1f} GiB")
if mem.get("MemAvailable", 0) < 10 * 2**30:
    raise SystemExit("Need at least 10 GiB free RAM for body, T-LDM and motion-row gates.")
if free < 20 * 2**30:
    raise SystemExit("Need at least 20 GiB free disk for Sham Pro assets and training checkpoints.")
PY

# 1. Stage and verify the canonical Sham v2 body, Pro head and any published
# media/motion assets directly from the approved private ModelScope CN repositories.
# The downloader verifies remote SHA-256 metadata and the head/body binding even
# when the files were already cached from an earlier run.
log "Stage 1/7: verifying/staging canonical Sham Pro lineage from ModelScope CN."
bash "$ROOT/hosting/sham-pro-lightning/prepare_assets.sh" 2>&1 | tee -a "$LOG"
for f in final_merged.pt sham_small_tokenizer.json sham2_heads.pt sham2_results.json sham2_heads_body_sha256.txt; do
  has "$ASSETS/$f" || fail "Stage 1 did not produce the required ModelScope CN asset $f."
done
# The private ModelScope token is not passed to training or the serving process.
unset MODELSCOPE_API_TOKEN MODELSCOPE_TOKEN MODELSCOPE_AI_TOKEN 2>/dev/null || true

# 2. Build/resume the two canonical v2 modality codecs locally.
# The tokenizer job reads only its dedicated Sham Pro directory; no old home-level Sham / Sham-factory paths.
TOK_OK="$(python3 - "$ASSETS" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
for kind, minimum_bytes in (("image", 100_000_000), ("audio", 20_000_000)):
    weight = root / f"{kind}_tokenizer.pt"
    progress = root / f"{kind}_tokenizer_progress.json"
    if not weight.is_file() or weight.stat().st_size < minimum_bytes or not progress.is_file():
        print("0"); raise SystemExit(0)
    try:
        data = json.loads(progress.read_text(encoding="utf-8"))
        if int(data.get("steps", 0) or 0) <= 0 or int(data.get("samples_consumed", data.get("samples", 0)) or 0) <= 0:
            print("0"); raise SystemExit(0)
    except Exception:
        print("0"); raise SystemExit(0)
print("1")
PY
)"
if [[ "$TOK_OK" == "1" ]]; then
  log "Stage 2/7 already complete: matching trained v2 image/audio codecs are cached."
else
  log "Stage 2/7: resuming or training Sham Pro's own image/audio v2 codecs on real media."
  python -m pip install --disable-pip-version-check --no-warn-script-location "tokenizers<1" numpy pillow transformers sentencepiece datasets soundfile librosa
  SHAM_FACTORY_DIR="$TRAIN/tokenizers" SHAM_TOK_HOURS="${SHAM_TOK_HOURS:-3.3}" \
    python -u "$ROOT/ai-system/lightning/tokenizer_job.py" 2>&1 | tee -a "$LOG"
fi
python3 - "$ASSETS" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
for kind, minimum_bytes in (("image", 100_000_000), ("audio", 20_000_000)):
    weight = root / f"{kind}_tokenizer.pt"
    progress = root / f"{kind}_tokenizer_progress.json"
    if not weight.is_file() or weight.stat().st_size < minimum_bytes:
        raise SystemExit(f"Sham Pro v2 {kind} tokenizer is missing or below the canonical size; refusing cross-model fallback.")
    data = json.loads(progress.read_text(encoding="utf-8"))
    if int(data.get("steps", 0) or 0) <= 0 or int(data.get("samples_consumed", data.get("samples", 0)) or 0) <= 0:
        raise SystemExit(f"Sham Pro v2 {kind} tokenizer has no real training progress.")
print("Verified locally trained v2 image/audio tokenizer pair and nonzero training progress.")
PY

# 3. Run the real media-linked v2 body stage. This creates media_stage_report.json,
# which binds the final body and both modality codecs to all held-out text/tool/media-link gates.
MEDIA_OK="$(python3 - "$ASSETS" <<'PY'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""): h.update(block)
    return h.hexdigest()
try:
    report = json.loads((root / "media_stage_report.json").read_text(encoding="utf-8"))
    ok = (report.get("gate", {}).get("ok") is True
          and report.get("body_sha256") == sha(root / "final_merged.pt")
          and report.get("image_tokenizer_sha256") == sha(root / "image_tokenizer.pt")
          and report.get("audio_tokenizer_sha256") == sha(root / "audio_tokenizer.pt"))
    print("1" if ok else "0")
except Exception:
    print("0")
PY
)"
if [[ "$MEDIA_OK" == "1" ]]; then
  log "Stage 3/7 already complete: held-out media-linked Sham v2 body and tokenizer provenance match."
else
  log "Stage 3/7: training/resuming the frozen-body Sham v2 media stage with held-out text, tools and four image/audio link gates."
  export SHAM_V2_WORK="$TRAIN/media-stage"
  export SHAM_V2_MEDIA_HOURS="${SHAM_V2_MEDIA_HOURS:-4.0}"
  python -u - "$ROOT" <<'PY' 2>&1 | tee -a "$LOG"
import os, sys
root = sys.argv[1]
sys.path.insert(0, os.path.join(root, "ai-system", "colab", "sham_small"))
from sham_v2_media_job import run
result = run(hours=float(os.environ["SHAM_V2_MEDIA_HOURS"]), work=os.environ["SHAM_V2_WORK"])
print("Sham Pro media stage:", {k: result.get(k) for k in ("published", "gate_ok", "step", "hours", "local_only")}, flush=True)
if result.get("published") is not True or result.get("gate_ok") is not True or result.get("local_only") is not True:
    raise SystemExit("Sham Pro media stage did not pass its local held-out gates; serving assets remain unchanged.")
PY
fi
python3 - "$ASSETS" <<'PY'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""): h.update(block)
    return h.hexdigest()
report = json.loads((root / "media_stage_report.json").read_text(encoding="utf-8"))
if report.get("gate", {}).get("ok") is not True:
    raise SystemExit("Sham Pro media-stage held-out gate is not green.")
for field, name in (("body_sha256", "final_merged.pt"), ("image_tokenizer_sha256", "image_tokenizer.pt"), ("audio_tokenizer_sha256", "audio_tokenizer.pt")):
    if report.get(field) != sha(root / name):
        raise SystemExit(f"Sham Pro media report provenance mismatch: {name}")
print("Verified: the final v2 body, image/audio codecs and held-out media-stage report have matching SHA-256 fingerprints.")
PY

# 4. Train the Pro identity + T-LDM head for this exact gated media-stage body.
HEAD_OK="$(python3 - "$ASSETS" <<'PY'
import hashlib, pathlib, sys
root = pathlib.Path(sys.argv[1])
try:
    h = hashlib.sha256()
    with (root / "final_merged.pt").open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""): h.update(block)
    ok = ((root / "sham2_heads.pt").is_file() and (root / "sham2_heads.pt").stat().st_size > 0
          and (root / "sham2_results.json").is_file()
          and (root / "sham2_heads_body_sha256.txt").read_text(encoding="utf-8").strip() == h.hexdigest())
    print("1" if ok else "0")
except Exception:
    print("0")
PY
)"
if [[ "$HEAD_OK" == "1" ]]; then
  log "Stage 4/7 already complete: Sham Pro identity/T-LDM head matches the current media-gated body."
else
  log "Stage 4/7: training/resuming the frozen-body Sham Pro T-LDM + identity LoRA head locally."
  bash "$ROOT/hosting/sham-pro-lightning/train_tldm_local.sh" 2>&1 | tee -a "$LOG"
fi
has "$ASSETS/sham2_heads.pt" || fail "Gated Sham Pro identity/T-LDM head is not present."
has "$ASSETS/sham2_results.json" || fail "The T-LDM held-out report is missing."
# 5. A valid motion codec is one that beats the previous-frame slideshow baseline.
MOTION_OK=0
if has "$ASSETS/motion_tokenizer.pt" && has "$ASSETS/motion_tokenizer_progress.json"; then
  MOTION_OK="$(python3 - "$ASSETS/motion_tokenizer_progress.json" <<'PY'
import json, sys
try:
    p=json.load(open(sys.argv[1], encoding="utf-8"))
    print("1" if p.get("beats_slideshow") is True else "0")
except Exception:
    print("0")
PY
)"
fi
if [[ "$MOTION_OK" == "1" ]]; then
  log "Stage 5/7 already complete: the local motion codec beats the slideshow baseline."
else
  log "Stage 5/7: installing real-video CPU dependencies, then training/resuming the native motion tokenizer."
  python -m pip install --disable-pip-version-check --no-warn-script-location datasets av imageio imageio-ffmpeg
  SHAM_MOTION_HOURS="${SHAM_MOTION_HOURS:-3}" \
    python -u "$ROOT/ai-system/lightning/motion_job.py" 2>&1 | tee -a "$LOG"
fi
has "$ASSETS/motion_tokenizer.pt" || fail "Native motion tokenizer did not produce a local asset."
python3 - "$ASSETS/motion_tokenizer_progress.json" <<'PY'
import json, sys
p=json.load(open(sys.argv[1], encoding="utf-8"))
if p.get("beats_slideshow") is not True:
    raise SystemExit("Motion tokenizer does not beat the previous-frame/slideshow baseline.")
PY

# 4. Motion rows are tied to this exact motion tokenizer. Discard/retrain rows if its SHA changed.
MOTION_SHA="$(sha256sum "$ASSETS/motion_tokenizer.pt" | awk '{print $1}')"
ROWS_OK="$(python3 - "$ASSETS/motion_rows_progress.json" "$MOTION_SHA" <<'PY'
import json, sys
try:
    p=json.load(open(sys.argv[1], encoding="utf-8"))
    print("1" if p.get("passes") is True and p.get("motion_tokenizer_sha") == sys.argv[2] else "0")
except Exception:
    print("0")
PY
)"
if [[ "$ROWS_OK" == "1" ]] && has "$ASSETS/motion_rows.pt"; then
  log "Stage 6/7 already complete: gated motion rows match the current motion tokenizer."
else
  rm -f "$ASSETS/motion_rows.pt" "$ASSETS/motion_rows_progress.json"
  log "Stage 6/7: training/resuming native motion-token rows against this exact body/tokenizer."
  bash "$ROOT/hosting/sham-pro-lightning/train_motion_rows_local.sh" 2>&1 | tee -a "$LOG"
fi
has "$ASSETS/motion_rows.pt" || fail "Motion rows did not pass the held-out NLL gate."
python3 - "$ASSETS/motion_rows_progress.json" "$MOTION_SHA" <<'PY'
import json, sys
p=json.load(open(sys.argv[1], encoding="utf-8"))
if p.get("passes") is not True or p.get("motion_tokenizer_sha") != sys.argv[2]:
    raise SystemExit("Motion rows are not gated for the current native motion tokenizer.")
PY

# 5. Deployment validates every asset, identity/T-LDM state and full native-video state.
log "Stage 7/7: deploying and verifying all seven Sham Pro assets."
# The deployer prints the private bearer token once for the owner to store with Athar.
# Do not pipe this output through tee: credentials must never enter provision.log.
bash "$ROOT/hosting/sham-pro-lightning/deploy_inside_studio.sh"
log "Full Sham Pro deployment completed. Save the verified endpoint/token lines above privately with the Athar /secret command."
