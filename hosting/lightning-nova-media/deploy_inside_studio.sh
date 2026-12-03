#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BASE="${NOVA_MEDIA_LIGHTNING_HOME:-$HOME/nova-media-lightning}"
ASSETS="${NOVA_MEDIA_MODEL_DIR:-$BASE/assets}"
PORT=7862
fail(){ echo "[nova-media-lightning] BLOCKED: $*" >&2; exit 42; }
log(){ echo "[nova-media-lightning] $*"; }

[[ -f "$ROOT/ai-system/modelscope-media/app.py" ]] || fail "Run from a clean Ttbik checkout."
# This is deliberately local-only. Do not download from ModelScope or substitute Sham/Nova chat weights.
[[ -s "$ASSETS/sdxs/model_index.json" ]] || fail "Missing staged SDXS image model at $ASSETS/sdxs."
[[ -s "$ASSETS/piper/ar_JO-kareem-medium.onnx" && -s "$ASSETS/piper/ar_JO-kareem-medium.onnx.json" ]] || fail "Missing staged Arabic Piper voice files."
[[ -s "$ASSETS/video_animatediff/base/model_index.json" ]] || fail "Missing staged AnimateDiff base at $ASSETS/video_animatediff/base."
[[ -s "$ASSETS/video_animatediff/adapter/animatediff_lightning_4step_diffusers.safetensors" ]] || fail "Missing staged AnimateDiff-Lightning adapter."
if pgrep -af 'modelscope-media/app.py' | grep -v 'pgrep -af' >/dev/null; then
  echo "Nova media server is already active; leaving it untouched."
  exit 4
fi
mkdir -p "$BASE"
TOKEN_FILE="$BASE/nova-media.token"
if [[ ! -s "$TOKEN_FILE" ]]; then python3 - <<'PY' > "$TOKEN_FILE"
import secrets
print(secrets.token_urlsafe(48))
PY
chmod 600 "$TOKEN_FILE"; fi
NOVA_MEDIA_API_TOKEN="$(cat "$TOKEN_FILE")"
[[ "${#NOVA_MEDIA_API_TOKEN}" -ge 40 ]] || fail "Invalid local API token."

VENV="$BASE/venv"
[[ -x "$VENV/bin/python" ]] || python3 -m venv --system-site-packages "$VENV"
"$VENV/bin/pip" install --disable-pip-version-check -q -r "$ROOT/ai-system/modelscope-media/requirements-lightning.txt"

export NOVA_MEDIA_MODEL_DIR="$ASSETS"
export NOVA_VIDEO_MODEL_DIR="$ASSETS/video_animatediff"
export NOVA_MEDIA_LOCAL_ONLY=1
export NOVA_MEDIA_LIGHTNING_REQUIRE_AUTH=1
export NOVA_MEDIA_API_TOKEN
export PORT
export PYTHONUNBUFFERED=1
nohup "$VENV/bin/python" "$ROOT/ai-system/modelscope-media/app.py" > "$BASE/server.log" 2>&1 </dev/null &
echo "$!" > "$BASE/server.pid"
chmod 600 "$BASE/server.pid"

for _ in $(seq 1 120); do
  if python3 - "$PORT" <<'PY'
import socket,sys
s=socket.socket();s.settimeout(1)
try:s.connect(("127.0.0.1",int(sys.argv[1])));sys.exit(0)
except OSError:sys.exit(1)
finally:s.close()
PY
  then break; fi
  sleep 5
done
python3 - "$PORT" <<'PY'
import socket,sys
s=socket.socket();s.settimeout(2)
try:s.connect(("127.0.0.1",int(sys.argv[1])))
except OSError:raise SystemExit("Nova media server did not bind")
finally:s.close()
PY
PORT_URL="$("$VENV/bin/python" - "$PORT" <<'PY'
import sys
from lightning_sdk import Studio
studio=Studio()
items=studio.add_ports(int(sys.argv[1]))
urls=[u for item in (items or []) for u in (getattr(item,"urls",None) or [])]
if not urls:
    try:
        u=studio.get_port_url(int(sys.argv[1]))
        if u:urls.append(u)
    except Exception:pass
print(urls[0] if urls else "")
PY
)"
[[ "$PORT_URL" == https://* ]] || fail "Lightning did not return the public port URL."
printf '%s\n' "$PORT_URL" > "$BASE/endpoint.url"
chmod 600 "$BASE/endpoint.url"
log "Nova media API listening on port $PORT_URL (local assets only; bearer auth enabled)."
printf '/secret AI_NOVA_MEDIA_LIGHTNING_URL %s\n' "$PORT_URL"
printf '/secret AI_NOVA_MEDIA_LIGHTNING_TOKEN %s\n' "$NOVA_MEDIA_API_TOKEN"
