#!/usr/bin/env bash
set -Eeuo pipefail

# Full Sham Pro deployment only. Never read the old ~/sham or ~/sham_factory folders.
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BASE="${SHAM_PRO_LIGHTNING_HOME:-$HOME/sham-pro-lightning}"
ASSETS="$BASE/assets"
HEAD_SOURCE="${SHAM_TLDM_CKPT:-$ASSETS/sham2_heads.pt}"
HEAD_TARGET="$ASSETS/sham2_heads.pt"
MOTION_SOURCE="${SHAM_MOTION_TOKENIZER_PATH:-$ASSETS/motion_tokenizer.pt}"
ROWS_SOURCE="${SHAM_MOTION_ROWS_PATH:-$ASSETS/motion_rows.pt}"
PORT=7861

fail() { printf '[sham-pro-lightning] BLOCKED: %s\n' "$*" >&2; exit 42; }
log() { printf '[sham-pro-lightning] %s\n' "$*"; }

[[ -f "$ROOT/ai-system/modelscope-sham/app.py" ]] || fail "Run from a clean Ttbik checkout; Sham Pro app.py is missing."
[[ -f "$ROOT/ai-system/colab/sham_small/serve.py" ]] || fail "Canonical Sham v2 runtime is missing."
python3 "$ROOT/ai-system/lightning/verify_studio_target.py" sham-pro || fail "Current Lightning Studio is not the new dedicated Sham Pro CPU workspace."
mkdir -p "$ASSETS"

# Identity LoRA + T-LDM heads are inseparable from full Sham Pro. Do not download
# the 7 GiB body until the exact Pro head exists. Never substitute Sham 1.
[[ -s "$HEAD_SOURCE" ]] || fail "Required Pro head sham2_heads.pt is not staged. Run hosting/sham-pro-lightning/train_tldm_local.sh on this dedicated Studio first; it trains the identity/T-LDM head from the staged local v2 body and saves it here. No ModelScope or Sham 1 fallback is allowed."
[[ -s "$MOTION_SOURCE" ]] || fail "Required native-video motion_tokenizer.pt is unavailable. Run the local gated motion-tokenizer stage in publish_full_pro.sh; no ModelScope or archival substitute is allowed."
[[ -s "$ROWS_SOURCE" ]] || fail "Required trained motion_rows.pt is unavailable. It must be fingerprinted for this exact Sham v2 body and motion tokenizer; untrained motion is not accepted as full Pro."
[[ -s "$ASSETS/media_stage_report.json" ]] || fail "The gated local v2 media-stage report is missing."
[[ -s "$ASSETS/sham2_heads_body_sha256.txt" ]] || fail "The T-LDM head is missing its body provenance marker."
python3 - "$ASSETS" <<'PY'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()
report = json.loads((root / "media_stage_report.json").read_text(encoding="utf-8"))
body_sha = sha(root / "final_merged.pt")
head_sha = (root / "sham2_heads_body_sha256.txt").read_text(encoding="utf-8").strip()
motion_sha = sha(root / "motion_tokenizer.pt")
rows = json.loads((root / "motion_rows_progress.json").read_text(encoding="utf-8"))
if report.get("gate", {}).get("ok") is not True:
    raise SystemExit("Sham Pro media stage did not pass all local held-out gates.")
if report.get("body_sha256") != body_sha or head_sha != body_sha:
    raise SystemExit("Sham Pro T-LDM head/body provenance mismatch.")
if rows.get("passes") is not True or rows.get("motion_tokenizer_sha") != motion_sha:
    raise SystemExit("Sham Pro motion rows are not gated for the current motion tokenizer.")
print("Verified: gated media body, T-LDM head, and motion rows belong to the exact same Sham Pro lineage.")
PY

# All seven required assets must already be staged locally. Deployment never downloads from a hub.

# Refuse to colocate two full model processes on the single 15 GiB CPU Studio.
python3 - <<'PY'
import glob, os, sys
own = {os.getpid(), os.getppid()}
found = []
for entry in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        pid = int(entry.split("/")[2])
        if pid in own: continue
        raw = open(entry, "rb").read().replace(b"\0", b" ").decode("utf-8", "ignore")
        first = raw.split(" ", 1)[0].lower()
        if "python" in first and ("modelscope-coder/app.py" in raw or "modelscope-sham/app.py" in raw):
            found.append((pid, raw[:180]))
    except Exception:
        pass
if found:
    for pid, cmd in found: print(f"existing model server: pid={pid} {cmd}")
    raise SystemExit("Refusing to start a second full model in this Studio. Nothing was stopped.")
mem = {}
for line in open("/proc/meminfo"):
    if line.startswith(("MemTotal:", "MemAvailable:")):
        k, v, *_ = line.split()
        mem[k[:-1]] = int(v) * 1024
free = __import__("shutil").disk_usage(os.path.expanduser("~")).free
print(f"RAM available={mem.get('MemAvailable',0)/1024**3:.1f} GiB / {mem.get('MemTotal',0)/1024**3:.1f} GiB; disk free={free/1024**3:.1f} GiB")
if mem.get("MemAvailable", 0) < 9 * 1024**3:
    raise SystemExit("At least 9 GiB RAM must be available before loading Sham Pro.")
if free < 3 * 1024**3:
    raise SystemExit("At least 3 GiB free disk space is required for the runtime environment and logs.")
PY

if [[ "$HEAD_SOURCE" != "$HEAD_TARGET" ]]; then cp "$HEAD_SOURCE" "$HEAD_TARGET"; fi
if [[ "$MOTION_SOURCE" != "$ASSETS/motion_tokenizer.pt" ]]; then cp "$MOTION_SOURCE" "$ASSETS/motion_tokenizer.pt"; fi
if [[ "$ROWS_SOURCE" != "$ASSETS/motion_rows.pt" ]]; then cp "$ROWS_SOURCE" "$ASSETS/motion_rows.pt"; fi
chmod 600 "$HEAD_TARGET" "$ASSETS/motion_tokenizer.pt" "$ASSETS/motion_rows.pt"

# The body and both modality codecs were staged/trained locally by publish_full_pro.sh.
for filename in final_merged.pt sham_small_tokenizer.json image_tokenizer.pt audio_tokenizer.pt; do
  [[ -s "$ASSETS/$filename" ]] || fail "Required local Sham Pro asset is missing: $filename. Run the resumable provisioning pipeline."
done

# Stage only the canonical Sham v2 modules from the current GitHub checkout.
PKG="$ROOT/ai-system/modelscope-sham/sham_small"
mkdir -p "$PKG"
cp "$ROOT"/ai-system/colab/sham_small/*.py "$PKG/"
if [[ -f "$ROOT/ai-system/colab/sham_small/sham_general_tokenizer.json" ]]; then
  cp "$ROOT/ai-system/colab/sham_small/sham_general_tokenizer.json" "$PKG/"
fi

TOKEN_FILE="$BASE/sham-pro.token"
if [[ ! -s "$TOKEN_FILE" ]]; then
  python3 - <<'PY' > "$TOKEN_FILE"
import secrets
print(secrets.token_urlsafe(48))
PY
  chmod 600 "$TOKEN_FILE"
fi
SHAM_API_TOKEN="$(cat "$TOKEN_FILE")"
[[ "${#SHAM_API_TOKEN}" -ge 40 ]] || fail "Saved Sham Pro token is invalid."

VENV="$BASE/venv"
if [[ ! -x "$VENV/bin/python" ]]; then
  python3 -m venv --system-site-packages "$VENV"
fi
"$VENV/bin/pip" install --disable-pip-version-check --no-warn-script-location -r "$ROOT/ai-system/modelscope-sham/requirements-lightning.txt"

# Build a manifest with an aggregate sha matching app.py's bridge_manifest reader.
python3 - "$ASSETS" <<'PY'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
names = ("final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt", "sham2_heads.pt", "motion_tokenizer.pt", "motion_rows.pt")
files = {}
for name in names:
    p = root / name
    if not p.is_file() or not p.stat().st_size:
        raise SystemExit(f"missing Sham Pro asset: {name}")
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    files[name] = {"bytes": p.stat().st_size, "sha256": h.hexdigest()}
aggregate = hashlib.sha256("|".join(f"{k}:{files[k]['sha256']}" for k in sorted(files)).encode()).hexdigest()
(root / "bridge_manifest.json").write_text(json.dumps({"sha": aggregate, "files": files}, indent=2), encoding="utf-8")
print("All seven canonical Sham Pro assets verified by size and SHA-256.")
PY

export SHAM_TLDM_CKPT="$HEAD_TARGET"
export SHAM_MOTION_TOKENIZER_PATH="$ASSETS/motion_tokenizer.pt"
export SHAM_LOCAL_MODEL_DIR="$ASSETS"
export SHAM_LIGHTNING_LOCAL_ONLY=1
export SHAM_TLDM_LOCAL_ONLY=1
export SHAM_TLDM=1
export SHAM_PRO_REQUIRE_FULL=1
export SHAM_LIGHTNING_REQUIRE_AUTH=1
export SHAM_MS_MODEL=sham-v2-lightning
export SHAM_BANK=0
export SHAM_GGUF_V2=0
export SHAM_API_TOKEN
export PORT

mkdir -p "$BASE"
export PYTHONPATH="$ROOT/ai-system/modelscope-sham:$PKG:$ROOT/ai-system/colab/sham_small"
nohup "$VENV/bin/python" "$ROOT/ai-system/modelscope-sham/app.py" > "$BASE/server.log" 2>&1 </dev/null &
echo "$!" > "$BASE/server.pid"
chmod 600 "$BASE/server.pid"

for _ in $(seq 1 120); do
  if python3 - "$PORT" <<'PY'
import socket, sys
s=socket.socket(); s.settimeout(1)
try: s.connect(("127.0.0.1", int(sys.argv[1]))); sys.exit(0)
except OSError: sys.exit(1)
finally: s.close()
PY
  then break; fi
  sleep 5
done

# Verify the full Pro identity + T-LDM state before exposing the public port.
"$VENV/bin/python" - "$SHAM_API_TOKEN" "$PORT" <<'PY'
import json, sys, time, urllib.request
token, port = sys.argv[1], int(sys.argv[2])
base = f"http://127.0.0.1:{port}"
headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
deadline = time.time() + 1800
last = None
while time.time() < deadline:
    try:
        # Gradio 6 registers this API as api_name="status": POST /gradio_api/call/status (not /call/v2/status).
        req = urllib.request.Request(base + "/gradio_api/call/status", data=b"{}", headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=20) as r: submitted = json.loads(r.read())
        event = submitted.get("event_id")
        if not event: raise RuntimeError("status call returned no event id")
        req = urllib.request.Request(base + "/gradio_api/call/status/" + event, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as r: stream = r.read().decode("utf-8", "replace")
        for line in stream.splitlines():
            if line.startswith("data:"):
                values = json.loads(line[5:].strip())
                if isinstance(values, list) and values:
                    value = values[0]
                    last = json.loads(value) if isinstance(value, str) else value
        if isinstance(last, dict):
            video = last.get("video") if isinstance(last.get("video"), dict) else {}
            print(json.dumps({
                "phase": last.get("phase"), "model": last.get("model"),
                "identity_lora": last.get("identity_lora"), "tldm": last.get("tldm"),
                "tldm_head": last.get("tldm_head"), "identity_mode": last.get("identity_mode"),
                "motion_tokenizer": video.get("motion_tokenizer"), "motion_rows": video.get("motion_rows"),
            }, ensure_ascii=False))
            if (last.get("phase") == "ready" and last.get("identity_lora") is True
                    and last.get("tldm") is True and last.get("tldm_head") is True
                    and video.get("motion_tokenizer") is True and video.get("motion_rows") == "trained"):
                break
            if last.get("phase") == "error":
                raise RuntimeError(str(last.get("error") or "Sham Pro runtime failed"))
    except Exception as e:
        if isinstance(e, RuntimeError): raise
        print(f"waiting for Sham Pro status: {type(e).__name__}", flush=True)
    time.sleep(15)
else:
    raise SystemExit("Sham Pro did not report READY with identity_lora + T-LDM head.")
PY

PORT_URL="$("$VENV/bin/python" - "$PORT" <<'PY'
import sys
from lightning_sdk import Studio
studio = Studio()
items = studio.add_ports(int(sys.argv[1]))
urls = [u for item in (items or []) for u in (getattr(item, "urls", None) or [])]
if not urls:
    try:
        u = studio.get_port_url(int(sys.argv[1]))
        if u: urls.append(u)
    except Exception: pass
print(urls[0] if urls else "")
PY
)"
[[ "$PORT_URL" == https://* ]] || fail "Port 7861 is live locally but Lightning did not return its public URL."

printf '%s\n' "$PORT_URL" > "$BASE/endpoint.url"
chmod 600 "$BASE/endpoint.url"
log "Full Sham Pro READY (identity_lora + T-LDM verified): $PORT_URL"
printf '/secret AI_SHAM_V2_LIGHTNING_TOKEN %s\n' "$SHAM_API_TOKEN"
printf '/secret AI_SHAM_V2_LIGHTNING_URL %s\n' "$PORT_URL"
log "The service is separate from Nova and Sham 1. Token file: $TOKEN_FILE"
