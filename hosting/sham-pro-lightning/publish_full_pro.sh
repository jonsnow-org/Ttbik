#!/usr/bin/env bash
set -Eeuo pipefail

# Complete Sham Pro provisioning on its own Lightning CPU Studio.
# It never reads old ~/sham or ~/sham_factory, never calls ModelScope,
# never stops a running process, and refuses to claim full Pro until every gate passes.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BASE="${SHAM_PRO_LIGHTNING_HOME:-$HOME/sham-pro-lightning}"
ASSETS="${SHAM_LOCAL_MODEL_DIR:-$BASE/assets}"
TRAIN="${SHAM_FACTORY_DIR:-$BASE/training}"
LOG="$BASE/provision.log"

fail() { printf '[sham-pro-publish] BLOCKED: %s\n' "$*" >&2; exit 42; }
log() { printf '[sham-pro-publish] %s\n' "$*" | tee -a "$LOG"; }

[[ -f "$ROOT/ai-system/modelscope-sham/app.py" ]] || fail "Run from a clean Ttbik checkout."
[[ -f "$ROOT/ai-system/modelscope-trainer/app.py" ]] || fail "Sham T-LDM trainer app is missing."
[[ -f "$ROOT/ai-system/colab/sham_small/serve.py" ]] || fail "Canonical v2 runtime is missing."
[[ "$(uname -m)" == "x86_64" ]] || fail "This CPU runtime requires x86_64."
[[ "$(nproc)" -ge 4 ]] || fail "At least four CPU cores are required."

mkdir -p "$ASSETS" "$TRAIN" "$BASE/artifacts" "$TRAIN/inputs" "$TRAIN/tldm" "$TRAIN/motion"
chmod 700 "$BASE" "$ASSETS" "$TRAIN"

# Force the local-only contract in every child, regardless of stale Studio environment.
export SHAM_PRO_LIGHTNING_HOME="$BASE"
export SHAM_LOCAL_MODEL_DIR="$ASSETS"
export SHAM_LIGHTNING_LOCAL_ONLY=1
export SHAM_TLDM_LOCAL_ONLY=1
export SHAM_LIGHTNING_ARTIFACT_DIR="$BASE/artifacts"
export SHAM_FACTORY_DIR="$TRAIN"
export SHAM_FETCH_ROOT="$TRAIN/inputs"
export TLDM_WORK="$TRAIN/tldm"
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

# Real clips are staged from the configured Kaggle dataset credentials; no secret is printed.
if [[ -z "${KAGGLE_API_TOKEN:-}" && ! -s "$HOME/.kaggle/kaggle.json" && ! ( -n "${KAGGLE_USERNAME:-}" && -n "${KAGGLE_KEY:-}" ) ]]; then
  fail "Kaggle credentials are missing. Configure them privately in this Studio before asset staging/training."
fi

# Reject accidental co-location with Nova or another model/trainer. Never kill anything.
python3 - "$ROOT" <<'PY'
import glob, os, sys
root = os.path.realpath(sys.argv[1])
found = []
for entry in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        pid = int(entry.split("/")[2])
        raw = open(entry, "rb").read().replace(b"\0", b" ").decode("utf-8", "ignore")
        if root in raw and any(name in raw for name in (
            "modelscope-coder/app.py", "modelscope-sham/app.py",
            "train_sham2.py", "train_sham_v2_motion_rows.py", "motion_job.py",
        )):
            if pid != os.getpid() and pid != os.getppid():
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
import shutil
free = shutil.disk_usage(os.path.expanduser("~")).free
print(f"Preflight: RAM available {mem.get('MemAvailable',0)/2**30:.1f} GiB; disk free {free/2**30:.1f} GiB")
if mem.get("MemAvailable", 0) < 9 * 2**30:
    raise SystemExit("Need at least 9 GiB free RAM for the full Sham Pro training/deployment sequence.")
if free < 20 * 2**30:
    raise SystemExit("Need at least 20 GiB free disk for the body, tokenizers, training checkpoints and runtime.")
PY

log "Step 1/5: stage the canonical Sham v2 body and image/audio tokenizers from Kaggle."
bash "$ROOT/hosting/sham-pro-lightning/prepare_assets.sh" 2>&1 | tee -a "$LOG"

for f in final_merged.pt sham_small_tokenizer.json image_tokenizer.pt audio_tokenizer.pt; do
  [[ -s "$ASSETS/$f" ]] || fail "Staging did not produce $f."
done

log "Step 2/5: train the frozen-body T-LDM + identity LoRA head on this Studio."
bash "$ROOT/hosting/sham-pro-lightning/train_tldm_local.sh" 2>&1 | tee -a "$LOG"
[[ -s "$ASSETS/sham2_heads.pt" ]] || fail "Gated Sham Pro identity/T-LDM head is not present after training."

log "Step 3/5: train the native motion tokenizer on real consecutive video frames."
SHAM_MOTION_HOURS="${SHAM_MOTION_HOURS:-3}" \
  python -u "$ROOT/ai-system/lightning/motion_job.py" 2>&1 | tee -a "$LOG"
[[ -s "$ASSETS/motion_tokenizer.pt" ]] || fail "Native motion tokenizer did not pass the slideshow gate."
python3 - "$ASSETS/motion_tokenizer_progress.json" <<'PY'
import json, sys
p = json.load(open(sys.argv[1], encoding="utf-8"))
if not p.get("beats_slideshow", False):
    raise SystemExit("Motion tokenizer does not beat the previous-frame/slideshow baseline.")
PY

log "Step 4/5: train motion rows against the exact local v2 body and trained tokenizer."
bash "$ROOT/hosting/sham-pro-lightning/train_motion_rows_local.sh" 2>&1 | tee -a "$LOG"
[[ -s "$ASSETS/motion_rows.pt" ]] || fail "Motion rows did not pass the held-out NLL gate."

log "Step 5/5: deploy and verify the seven-asset full Sham Pro runtime."
bash "$ROOT/hosting/sham-pro-lightning/deploy_inside_studio.sh" 2>&1 | tee -a "$LOG"

log "Full Sham Pro deployment script completed. Read the verified endpoint/token lines above and save them privately using Athar /secret."
