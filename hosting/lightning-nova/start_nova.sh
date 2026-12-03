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
if ! python3 "$REPO_ROOT/hosting/lightning-nova/process_guard.py"; then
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

# Persistent model cache: retrieve the byte-pinned public Nova body and matching vision adapter from ModelScope CN.
# The repository is public; no ModelScope credential is required for Nova.
if ! python3 -c 'import modelscope_hub' >/dev/null 2>&1; then
  python3 -m pip install --disable-pip-version-check --no-warn-script-location "modelscope-hub==0.7.2"
fi

python3 - "$MODEL_DIR" "$MODEL_FILE" "$MMPROJ_FILE" <<'PY'
import hashlib, os, sys
from pathlib import Path
from modelscope_hub import HubApi

directory, model_file, mmproj_file = sys.argv[1:]
target = Path(directory)
target.mkdir(parents=True, exist_ok=True)
repo = "42ailab/Qwen3.5-9B-GGUF"
expected = {
    model_file: ("03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8", 5_000_000_000),
    mmproj_file: ("f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f", 800_000_000),
}
token = (os.environ.get("MODELSCOPE_API_TOKEN") or os.environ.get("MODELSCOPE_TOKEN") or "").strip() or None
api = HubApi(endpoint="https://modelscope.cn", token=token, download_total_timeout=0,
             user_agent={"app": "Ttbik-Nova-Lightning", "purpose": "pinned public model staging"})
download_root = target / ".modelscope-downloads"
download_root.mkdir(mode=0o700, exist_ok=True)

def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

for filename, (wanted_sha, minimum_bytes) in expected.items():
    destination = target / filename
    if destination.is_file():
        actual = digest(destination)
        if actual != wanted_sha:
            raise SystemExit(f"existing Nova asset {filename} fails the pinned ModelScope SHA-256; refusing to overwrite it")
        print(f"[nova-lightning] verified cached {filename}: {destination.stat().st_size} bytes", flush=True)
        continue
    remote = Path(api.download_file(
        repo_id=repo, repo_type="model", file_path=filename,
        local_dir=str(download_root), expected_sha256=wanted_sha,
    ))
    if not remote.is_file():
        candidates = list(download_root.rglob(filename))
        if len(candidates) != 1:
            raise RuntimeError(f"ModelScope download did not produce exactly one {filename}")
        remote = candidates[0]
    actual = digest(remote)
    if actual != wanted_sha:
        raise RuntimeError(f"ModelScope returned an invalid SHA-256 for {filename}")
    if remote.stat().st_size < minimum_bytes:
        raise RuntimeError(f"ModelScope returned an incomplete {filename}: {remote.stat().st_size} bytes")
    os.replace(remote, destination)
    print(f"[nova-lightning] verified ModelScope CN {filename}: {destination.stat().st_size} bytes sha256={actual}", flush=True)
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
