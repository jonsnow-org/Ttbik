#!/usr/bin/env bash
# The site as one more backup on the Lightning Studio (owner 2026-12-16: "تفعيل ليثنينك كمسار احتياطي للمواقع والمشاريع"; 2026-12-18: settings moved on the owner's yes).
# Order stays: Vercel first, then InstaBox, then the other backups, Lightning last. The gate (cloudflare/site-gate) reads model-endpoints/lightning-site.json and uses this
# copy only while it says "ready" and is under 10 minutes old. Sham Pro is this Studio's main job: the site never starts a build without 4.5 GB free, builds at nice 19,
# and is the first process the kernel stops if memory runs out. Called every ~45 s by hosting/oracle/run.sh ensure (only while hosting/lightning-site/ON exists).
# This folder is outside run.sh's WATCH list, so a change here never restarts the models.
#   site.sh          settings once, keep the server and the tunnel up, publish the address
#   site.sh build    build the site from the Studio's copy of the repository (run in the background by the line above)
#   site.sh stop     stop the server and the tunnel, publish "off"
set -u
B="$HOME/models"; S="$B/site"; L="$B/log"; HERE="$B/ttbik/hosting/lightning-site"
mkdir -p "$S" "$L"; chmod 700 "$S"
log() { echo "$(date -u +%FT%TZ) $*" >>"$L/site.log"; }
kv() { grep -m1 "^$1=" "$B/.env" 2>/dev/null | cut -d= -f2-; }
# Processes are found by what they run, not by a saved pid: the pid that `$!` saved could belong to a short-lived parent, so every run took the server
# for dead and started another (live 2026-12-18 06:36: "server started" every 45 s while the first one served).
pid_of() { case "$1" in server) pgrep -o -f "launch.mjs run $S/site.json" ;; tunnel) pgrep -o -f "$S/cloudflared tunnel .*127.0.0.1:3000" ;; esac; }
alive() { [ -n "$(pid_of "$1")" ]; }
stopit() { local p g; for p in $(pid_of "$1"); do g=$(ps -o pgid= -p "$p" 2>/dev/null | tr -d ' '); if [ "$g" = "$p" ]; then kill -TERM -- "-$p" 2>/dev/null; else kill -TERM "$p" 2>/dev/null; fi; done; rm -f "$S/$1.pid"; }
publish() { NOTE="$(tail -n 4 "$L/site.log" 2>/dev/null; echo "step: $(cat "$S/step" 2>/dev/null)"; [ "$2" = ready ] || tail -n 3 "$L/site-server.log" 2>/dev/null)" GITHUB_TOKEN="$(kv GITHUB_TOKEN)" timeout 90 python3 "$HERE/publish.py" "$1" "$2" "$(cat "$S/built" 2>/dev/null || echo none)" 2>>"$L/site.log" && date +%s >"$S/published.at" && echo "$1 $2" >"$S/published"; }
mem_free_kb() { awk '/^MemAvailable:/{print $2}' /proc/meminfo; }

# The build runs in one of two folders (slot a / slot b) and the server runs from that same folder: Next's standalone output links to the
# build's own node_modules by absolute path, so a copy moved elsewhere fails with MODULE_NOT_FOUND (live 2026-12-18 04:19). The other slot keeps
# the running build until the new one is done; $S/app is a link to the live one.
build() {
  exec 7>"$S/build.lock"; flock -n 7 || exit 0
  local rev cur slot
  rev=$(git -C "$B/ttbik" rev-parse HEAD) || exit 1
  cur=$(readlink "$S/app" 2>/dev/null); case "$cur" in "$S/slot-a"/*) slot="$S/slot-b" ;; *) slot="$S/slot-a" ;; esac
  rm -rf "$slot" "$S/src.new" "$S/app.new"; mkdir -p "$slot"
  git -C "$B/ttbik" archive HEAD | tar -x -C "$slot" || { log "build: archive failed"; exit 1; }
  log "build ${rev:0:8} started in ${slot##*/}"
  cd "$slot" || exit 1
  export npm_config_cache="$S/npm-cache"
  # ONE core only (2026-12-29): llama.cpp's four threads wait for each other, so a build spread over all four made Sham Pro's steps run past their limit
  # for as long as the build lasted (after every Studio restart). The backup may take longer to build; the model may not.
  local one=""; command -v taskset >/dev/null 2>&1 && one="taskset -c 0"
  if ! $one nice -n 19 npm ci --no-audit --no-fund >>"$L/site-build.log" 2>&1; then log "build ${rev:0:8}: npm ci failed"; date +%s >"$S/build.failed"; exit 1; fi
  if ! $one nice -n 19 node "$HERE/launch.mjs" build "$S/site.json" -- npm run build >>"$L/site-build.log" 2>&1; then log "build ${rev:0:8}: next build failed"; date +%s >"$S/build.failed"; exit 1; fi
  [ -f .next/standalone/server.js ] || { log "build ${rev:0:8}: no standalone server"; date +%s >"$S/build.failed"; exit 1; }
  cp -a .next/static .next/standalone/.next/static && cp -a public .next/standalone/public || { log "build: copy failed"; exit 1; }
  [ -d "$S/app" ] && [ ! -L "$S/app" ] && { stopit server; rm -rf "$S/app" "$S/app.old"; }   # the first version's copied folder
  ln -sfn "$slot/.next/standalone" "$S/app.link" && mv -T "$S/app.link" "$S/app" && echo "$rev" >"$S/built" && rm -rf "$S/build.failed" "$S/app.old"
  stopit server   # the next run starts the new build
  log "build ${rev:0:8} done"
}

stop_all() { stopit server; stopit tunnel; publish "" off >/dev/null 2>&1; log "stopped"; }

case "${1:-ensure}" in
  build) build; exit ;;
  stop) exec 8>"$S/lock"; flock 8; stop_all; exit ;;
esac

# An earlier run of this script still alive after 10 minutes is stuck (live 2026-12-18: one run from 04:37 held the lock for 45 minutes and the
# record went stale). Stop it (only the script: the server, tunnel or engine it started keep running) and use a new lock file.
for p in $(ps -eo pid=,etimes=,args= | awk -v me=$$ -v lim=600 '$1!=me && $2>lim && $3=="bash" && $4 ~ /lightning-site\/site\.sh$/ && NF==4 {print $1}'); do
  log "a run stuck for $(ps -o etimes= -p "$p" | tr -d ' ')s at step '$(cat "$S/step" 2>/dev/null)' was stopped"; kill -TERM "$p" 2>/dev/null
done
exec 8>"$S/run.lock"; flock -n 8 || exit 0
step() { echo "$*" >"$S/step"; }

step "settings"
# 1. the settings, once, straight from the site (src/app/api/ops/host-env): tried at most once an hour until they arrive. Values are never printed.
if [ ! -s "$S/site.json" ]; then
  [ -n "$(find "$S/env.tried" -mmin -60 2>/dev/null)" ] && exit 0
  touch "$S/env.tried"
  tok=$(kv HOST_TOKEN_SHAMPRO); site=$(kv HOST_SITE); site="${site:-https://ttbik.vercel.app}"
  [ -n "$tok" ] || { log "no Sham Pro token: no settings"; exit 0; }
  ( umask 077
    code=$(curl -sS -m 40 -o "$S/env.tmp" -w '%{http_code}' -X POST -H 'x-host-model: shampro' -H "authorization: Bearer $tok" "$site/api/ops/host-env" 2>/dev/null)
    if [ "$code" = "200" ] && python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert d.get('ok') and isinstance(d.get('env'),dict) and d['env']; json.dump(d['env'],open(sys.argv[2],'w'))" "$S/env.tmp" "$S/site.json.tmp" 2>/dev/null; then
      mv "$S/site.json.tmp" "$S/site.json"; echo "$(date -u +%FT%TZ) settings received ($(python3 -c "import json,sys;print(len(json.load(open(sys.argv[1]))))" "$S/site.json") values)" >>"$L/site.log"
    else echo "$(date -u +%FT%TZ) settings refused (HTTP ${code:-none})" >>"$L/site.log"; [ "$code" = "404" ] || [ "$code" = "200" ] && rm -f "$S/env.tried"; fi   # 404, or 200 that is not the settings (live 2026-12-18 02:41: an older deployment answered with a page): the site has not deployed the route yet, ask again soon; a 403 waits an hour
    rm -f "$S/env.tmp" "$S/site.json.tmp" )
  [ -s "$S/site.json" ] || exit 0
fi

step "media hook"
# the media bot's engine as the last backup (media.sh, its own lock), while MEDIA_ON exists
if [ -f "$HERE/MEDIA_ON" ]; then ( setsid nohup bash "$HERE/media.sh" >>"$L/media-run.log" 2>&1 6>&- 7>&- 8>&- 9>&- & )
elif [ -f "$B/media/tunnel.pid" ]; then bash "$HERE/media.sh" stop >>"$L/media-run.log" 2>&1 8>&-; fi

step "build check"
# 2. a build when there is none, or the site's code moved on and the last one is 6 hours old (a backup may lag; the Studio's CPU is Sham Pro's first)
head=$(git -C "$B/ttbik" rev-parse HEAD 2>/dev/null); built=$(cat "$S/built" 2>/dev/null)
need=0; [ -L "$S/app" ] && [ -f "$S/app/server.js" ] && [ -d "$S/app/node_modules/next" ] || need=1   # a Studio restart (live 2026-12-19 10:20) can leave server.js without its node_modules: 1329 "Cannot find module 'next'" restarts, so that counts as no build
[ "$need" = 0 ] && [ "$head" != "$built" ] && [ -n "$(find "$S/built" -mmin +360 2>/dev/null)" ] && need=1
[ -n "$(find "$S/build.failed" -mmin -120 2>/dev/null)" ] && need=0     # a failed build waits two hours
if [ "$need" = 1 ] && ! flock -n "$S/build.lock" true 2>/dev/null; then need=0; fi   # one is running
if [ "$need" = 1 ]; then
  if [ "$(mem_free_kb)" -ge 4700000 ]; then setsid nohup bash "$HERE/site.sh" build >>"$L/site-build.log" 2>&1 8>&- 9>&- & log "build queued (${head:0:8})"
  else [ -z "$(find "$S/lowmem.note" -mmin -60 2>/dev/null)" ] && { touch "$S/lowmem.note"; log "build waits: less than 4.5 GB free"; }; fi
fi
[ -L "$S/app" ] && [ -f "$S/app/server.js" ] && [ -d "$S/app/node_modules/next" ] || exit 0

step "server"
# 3. the server (127.0.0.1:3000), started with the settings by launch.mjs; the kernel stops it before the models if memory runs out
if ! alive server && ! curl -fsS -m 5 -o /dev/null http://127.0.0.1:3000/api/health 2>/dev/null; then
  ( cd "$S/app" && setsid nohup bash -c 'echo 900 >/proc/self/oom_score_adj 2>/dev/null; exec nice -n 15 node "$0" run "$1" -- node server.js' "$HERE/launch.mjs" "$S/site.json" >>"$L/site-server.log" 2>&1 8>&- 9>&- & )
  touch "$S/server.pid"
  log "server started"; sleep 8
fi

step "tunnel"
# 4. the tunnel (a new address each time it starts)
if ! alive tunnel; then
  cf="$S/cloudflared"
  [ -x "$cf" ] || { curl -fsSL -o "$cf" https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 && chmod +x "$cf"; } || { log "no cloudflared"; exit 0; }
  : >"$L/site-tunnel.log"
  setsid nohup "$cf" tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:3000 >>"$L/site-tunnel.log" 2>&1 8>&- 9>&- &
  for _ in $(seq 1 30); do grep -qoE 'https://[a-z0-9-]+\.trycloudflare\.com' "$L/site-tunnel.log" && break; sleep 1; done
  log "tunnel started"
fi
url=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$L/site-tunnel.log" 2>/dev/null | tail -1)

step "health and publish"
# 5. ready only when the page answers both here and through the tunnel; publish on a change, or every 4 minutes (the gate wants it under 10)
phase=starting
if curl -fsS -m 10 -o /dev/null http://127.0.0.1:3000/api/health 2>/dev/null; then
  if [ -n "$url" ] && curl -fsS -m 20 -o /dev/null "$url/api/health" 2>/dev/null; then phase=ready
  elif [ -n "$url" ]; then n=$(( $(cat "$S/tunnel.bad" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$S/tunnel.bad"; [ "$n" -ge 4 ] && { stopit tunnel; rm -f "$S/tunnel.bad"; log "tunnel not answering: restarted"; }; fi
else
  started=$(stat -c %Y "$S/server.pid" 2>/dev/null || echo 0)
  [ $(( $(date +%s) - started )) -gt 300 ] && { stopit server; log "server not answering for 5 minutes: restarted"; }
fi
[ "$phase" = ready ] && rm -f "$S/tunnel.bad"
last=$(cat "$S/published" 2>/dev/null); at=$(cat "$S/published.at" 2>/dev/null || echo 0)
if [ "$last" != "$url $phase" ] || [ $(( $(date +%s) - at )) -ge 240 ]; then publish "$url" "$phase" || log "publish failed"; fi
step "done"
