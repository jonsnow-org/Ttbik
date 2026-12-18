#!/usr/bin/env bash
# Athar as a VIEW-ONLY last backup on the Lightning Studio (owner 2026-12-18: the choice was left to us; Athar's purchase records live on
# InstaBox only, so a full second copy could lose records). Built with NEXT_PUBLIC_ATHAR_READ_ONLY=1: no wallet payment opens there and its
# API refuses every write (athar/web/middleware.ts). It holds no admin path and no upload key. athar-meta reads its address from
# model-endpoints/lightning-athar.json and uses it only after InstaBox and Oracle. Started by site.sh while ATHAR_ON exists.
set -u
B="$HOME/models"; S="$B/site"; A="$B/athar"; L="$B/log"; HERE="$B/ttbik/hosting/lightning-site"; OR="$B/ttbik/deploy/oracle"
mkdir -p "$A/data"; chmod 700 "$A"
log() { echo "$(date -u +%FT%TZ) $*" >>"$L/athar.log"; }
kv() { grep -m1 "^$1=" "$B/.env" 2>/dev/null | cut -d= -f2-; }
NAME=sham-ai-athar-view
publish() { NOTE="$(tail -n 4 "$L/athar.log" 2>/dev/null; echo "step: $(cat "$A/step" 2>/dev/null)"; [ "$2" = ready ] || docker logs --tail 6 "$NAME" 2>&1 | cut -c1-200)" GITHUB_TOKEN="$(kv GITHUB_TOKEN)" timeout 60 python3 "$HERE/publish.py" "$1" "$2" "$(cat "$A/image.tree" 2>/dev/null || echo none)" lightning-athar && date +%s >"$A/published.at" && echo "$1 $2" >"$A/published"; }
tun_pid() { pgrep -o -f "cloudflared tunnel .*127.0.0.1:3100"; }

if [ "${1:-}" = stop ]; then
  docker rm -f "$NAME" >/dev/null 2>&1; p=$(tun_pid) && kill -TERM "$p" 2>/dev/null; publish "" off >/dev/null 2>&1; log stopped; exit 0
fi
for p in $(ps -eo pid=,etimes=,args= | awk -v me=$$ '$1!=me && $2>2700 && $3=="bash" && $4 ~ /lightning-site\/athar\.sh$/ && NF==4 {print $1}'); do kill -TERM "$p" 2>/dev/null; log "a stuck run was stopped"; done
exec 5>"$A/run.lock"; flock -n 5 || exit 0
step() { echo "$*" >"$A/step"; }
[ -s "$S/site.json" ] || exit 0
command -v docker >/dev/null 2>&1 || { log "no docker"; exit 0; }
META=$(tr -d ' \r\n' <"$OR/agent/ATHAR_META_BASE" 2>/dev/null); ADMIN=$(tr -d ' \r\n' <"$OR/agent/ATHAR_ADMIN" 2>/dev/null)
[ -n "$META" ] || { log "ATHAR_META_BASE missing: not built (the contract addresses come from it)"; exit 0; }

step image
# the image from athar/, view-only, the same public settings as InstaBox: built when missing, or when athar/ changed and the last build is 6 hours old
tree=$(git -C "$B/ttbik" rev-parse HEAD:athar 2>/dev/null); have=$(cat "$A/image.tree" 2>/dev/null)
if [ -n "$tree" ] && [ "$tree" != "$have" ] && { [ -z "$have" ] || [ -n "$(find "$A/image.tree" -mmin +360 2>/dev/null)" ]; } \
   && [ -z "$(find "$A/build.failed" -mmin -120 2>/dev/null)" ] && [ "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)" -ge 3500000 ]; then
  log "image build started (${tree:0:8})"
  if ( cd "$B/ttbik/athar" && nice -n 19 docker build -f web/Dockerfile -t "$NAME:next" \
        --build-arg NEXT_PUBLIC_SITE_URL="$META" --build-arg NEXT_PUBLIC_ATHAR_META_BASE="$META" --build-arg NEXT_PUBLIC_ATHAR_ADMIN="$ADMIN" \
        --build-arg NEXT_PUBLIC_TON_NETWORK=mainnet --build-arg NEXT_PUBLIC_ATHAR_READ_ONLY=1 . >>"$L/athar-build.log" 2>&1 ) && docker tag "$NAME:next" "$NAME:live"; then
    echo "$tree" >"$A/image.tree"; rm -f "$A/build.failed"; docker rm -f "$NAME" >/dev/null 2>&1; log "image built"
  else date +%s >"$A/build.failed"; log "image build failed"; fi
fi
docker image inspect "$NAME:live" >/dev/null 2>&1 || exit 0

step tunnel
if [ -z "$(tun_pid)" ]; then
  cf="$S/cloudflared"; [ -x "$cf" ] || exit 0
  : >"$L/athar-tunnel.log"
  setsid nohup "$cf" tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:3100 >>"$L/athar-tunnel.log" 2>&1 5>&- 6>&- 8>&- 9>&- &
  for _ in $(seq 1 30); do grep -qoE 'https://[a-z0-9-]+\.trycloudflare\.com' "$L/athar-tunnel.log" && break; sleep 1; done
  log "tunnel started"
fi
url=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$L/athar-tunnel.log" 2>/dev/null | tail -1)
[ -n "$url" ] || exit 0

step app
# only the chain key from the site's settings; no admin path, no upload key, an empty data folder of its own
( umask 077; python3 - "$S/site.json" "$A/app.env" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
k = s.get("TONCENTER_API_KEY", "")
open(sys.argv[2], "w").write(f"TONCENTER_API_KEY={k}\n" if k and "\n" not in k else "")
PY
)
envsum=$( (cat "$A/app.env"; echo "$ADMIN") | sha256sum | cut -c1-16)
if [ "$(docker inspect -f '{{index .Config.Labels "sham.env"}}' "$NAME" 2>/dev/null)" != "$envsum" ] || [ "$(docker inspect -f '{{.RestartCount}}' "$NAME" 2>/dev/null || echo 0)" -ge 3 ]; then docker rm -f "$NAME" >/dev/null 2>&1; fi
if [ "$(docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null)" != "true" ]; then
  docker rm -f "$NAME" >/dev/null 2>&1
  docker run -d --name "$NAME" --label "sham.env=$envsum" --restart unless-stopped --memory 1g --cpus 1 --cpu-shares 256 -p 127.0.0.1:3100:3100 \
    --env-file "$A/app.env" -e ATHAR_ADMIN="$ADMIN" -e ATHAR_DATA_DIR=/data -v "$A/data:/data" "$NAME:live" >/dev/null 2>>"$L/athar.log" && log "app started" || log "app start failed"
  sleep 15
fi

step "health and publish"
phase=starting
curl -fsS -m 15 -o /dev/null http://127.0.0.1:3100/ 2>/dev/null && curl -fsS -m 25 -o /dev/null "$url/" 2>/dev/null && phase=ready
last=$(cat "$A/published" 2>/dev/null); at=$(cat "$A/published.at" 2>/dev/null || echo 0)
if [ "$last" != "$url $phase" ] || [ $(( $(date +%s) - at )) -ge 240 ]; then publish "$url" "$phase" || log "publish failed"; fi
step done
