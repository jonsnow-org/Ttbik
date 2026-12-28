#!/usr/bin/env bash
# Builds and starts the OKX trading bot on THIS machine. Called by the okxbot-deploy.timer (Oracle, primary) and by a hook in
# deploy/instabox/updater.sh (InstaBox, standby). Inert unless ALL hold:
#   1) deploy/okx-bot/ENABLED exists in the repository (the owner's switch, like agent/*_ON),
#   2) /var/lib/ttbik/okxbot.env exists on the machine (TELEGRAM_BOT_TOKEN, ADMIN_IDS, LIVE_ENABLED=false ...), mode 600,
#   3) enough free disk.
# It must run in exactly one place at a time: two machines polling the same Telegram token would fight (HTTP 409).
# Oracle is the primary; InstaBox stays a cold standby (no env file there = inert).
# A failure here never touches the site, Athar or the media engine: separate compose project, retried at most every 6 hours per version.
set -uo pipefail
R="${R:-/opt/ttbik}"; D="$R/deploy/okx-bot"; STATE="${STATE:-/var/lib/ttbik}"; ENVF="$STATE/okxbot.env"
now() { date -u +%FT%TZ; }
run() { if [ -n "${DRY_RUN:-}" ]; then echo "DRY: $*"; else "$@"; fi; }
[ -f "$D/ENABLED" ] || exit 0
[ -f "$ENVF" ] || { echo "$(now) okxbot: $ENVF missing, not started" > "$STATE/okxbot_status" 2>/dev/null; exit 0; }
grep -q '^TELEGRAM_BOT_TOKEN=.\+' "$ENVF" || { echo "$(now) okxbot: token empty" > "$STATE/okxbot_status" 2>/dev/null; exit 0; }
[ "$(df --output=avail -k / | tail -1)" -ge 3000000 ] || { echo "$(now) okxbot: low disk, skipped" > "$STATE/okxbot_status"; exit 0; }
# Real-money switch (the owner's, like ENABLED): deploy/okx-bot/LIVE_ON in the repository turns on live trading for every user
# who links their own OKX account and confirms live mode. Without the file the container always gets LIVE_ENABLED=false.
if [ -f "$D/LIVE_ON" ]; then export OKXBOT_LIVE=true; else export OKXBOT_LIVE=false; fi
# Owner maintenance pause: do not open entries, but retain management of existing positions.
if [ -f "$D/PAUSE_NEW_ENTRIES" ]; then export OKXBOT_ENTRIES_PAUSED=true; else export OKXBOT_ENTRIES_PAUSED=false; fi
V=$( (find "$R/okx-bot" -type f \( -name "*.py" -o -name Dockerfile -o -name requirements.txt -o -name "strategy_promotion_policy.json" -o -name "quant_policy.json" -o -name "meta_model_weights.json" \) | sort | xargs cat; cat "$D/docker-compose.yml"; echo "live=$OKXBOT_LIVE entries_paused=$OKXBOT_ENTRIES_PAUSED") | sha1sum | cut -c1-12)
[ -f "$STATE/okxbot_ok_$V" ] && exit 0
[ -n "$(find "$STATE" -maxdepth 1 -name "okxbot_fail_$V" -mmin -360 2>/dev/null)" ] && exit 0
chmod 600 "$ENVF" 2>/dev/null
mkdir -p "$STATE/okxbot" && chmod 700 "$STATE/okxbot" && chown 10001:10001 "$STATE/okxbot" 2>/dev/null
# A fixed machine identity for the container (see docker-compose.yml): made once, never changed, so stored OKX logins survive rebuilds.
MID="$STATE/okxbot-machine-id"
[ -s "$MID" ] || { od -An -tx1 -N16 /dev/urandom | tr -d ' \n' > "$MID" && echo >> "$MID"; }
chmod 644 "$MID" 2>/dev/null
# The secret that encrypts users' exchange keys: made once on this machine, outside the data directory, never in the repository.
KS="$STATE/okxbot-keys-secret"
[ -s "$KS" ] || (umask 077; od -An -tx1 -N32 /dev/urandom | tr -d ' \n' > "$KS")
OKXBOT_KEYS_SECRET="$(cat "$KS")"; export OKXBOT_KEYS_SECRET
if (cd "$D" && run timeout 900 docker compose up -d --build > "$STATE/okxbot.log" 2>&1); then
  rm -f "$STATE"/okxbot_ok_* "$STATE"/okxbot_fail_*; touch "$STATE/okxbot_ok_$V"; echo "$(now) okxbot OK $V" > "$STATE/okxbot_status"
else
  touch "$STATE/okxbot_fail_$V"; echo "$(now) okxbot FAILED $V (old container kept)" > "$STATE/okxbot_status"
fi
