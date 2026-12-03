#!/usr/bin/env bash
set -Eeuo pipefail

# Resumable, full Sham Pro provisioning on its own Lightning CPU Studio.
# Rerun this same command after Lightning's mandatory recycle: passed stages are
# reused, unfinished motion training resumes from its local working checkpoint.
# This script never reads old ~/sham or ~/sham_factory, never calls ModelScope,
# and never kills an existing process.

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

# Force the local-only contract in every child, irrespective of stale Studio environment.
export SHAM_PRO_LIGHTNING_HOME="$BASE"
export SHAM_LOCAL_MODEL_DIR="$ASSETS"
export SHAM_LIGHTNING_LOCAL_ONLY=1
export SHAM_TLDM_LOCAL_ONLY=1
export SHAM_LIGHTNING_ARTIFACT_DIR="$BASE/artifacts"
export SHAM_FACTORY_DIR="$TRAIN"
export SHAM_FETCH_ROOT="$TRAIN/inputs"
export TLDM_WORK="$TRAIN/tldm"
export SHAM_MOTION_ROWS_WORK="$ROWS_WORK"
export SHAM_HEAD_SOURCE=kaggle
export SHAM_BANK=0
export SHAM_GGUF_V2=0
export SHAM_TLDM=1
export SHAM_PRO_REQUIRE_FULL=1
export SHAM_LIGHTNING_REQUIRE_AUTH=1
export CUDA_VISIBLE_DEVICES=""
export TOKENIZERS_PARALLELISM=false
export PYTHONUNBUFFERED=1
unset MODELSCOPE_API_TOKEN MODELSCOPE_TOKEN MODELSCOPE_AI_TOKEN 2>/dev/null || true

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
      printf '/secret AI_SHAM_V2_LIGHTNING_TOKEN %s\\n' "$TOKEN_VALUE"
      printf '/secret AI_SHAM_V2_LIGHTNING_URL %s\\n' "$ENDPOINT_VALUE"
      exit 0
    fi
    fail "An existing Sham Pro PID is alive but the authenticated status endpoint did not answer. The process was left untouched; inspect $BASE/server.log."
  fi
fi

# Kaggle supplies only the already-audited v2 body/tokenizer and real training clips.
if [[ -z "${KAGGLE_API_TOKEN:-}" && ! -s "$HOME/.kaggle/kaggle.json" && ( -z "${KAGGLE_USERNAME:-}" || -z "${KAGGLE_KEY:-}" ) ]]; then
  fail "Kaggle credentials are missing. Configure them privately in this Studio before staging/training."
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

# 1. Stage the exact Sham v2 body and the matching image/audio codecs.
if has "$ASSETS/final_merged.pt" && has "$ASSETS/sham_small_tokenizer.json" \
   && has "$ASSETS/image_tokenizer.pt" && has "$ASSETS/audio_tokenizer.pt"; then
  log "Stage 1/5 already complete: canonical v2 body and image/audio tokenizers exist."
else
  log "Stage 1/5: staging the canonical Sham v2 body and image/audio tokenizers from Kaggle."
  bash "$ROOT/hosting/sham-pro-lightning/prepare_assets.sh" 2>&1 | tee -a "$LOG"
fi
for f in final_merged.pt sham_small_tokenizer.json image_tokenizer.pt audio_tokenizer.pt; do
  has "$ASSETS/$f" || fail "Staging did not produce $f."
done

# 2. Head files are copied into assets only after the trainer's two held-out gates pass.
if has "$ASSETS/sham2_heads.pt" && has "$ASSETS/sham2_results.json"; then
  log "Stage 2/5 already complete: gated Sham Pro identity/T-LDM head exists."
else
  log "Stage 2/5: training the frozen-body T-LDM + identity LoRA head locally."
  bash "$ROOT/hosting/sham-pro-lightning/train_tldm_local.sh" 2>&1 | tee -a "$LOG"
fi
has "$ASSETS/sham2_heads.pt" || fail "Gated Sham Pro identity/T-LDM head is not present."
has "$ASSETS/sham2_results.json" || fail "The T-LDM held-out report is missing."

# 3. A valid motion codec is one that beats the previous-frame slideshow baseline.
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
  log "Stage 3/5 already complete: the local motion codec beats the slideshow baseline."
else
  log "Stage 3/5: installing real-video CPU dependencies, then training/resuming the native motion tokenizer."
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
  log "Stage 4/5 already complete: gated motion rows match the current motion tokenizer."
else
  rm -f "$ASSETS/motion_rows.pt" "$ASSETS/motion_rows_progress.json"
  log "Stage 4/5: training/resuming native motion-token rows against this exact body/tokenizer."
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
log "Stage 5/5: deploying and verifying all seven Sham Pro assets."
# The deployer prints the private bearer token once for the owner to store with Athar.
# Do not pipe this output through tee: credentials must never enter provision.log.
bash "$ROOT/hosting/sham-pro-lightning/deploy_inside_studio.sh"
log "Full Sham Pro deployment completed. Save the verified endpoint/token lines above privately with the Athar /secret command."
