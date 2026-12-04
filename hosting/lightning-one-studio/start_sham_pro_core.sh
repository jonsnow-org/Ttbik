#!/usr/bin/env bash
set -Eeuo pipefail

# Start Sham Pro on the shared free Lightning Studio from the four canonical assets that exist.
# This is the "core" service: conversation + media from the merged v2 body. The identity/T-LDM head
# and the trained motion rows are reported as unavailable until they are trained and the strict
# seven-gate pipeline (hosting/sham-pro-lightning/publish_full_pro.sh) replaces this launcher.
#
# No API key is used: the Studio's own authenticated SDK session exposes the port.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BASE="${SHAM_PRO_LIGHTNING_HOME:-$HOME/sham-pro-lightning}"
ASSETS="${SHAM_LOCAL_MODEL_DIR:-$BASE/assets}"
PORT="${SHAM_PRO_PORT:-7861}"
TOKEN_FILE="$BASE/sham-pro.token"

fail() { printf '[sham-pro-core] BLOCKED: %s\n' "$*" >&2; exit 42; }
log() { printf '[sham-pro-core] %s\n' "$*"; }

# Bare run (no studio variables exported): default to the one approved shared free Studio, exactly as
# publish_both.sh does, so this launcher also works when it is started on its own. An explicit choice of
# dedicated Studios (NOVA_LIGHTNING_STUDIO / SHAM_PRO_LIGHTNING_STUDIO / LIGHTNING_SHARED_STUDIO_MODE) is
# left untouched and still goes through the same fail-closed identity gate below.
if [[ -z "${NOVA_LIGHTNING_STUDIO:-}" && -z "${SHAM_PRO_LIGHTNING_STUDIO:-}" && -z "${LIGHTNING_SHARED_STUDIO_MODE:-}" ]]; then
  export LIGHTNING_SHARED_STUDIO_MODE=1
  export LIGHTNING_SHARED_STUDIO_NAME="${ONE_STUDIO_NAME:-fantastic-bronze-a104f}"
  export NOVA_LIGHTNING_STUDIO="$LIGHTNING_SHARED_STUDIO_NAME"
  export SHAM_PRO_LIGHTNING_STUDIO="$LIGHTNING_SHARED_STUDIO_NAME"
fi

[[ -f "$ROOT/ai-system/modelscope-sham/app.py" ]] || fail "Run from a clean Ttbik checkout."
[[ -f "$ROOT/ai-system/colab/sham_small/serve.py" ]] || fail "Canonical Sham v2 runtime is missing."
python3 "$ROOT/ai-system/lightning/verify_studio_target.py" sham-pro || fail "This is not the approved shared free Studio."

mkdir -p "$ASSETS" "$BASE"
chmod 700 "$BASE"

for name in final_merged.pt sham_small_tokenizer.json image_tokenizer.pt audio_tokenizer.pt; do
  [[ -s "$ASSETS/$name" ]] || fail "Missing canonical Sham Pro asset: $ASSETS/$name. Stage the merged v2 body first (hosting/sham-pro-lightning/prepare_assets.sh or a copy from the training Studio)."
done

# Never start on top of another full model process, and never kill one.
python3 - "$PORT" <<'PY'
import glob, os, sys, shutil
own = {os.getpid(), os.getppid()}
busy = []
for entry in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        pid = int(entry.split("/")[2])
        if pid in own: continue
        raw = open(entry, "rb").read().replace(b"\0", b" ").decode("utf-8", "ignore")
        if "modelscope-sham/app.py" in raw or "modelscope-coder/app.py" in raw:
            busy.append((pid, raw[:160]))
    except Exception:
        pass
for pid, cmd in busy:
    print(f"existing model server pid={pid}: {cmd}")
if busy:
    raise SystemExit("Another model server is already running in this Studio. Nothing was stopped.")
mem = {}
for line in open("/proc/meminfo"):
    if line.startswith(("MemTotal:", "MemAvailable:")):
        key, value, *_ = line.split()
        mem[key[:-1]] = int(value) // 1024
print(f"RAM available {mem.get('MemAvailable', 0)} MB of {mem.get('MemTotal', 0)} MB; port {sys.argv[1]}")
if mem.get("MemAvailable", 0) < 4096:
    raise SystemExit("At least 4 GiB RAM must be available before loading Sham Pro.")
if shutil.disk_usage(os.path.expanduser("~")).free < 3 * 2**30:
    raise SystemExit("At least 3 GiB free disk is required.")
PY

# Stage the canonical runtime modules the app imports.
PKG="$ROOT/ai-system/modelscope-sham/sham_small"
mkdir -p "$PKG" && cp "$ROOT"/ai-system/colab/sham_small/*.py "$PKG/"
[[ -f "$ROOT/ai-system/colab/sham_small/sham_general_tokenizer.json" ]] && cp "$ROOT/ai-system/colab/sham_small/sham_general_tokenizer.json" "$PKG/"

if [[ ! -s "$TOKEN_FILE" ]]; then
  python3 -c 'import secrets; print(secrets.token_urlsafe(48))' > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
fi
SHAM_API_TOKEN="$(cat "$TOKEN_FILE")"
[[ "${#SHAM_API_TOKEN}" -ge 40 ]] || fail "Saved Sham Pro token is invalid."

VENV="$BASE/venv"
[[ -x "$VENV/bin/python" ]] || python3 -m venv --system-site-packages "$VENV"
"$VENV/bin/pip" install --disable-pip-version-check --no-warn-script-location -r "$ROOT/ai-system/modelscope-sham/requirements-lightning.txt"

# Manifest over the assets actually present, so the app's bridge check stays honest.
python3 - "$ASSETS" "$BASE" <<'PY'
import hashlib, json, pathlib, sys
assets, base = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
files = {}
for name in ("final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt"):
    p = assets / name
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    files[name] = {"bytes": p.stat().st_size, "sha256": h.hexdigest()}
aggregate = hashlib.sha256("|".join(f"{k}:{files[k]['sha256']}" for k in sorted(files)).encode()).hexdigest()
(assets / "bridge_manifest.json").write_text(json.dumps({"sha": aggregate, "files": files, "mode": "core"}, indent=2), encoding="utf-8")
print("core manifest:", aggregate[:16])
PY

export SHAM_LOCAL_MODEL_DIR="$ASSETS"
export SHAM_LIGHTNING_LOCAL_ONLY=1
export SHAM_TLDM_LOCAL_ONLY=1
export SHAM_PRO_REQUIRE_FULL=0
export SHAM_TLDM=0
export SHAM_BANK=0
export SHAM_GGUF_V2=0
export SHAM_LIGHTNING_REQUIRE_AUTH=1
export SHAM_MS_MODEL=sham-v2-lightning
export SHAM_API_TOKEN
export PORT
export PYTHONPATH="$ROOT/ai-system/modelscope-sham:$PKG:$ROOT/ai-system/colab/sham_small"

if [[ -s "$BASE/server.pid" ]] && kill -0 "$(cat "$BASE/server.pid")" 2>/dev/null; then
  log "Sham Pro already running with pid $(cat "$BASE/server.pid"); leaving it untouched."
else
  nohup "$VENV/bin/python" "$ROOT/ai-system/modelscope-sham/app.py" > "$BASE/server.log" 2>&1 </dev/null &
  echo "$!" > "$BASE/server.pid"
  chmod 600 "$BASE/server.pid"
  log "started pid $(cat "$BASE/server.pid"), log $BASE/server.log"
fi

log "waiting for the authenticated status to report ready (core mode: head/motion may be absent)..."
"$VENV/bin/python" - "$SHAM_API_TOKEN" "$PORT" <<'PY'
import json, sys, time, urllib.request
token, port = sys.argv[1], int(sys.argv[2])
base = f"http://127.0.0.1:{port}"
headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
deadline, last = time.time() + 1800, {}
while time.time() < deadline:
    try:
        req = urllib.request.Request(base + "/gradio_api/call/status", data=b"{}", headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=20) as r:
            event = json.loads(r.read()).get("event_id")
        if not event:
            raise RuntimeError("no event id")
        req = urllib.request.Request(base + "/gradio_api/call/status/" + event, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            stream = r.read().decode("utf-8", "replace")
        for line in stream.splitlines():
            if line.startswith("data:"):
                values = json.loads(line[5:].strip())
                if isinstance(values, list) and values:
                    v = values[0]
                    last = json.loads(v) if isinstance(v, str) else v
        print(json.dumps({k: last.get(k) for k in ("phase", "model", "identity_lora", "tldm", "identity_mode")}, ensure_ascii=False), flush=True)
        if last.get("phase") == "ready":
            break
        if last.get("phase") == "error":
            raise SystemExit("Sham Pro runtime reported an error: " + str(last.get("error"))[:300])
    except SystemExit:
        raise
    except Exception as exc:
        print(f"waiting: {type(exc).__name__}", flush=True)
    time.sleep(15)
else:
    raise SystemExit("Sham Pro did not become ready; see " + str(port) + " log.")
PY

PORT_URL="$("$VENV/bin/python" - "$PORT" <<'PY'
import sys
from lightning_sdk import Studio
studio = Studio()
items = studio.add_ports(int(sys.argv[1]))
urls = [u for item in (items or []) for u in (getattr(item, "urls", None) or [])]
if not urls:
    try:
        url = studio.get_port_url(int(sys.argv[1]))
        if url: urls.append(url)
    except Exception:
        pass
print(urls[0] if urls else "")
PY
)"
[[ "$PORT_URL" == https://* ]] || fail "Port $PORT is live locally but Lightning returned no public URL. Expose it in the Ports plugin."

printf '%s\n' "$PORT_URL" > "$BASE/endpoint.url"
chmod 600 "$BASE/endpoint.url"
log "Sham Pro (core) READY: $PORT_URL"
printf '/secret AI_SHAM_V2_LIGHTNING_TOKEN %s\n' "$SHAM_API_TOKEN"
printf '/secret AI_SHAM_V2_LIGHTNING_URL %s\n' "$PORT_URL"
