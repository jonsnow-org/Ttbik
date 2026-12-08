#!/usr/bin/env bash
set -Eeuo pipefail

# Run this script INSIDE the already-running Lightning Studio.
# It uses the Studio's own authenticated SDK session; no CI key, ModelScope or billing changes.
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BASE="${NOVA_LIGHTNING_HOME:-$HOME/nova-lightning}"
TOKEN_FILE="$BASE/nova.token"
PORT=7860

fail() { printf '[nova-lightning] ERROR: %s\n' "$*" >&2; exit 1; }
log() { printf '[nova-lightning] %s\n' "$*"; }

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

[[ -f "$ROOT/ai-system/modelscope-coder/app.py" ]] || fail "Run from the Ttbik checkout; ai-system/modelscope-coder/app.py is missing."
python3 "$ROOT/ai-system/lightning/verify_studio_target.py" nova || fail "Current Lightning Studio is not the new dedicated Nova CPU workspace."
ORIGIN="$(git -C "$ROOT" remote get-url origin 2>/dev/null || true)"
case "$ORIGIN" in
  https://github.com/jonsnow-org/Ttbik.git|https://github.com/jonsnow-org/Ttbik|git@github.com:jonsnow-org/Ttbik.git|ssh://git@github.com/jonsnow-org/Ttbik.git) ;;
  *) fail "Unexpected repository origin; refusing to use this checkout." ;;
esac
[[ "$(uname -m)" == "x86_64" ]] || fail "Nova's pinned CPU runtime requires x86_64."
[[ "$(nproc)" -ge 4 ]] || fail "The current Studio reports fewer than 4 CPU cores."

mkdir -p "$BASE"
chmod 700 "$BASE"
if [[ ! -s "$TOKEN_FILE" ]]; then
  python3 - <<'PY' > "$TOKEN_FILE"
import secrets
print(secrets.token_urlsafe(48))
PY
  chmod 600 "$TOKEN_FILE"
  log "A new private API token was generated and stored at $TOKEN_FILE"
fi
CODER_API_TOKEN="$(cat "$TOKEN_FILE")"
[[ "${#CODER_API_TOKEN}" -ge 40 ]] || fail "The saved Nova token file is invalid."
export CODER_API_TOKEN
export NOVA_LIGHTNING_REQUIRE_AUTH=1
export NOVA_LIGHTNING_HOME="$BASE"
export PORT
export CODER_THREADS="${CODER_THREADS:-4}"
export CODER_CTX="${CODER_CTX:-32768}"

# Never start Nova on top of a running Sham training/media job or terminate another process.
python3 "$ROOT/hosting/lightning-nova/process_guard.py" || fail "A protected Sham process is active; Nova was not started."

# Ensure enough room before downloading the immutable public Qwen GGUF + vision file.
python3 - "$HOME" <<'PY'
import shutil, sys
u = shutil.disk_usage(sys.argv[1])
print(f"[nova-lightning] Studio home: free={u.free/1024**3:.1f} GiB / total={u.total/1024**3:.1f} GiB")
if u.free < 8 * 1024**3:
    raise SystemExit("At least 8 GiB free is required for the pinned Nova model and vision file.")
PY

# This bootstrap uses only the byte-pinned public ModelScope CN assets; the app's ModelScope downloader is bypassed.
bash "$ROOT/hosting/lightning-nova/start_nova.sh"

log "Waiting for the Nova model and vision adapter to report READY..."
READY=0
for _ in $(seq 1 90); do
  OUT="$(python3 "$ROOT/hosting/lightning-nova/status_probe.py" 2>/dev/null || true)"
  [[ -n "$OUT" ]] && printf '%s\n' "$OUT"
  PHASE="$(printf '%s' "$OUT" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("phase",""))' 2>/dev/null || true)"
  if [[ "$PHASE" == "ready" ]]; then READY=1; break; fi
  if [[ "$PHASE" == "error" ]]; then
    tail -n 50 "$BASE/server.log" 2>/dev/null || true
    fail "Nova reported an error; the process was left for diagnosis."
  fi
  sleep 30
done
[[ "$READY" == "1" ]] || { tail -n 50 "$BASE/server.log" 2>/dev/null || true; fail "Nova did not become READY within 45 minutes."; }

# Expose port 7860 from the current Studio using its in-Studio login.
PORT_URL="$(python3 - <<'PY'
from lightning_sdk import Studio
studio = Studio()
items = studio.add_ports(7860)
urls = []
for item in items or []:
    urls.extend(getattr(item, "urls", None) or [])
if not urls:
    try:
        url = studio.get_port_url(7860)
    except Exception:
        url = ""
    if url:
        urls.append(url)
print(urls[0] if urls else "")
PY
)"
[[ "$PORT_URL" == https://* ]] || fail "Nova is READY locally, but Lightning did not return a public URL for port 7860. Expose port 7860 in the Ports plugin."
printf '%s\n' "$PORT_URL" > "$BASE/endpoint.url"
chmod 600 "$BASE/endpoint.url"

log "NOVA READY: $PORT_URL"
log "The route remains separate from Sham Pro and Nova 2. No production env variable was changed."
printf '\n'
printf 'Save these two lines with the owner-only Athar bot command (the token is private):\n'
printf '/secret AI_NOVA_LIGHTNING_TOKEN %s\n' "$CODER_API_TOKEN"
printf '/secret AI_NOVA_LIGHTNING_URLS %s\n' "$PORT_URL"
printf '\n'
log "Token file: $TOKEN_FILE (mode 600). Server log: $BASE/server.log"
