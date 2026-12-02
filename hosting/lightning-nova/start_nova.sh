#!/usr/bin/env bash
set -Eeuo pipefail

# Nova's independent, CPU-only runtime on the owner's existing free Lightning Studio.
# Never downloads from ModelScope and never reads or writes Sham/Kaggle credentials.
REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
APP_DIR="$REPO_ROOT/ai-system/modelscope-coder"
BASE_DIR="${NOVA_LIGHTNING_HOME:-$HOME/nova-lightning}"
MODEL_DIR="$BASE_DIR/models"
MODEL_ID="unsloth/Qwen3.5-9B-GGUF"
MODEL_REVISION="3885219b6810b007914f3a7950a8d1b469d598a5"
MODEL_FILE="Qwen3.5-9B-Q4_K_M.gguf"
MMPROJ_FILE="mmproj-F16.gguf"
PORT="${PORT:-7860}"

log() { printf '[nova-lightning] %s\n' "$*" ; }
fail() { log "ERROR: $*"; exit 1; }

[[ -n "${CODER_API_TOKEN:-}" ]] || fail "CODER_API_TOKEN missing; refusing to start a public API"
[[ "${NOVA_LIGHTNING_REQUIRE_AUTH:-1}" == "1" ]] || fail "API authentication must remain enabled"
[[ "$(uname -m)" == "x86_64" ]] || fail "the pinned llama.cpp binary requires x86_64 (found $(uname -m))"

# Never interrupt another engineer's or Sham's work in this shared Studio.
if ! python3 - <<'PY'
import glob, os, sys
blocked = (
    "media_factory.py", "tokenizer_job.py", "sham_live.py", "sham_live.run",
    "sham_v2_train.py", "train_sham_gpu.sh", "modelscope-sham", "sham-trainer",
)
found = []
for entry in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        pid = int(entry.split("/")[2])
        if pid == os.getpid():
            continue
        raw = open(entry, "rb").read().replace(b"\\0", b" ").decode("utf-8", "ignore").lower()
        if any(x.lower() in raw for x in blocked):
            found.append((pid, next(x for x in blocked if x.lower() in raw.lower())))
    except Exception:
        pass
if found:
    for pid, label in found:
        print(f"[nova-lightning] protected active process: pid={pid} kind={label}", flush=True)
    sys.exit(42)
PY
then
  fail "a previous Sham training/media process is active; nothing was stopped or overwritten"
fi

# Studio-home files persist across Lightning's four-hour restart and are separate
# from Lightning Drive's 10 GB free shared-storage allowance.
python3 - "$HOME" <<'PY'
import shutil, sys
home = sys.argv[1]
usage = shutil.disk_usage(home)
required = 8 * 1024**3
print(f"[nova-lightning] Studio-home disk: free={usage.free/1024**3:.2f} GiB total={usage.total/1024**3:.2f} GiB", flush=True)
if usage.free < required:
    raise SystemExit(f"need at least {required/1024**3:.1f} GiB free in Studio home for the pinned Qwen3.5-9B GGUF, vision file, and runtime")
PY

mkdir -p "$BASE_DIR" "$MODEL_DIR"
chmod 700 "$BASE_DIR" "$MODEL_DIR"

# Persistent model cache: download exact upstream public files, pinned to one immutable Hub revision.
if ! python3 -c 'import gradio, huggingface_hub' >/dev/null 2>&1; then
  python3 -m pip install --disable-pip-version-check --no-warn-script-location "gradio==6.29.1" "huggingface_hub>=0.34,<2"
fi

python3 - "$MODEL_DIR" "$MODEL_ID" "$MODEL_REVISION" "$MODEL_FILE" "$MMPROJ_FILE" <<'PY'
import os, sys
from pathlib import Path
from huggingface_hub import hf_hub_download

directory, repo, revision, model_file, mmproj_file = sys.argv[1:]
target = Path(directory)
target.mkdir(parents=True, exist_ok=True)

for filename, minimum in ((model_file, 5_000_000_000), (mmproj_file, 800_000_000)):
    path = target / filename
    if path.is_file() and path.stat().st_size >= minimum:
        print(f"[nova-lightning] cached {filename}: {path.stat().st_size} bytes", flush=True)
        continue
    print(f"[nova-lightning] fetching {filename} from pinned public revision {revision[:12]}", flush=True)
    downloaded = Path(hf_hub_download(
        repo_id=repo,
        filename=filename,
        revision=revision,
        local_dir=str(target),
    ))
    if not downloaded.is_file() or downloaded.stat().st_size < minimum:
        raise RuntimeError(f"incomplete model asset: {filename}")
    print(f"[nova-lightning] ready {filename}: {downloaded.stat().st_size} bytes", flush=True)
PY

# The local paths prevent both model and vision loading from importing/calling ModelScope.
export CODER_MODEL_PATH="$MODEL_DIR/$MODEL_FILE"
export CODER_MMPROJ_PATH="$MODEL_DIR/$MMPROJ_FILE"
export CODER_VISION="on"
export NOVA_LIGHTNING_REQUIRE_AUTH="1"
export CODER_CTX="${CODER_CTX:-32768}"
export CODER_THREADS="${CODER_THREADS:-4}"
export CODER_UBATCH="${CODER_UBATCH:-64}"
export CODER_BATCH="${CODER_BATCH:-64}"
export PORT
unset MODELSCOPE_API_TOKEN MODELSCOPE_TOKEN KAGGLE_API_TOKEN HF_TOKEN 2>/dev/null || true

[[ -s "$CODER_MODEL_PATH" ]] || fail "local Qwen3.5-9B GGUF is missing"
[[ -s "$CODER_MMPROJ_PATH" ]] || fail "local vision mmproj is missing"
[[ -s "$APP_DIR/nova-chat-template.jinja" ]] || fail "Nova chat template is missing"

# Do not launch a duplicate server. A stale app process is never killed automatically.
if python3 - "$PORT" "$APP_DIR" <<'PY'
import glob, os, sys
port, appdir = sys.argv[1:]
for entry in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        raw = open(entry, "rb").read().replace(b"\0", b" ").decode("utf-8", "ignore")
        if "python" in raw and "modelscope-coder/app.py" in raw and appdir in raw:
            print("[nova-lightning] Nova process already exists; leaving it untouched", flush=True)
            sys.exit(0)
    except Exception:
        pass
sys.exit(1)
PY
then
  log "existing Nova server detected; no restart"
  exit 0
fi

if command -v ss >/dev/null 2>&1 && ss -ltn 2>/dev/null | grep -q ":$PORT "; then
  fail "port $PORT is already occupied by another process; not terminating it"
fi

cd "$APP_DIR"
log "starting Nova Qwen3.5-9B Q4_K_M on CPU (threads=$CODER_THREADS, context=$CODER_CTX)"
nohup python3 app.py >"$BASE_DIR/server.log" 2>&1 </dev/null &
echo "$!" >"$BASE_DIR/server.pid"
chmod 600 "$BASE_DIR/server.pid"

# Wait only for the Gradio listener; model loading continues in its supervisor thread.
for _ in $(seq 1 120); do
  if python3 - "$PORT" <<'PY'
import socket, sys
s = socket.socket()
s.settimeout(1)
try:
    s.connect(("127.0.0.1", int(sys.argv[1])))
    sys.exit(0)
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
  then
    log "Gradio listener is accepting connections; model may still be loading"
    exit 0
  fi
  sleep 5
done

log "listener did not become ready within 10 minutes; recent server log follows"
tail -n 35 "$BASE_DIR/server.log" 2>/dev/null || true
exit 1
