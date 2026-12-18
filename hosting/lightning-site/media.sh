#!/usr/bin/env bash
# The media bot's engine as the last backup on the Lightning Studio (owner 2026-12-16 and 2026-12-18). It runs MEDIA_ENGINE_ROLE=lightning: it never
# registers at the front door and never moves Telegram's webhook. The site sends it an update only when the primary and the backup did not take it,
# reading its address from model-endpoints/lightning-media.json (ready and under 10 minutes old). Started by site.sh while MEDIA_ON exists.
# Settings: the media bot's own values out of the site's settings file (same bot token as the site, so the webhook secret matches).
set -u
B="$HOME/models"; S="$B/site"; M="$B/media"; L="$B/log"; HERE="$B/ttbik/hosting/lightning-site"
mkdir -p "$M/state"; chmod 700 "$M"
log() { echo "$(date -u +%FT%TZ) $*" >>"$L/media.log"; }
kv() { grep -m1 "^$1=" "$B/.env" 2>/dev/null | cut -d= -f2-; }
publish() { NOTE="$(tail -n 4 "$L/media.log" 2>/dev/null; echo "step: $(cat "$M/step" 2>/dev/null)"; [ "$2" = ready ] || docker logs --tail 6 "$NAME" 2>&1 | cut -c1-200)" GITHUB_TOKEN="$(kv GITHUB_TOKEN)" timeout 60 python3 "$HERE/publish.py" "$1" "$2" "$(cat "$M/image.tree" 2>/dev/null || echo none)" lightning-media && date +%s >"$M/published.at" && echo "$1 $2" >"$M/published"; }
tun_pid() { pgrep -o -f "cloudflared tunnel .*127.0.0.1:10000"; }   # found by what it runs, not by a saved pid (site.sh, 2026-12-18)
tun_alive() { [ -n "$(tun_pid)" ]; }
NAME=sham-ai-media

if [ "${1:-}" = stop ]; then
  docker rm -f "$NAME" >/dev/null 2>&1; p=$(tun_pid) && kill -TERM "$p" 2>/dev/null; rm -f "$M/tunnel.pid"; publish "" off >/dev/null 2>&1; log stopped; exit 0
fi
# An earlier run of this script still alive after 45 minutes is stuck (live 2026-12-18: one run from 04:37 held the lock for 45 minutes and the
# record went stale). Stop it (only the script: the server, tunnel or engine it started keep running) and use a new lock file.
for p in $(ps -eo pid=,etimes=,args= | awk -v me=$$ -v lim=2700 '$1!=me && $2>lim && $3=="bash" && $4 ~ /lightning-site\/media\.sh$/ && NF==4 {print $1}'); do
  log "a run stuck for $(ps -o etimes= -p "$p" | tr -d ' ')s at step '$(cat "$M/step" 2>/dev/null)' was stopped"; kill -TERM "$p" 2>/dev/null
done
exec 6>"$M/run.lock"; flock -n 6 || exit 0
step() { echo "$*" >"$M/step"; }
[ -s "$S/site.json" ] || exit 0
command -v docker >/dev/null 2>&1 || { log "no docker"; exit 0; }

step "image"
# 1. the image, from media-bot/ in the Studio's copy of the repository: built when missing, or when that folder changed and the last build is 6 hours old
tree=$(git -C "$B/ttbik" rev-parse HEAD:media-bot 2>/dev/null); have=$(cat "$M/image.tree" 2>/dev/null)
if [ -n "$tree" ] && [ "$tree" != "$have" ] && { [ -z "$have" ] || [ -n "$(find "$M/image.tree" -mmin +360 2>/dev/null)" ]; } \
   && [ -z "$(find "$M/build.failed" -mmin -120 2>/dev/null)" ]; then
  if [ "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)" -ge 3000000 ]; then
    log "image build started (${tree:0:8})"
    if ( cd "$B/ttbik/media-bot" && nice -n 19 docker build -t "$NAME:next" . >>"$L/media-build.log" 2>&1 ) && docker tag "$NAME:next" "$NAME:live"; then
      echo "$tree" >"$M/image.tree"; rm -f "$M/build.failed"; docker rm -f "$NAME" >/dev/null 2>&1; log "image built"
    else date +%s >"$M/build.failed"; log "image build failed"; fi
  fi
fi
docker image inspect "$NAME:live" >/dev/null 2>&1 || exit 0

step "tunnel"
# 2. the tunnel first: its address is the engine's WEBHOOK_BASE_URL, so a new tunnel restarts the engine
if ! tun_alive; then
  cf="$S/cloudflared"; [ -x "$cf" ] || exit 0
  : >"$L/media-tunnel.log"
  setsid nohup "$cf" tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:10000 >>"$L/media-tunnel.log" 2>&1 6>&- 8>&- 9>&- & touch "$M/tunnel.pid"
  for _ in $(seq 1 30); do grep -qoE 'https://[a-z0-9-]+\.trycloudflare\.com' "$L/media-tunnel.log" && break; sleep 1; done
  docker rm -f "$NAME" >/dev/null 2>&1; log "tunnel started"
fi
url=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$L/media-tunnel.log" 2>/dev/null | tail -1)
[ -n "$url" ] || exit 0

step "engine"
# 3. the engine (2 GB, 1.5 CPUs, low priority: Sham Pro is this Studio's first job)
# The settings file is written every run; the engine is made again when it changed, or when Docker keeps restarting it (live 2026-12-18: a
# container that stopped on a bad setting was restarted by Docker with the same setting and never counted as stopped).
( umask 077; python3 - "$S/site.json" "$M/engine.env" <<'PY'
import json, re, sys
s = json.load(open(sys.argv[1]))
# the site may hold several owner ids ("1,2"); the engine wants one number (config.py): the first one (live 2026-12-18: the engine stopped on it)
owner = (re.search(r"\d+", s.get("OWNER_ID", "") or s.get("NEXT_PUBLIC_OWNER_ID", "")) or [""])[0]
keep = {"BOT_TOKEN": s.get("BOT_TOKEN", ""), "FEED_SECRET": s.get("FEED_SECRET", ""), "NOVA_CREDENTIAL_KEY": s.get("NOVA_CREDENTIAL_KEY", ""), "OWNER_ID": owner}
open(sys.argv[2], "w").write("".join(f"{k}={v}\n" for k, v in keep.items() if v and "\n" not in v))
PY
)
grep -q '^BOT_TOKEN=' "$M/engine.env" || { log "no bot token in the settings"; exit 0; }
envsum=$(sha256sum "$M/engine.env" | cut -c1-16)
if [ "$(docker inspect -f '{{index .Config.Labels "sham.env"}}' "$NAME" 2>/dev/null)" != "$envsum" ] || [ "$(docker inspect -f '{{.RestartCount}}' "$NAME" 2>/dev/null || echo 0)" -ge 3 ]; then
  docker rm -f "$NAME" >/dev/null 2>&1
fi
if [ "$(docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null)" != "true" ]; then
  docker rm -f "$NAME" >/dev/null 2>&1
  docker run -d --name "$NAME" --label "sham.env=$envsum" --restart unless-stopped --memory 2g --cpus 1.5 --cpu-shares 256 -p 127.0.0.1:10000:10000 --env-file "$M/engine.env" \
    -e PORT=10000 -e MEDIA_ENGINE_ROLE=lightning -e MEDIA_ENGINE_ALWAYS_ON=1 -e WEBHOOK_BASE_URL="$url" -e MAX_CONCURRENT_DOWNLOADS=1 \
    -v "$M/state:/state" "$NAME:live" >/dev/null 2>>"$L/media.log" && log "engine started" || log "engine start failed"
  sleep 10
fi

step "health and publish"
# 4. ready only when the engine answers here and through the tunnel; publish on a change, or every 4 minutes
phase=starting
curl -fsS -m 10 -o /dev/null http://127.0.0.1:10000/ 2>/dev/null && curl -fsS -m 20 -o /dev/null "$url/" 2>/dev/null && phase=ready
last=$(cat "$M/published" 2>/dev/null); at=$(cat "$M/published.at" 2>/dev/null || echo 0)
if [ "$last" != "$url $phase" ] || [ $(( $(date +%s) - at )) -ge 240 ]; then publish "$url" "$phase" || log "publish failed"; fi
step "done"
