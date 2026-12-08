#!/usr/bin/env bash
set -Eeuo pipefail

# Run INSIDE the one active free Lightning Studio. Brings Nova and Sham Pro up as two separate
# services on one host, in that order, behind the live memory gate. Uses only the Studio's own
# authenticated SDK session; no API key, no GitHub runner, no paid machine.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# The shared Studio is whatever Studio this terminal is running in: ONE_STUDIO_NAME overrides it, otherwise
# the Studio's own SDK session reports its name (a re-created Studio gets a new random name), and the old
# approved name stays only as the last-resort default.
SHARED_STUDIO="${ONE_STUDIO_NAME:-$(python3 - <<'PY' 2>/dev/null || true
from lightning_sdk import Studio
print(Studio().name)
PY
)}"
SHARED_STUDIO="${SHARED_STUDIO:-fantastic-bronze-a104f}"
STATE_DIR="${ONE_STUDIO_HOME:-$HOME/one-studio}"
CORE_ONLY=0
[[ "${1:-}" == "--core-only" ]] && CORE_ONLY=1

log() { printf '[one-studio] %s\n' "$*"; }
fail() { printf '[one-studio] BLOCKED: %s\n' "$*" >&2; exit 42; }

mkdir -p "$STATE_DIR"
chmod 700 "$STATE_DIR"

# The shared free Studio is the only approved host for both models.
export LIGHTNING_SHARED_STUDIO_MODE=1
export LIGHTNING_SHARED_STUDIO_NAME="$SHARED_STUDIO"
export NOVA_LIGHTNING_STUDIO="${NOVA_LIGHTNING_STUDIO:-$SHARED_STUDIO}"
export SHAM_PRO_LIGHTNING_STUDIO="${SHAM_PRO_LIGHTNING_STUDIO:-$SHARED_STUDIO}"

python3 "$ROOT/ai-system/lightning/verify_studio_target.py" nova || fail "Not the approved shared free Studio (Nova identity)."
python3 "$ROOT/ai-system/lightning/verify_studio_target.py" sham-pro || fail "Not the approved shared free Studio (Sham Pro identity)."
log "Studio identity verified: $SHARED_STUDIO"

free_mib() { awk '/MemAvailable:/ {printf "%d", $2/1024}' /proc/meminfo; }
log "RAM available before start: $(free_mib) MiB"

nova_ok=0
if [[ "$CORE_ONLY" != "1" ]]; then
  if [[ "$(free_mib)" -ge 6000 ]]; then
    log "starting Nova on port 7860"
    if bash "$ROOT/hosting/lightning-nova/deploy_inside_studio.sh"; then
      nova_ok=1
    else
      log "Nova did not come up; its log is $HOME/nova-lightning/server.log. Continuing to Sham Pro."
    fi
  else
    log "not enough free RAM for Nova right now; skipping it (nothing was stopped)"
  fi
fi

sham_ok=0
if [[ "$(free_mib)" -ge 4096 ]]; then
  log "starting Sham Pro (core) on port 7861"
  if bash "$ROOT/hosting/lightning-one-studio/start_sham_pro_core.sh"; then
    sham_ok=1
  else
    log "Sham Pro did not come up; its log is $HOME/sham-pro-lightning/server.log. Nova was left untouched."
  fi
else
  log "not enough free RAM for Sham Pro next to the running service; reported as resource-blocked"
fi

python3 - "$STATE_DIR/status.json" "$nova_ok" "$sham_ok" "$SHARED_STUDIO" <<'PY'
import json, pathlib, sys, time
path, nova, sham = pathlib.Path(sys.argv[1]), sys.argv[2] == "1", sys.argv[3] == "1"
data = {
    "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "studio": sys.argv[4],
    "nova": {"port": 7860, "ready": nova},
    "sham_pro_core": {"port": 7861, "ready": sham},
}
path.write_text(json.dumps(data, indent=2), encoding="utf-8")
print(json.dumps(data))
PY

log "endpoints: Nova $HOME/nova-lightning/endpoint.url · Sham Pro $HOME/sham-pro-lightning/endpoint.url"
log "tokens stay in their 0600 files; paste the /secret lines printed above with the owner bot."
[[ "$nova_ok" == "1" || "$sham_ok" == "1" ]] || fail "Neither service started; read the two server logs above."
