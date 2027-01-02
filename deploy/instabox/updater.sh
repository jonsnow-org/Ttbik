#!/usr/bin/env bash
# Pull-based auto-deploy for the InstaBox machine (every 5 minutes and on every boot, deploy/instabox/sham-instabox.cron). Follows the PRODUCTION branch
# directly (2026-12-17: it followed `main`, whose mirror job hung on the deleted Oracle, and the backup served a days-old site), and runs only
# the site, Athar and the media engine. A failed build leaves the running containers as they are.
set -uo pipefail
exec 9>/tmp/sham-instabox-updater.lock; flock -n 9 || exit 0
R=/opt/ttbik; OR=$R/deploy/oracle; STATE=/var/lib/ttbik; LOG=/data/instabox-updater.log
now() { date -u +%FT%TZ; }
# OKX trading bot (deploy/okx-bot): inert unless its ENABLED switch and the machine's env file exist; its own compose project, so it never blocks the site.
okxbot_hook() { [ -f "$R/deploy/okx-bot/deploy.sh" ] && { timeout 1000 bash "$R/deploy/okx-bot/deploy.sh" >> "$LOG" 2>&1 || true; }; return 0; }
cd "$R" || exit 0
BRANCH="${INSTABOX_BRANCH:-claude/free-services-marketplace-h6rwk2}"
timeout 120 git fetch -q --depth 1 origin "$BRANCH" 2>/dev/null || { echo "$(now) fetch $BRANCH failed" >> "$LOG"; exit 0; }
NEW=$(git rev-parse FETCH_HEAD); CUR=$(git rev-parse HEAD)
# Each service remembers the commit it was last built from ($STATE/instabox-built-<service>). A build that the machine's forced pause
# (Free plan cooldown) cut short, or that failed, leaves its stamp behind, so the next run builds it again instead of seeing
# "HEAD is already the new commit" and keeping the old container for good (2027-01-02: Athar stayed on the old version after a merge).
SERVICES="athar-web site media-engine"   # Athar first: it is the one that holds real money and only lives here
paths_of() { case "$1" in
  site) echo '^(src/|public/|prisma/|package(-lock)?\.json|next\.config\.mjs|Dockerfile|deploy/oracle/docker-compose\.yml|deploy/instabox/docker-compose)';;
  athar-web) echo '^(athar/|deploy/oracle/docker-compose\.yml|deploy/oracle/agent/ATHAR_|deploy/instabox/docker-compose)';;
  media-engine) echo '^(media-bot/|deploy/oracle/docker-compose\.yml|deploy/instabox/docker-compose)';;
esac; }
# a build that failed for this same commit is tried again only after 30 minutes, so a broken commit does not rebuild every 5 minutes
recently_failed() { local f="$STATE/instabox-failed-$1"; [ -f "$f" ] || return 1; read -r c t < "$f"; [ "$c" = "$2" ] && [ $(( $(date +%s) - ${t:-0} )) -lt 1800 ]; }
pending() {  # services whose last good build is not the commit in $1 and whose files changed since that build
  local head="$1" s b out=""
  for s in $SERVICES; do
    b=$(cat "$STATE/instabox-built-$s" 2>/dev/null)
    [ "$b" = "$head" ] && continue
    recently_failed "$s" "$head" && continue
    if [ -z "$b" ] || ! git cat-file -e "$b^{commit}" 2>/dev/null; then out="$out $s"   # never stamped (first run of this script) or history gone
    elif git diff --name-only "$b" "$head" 2>/dev/null | grep -qE "$(paths_of "$s")"; then out="$out $s"
    else echo "$head" > "$STATE/instabox-built-$s"; fi   # nothing of this service changed: the running build is current
  done
  echo "$out"
}
[ "$NEW" = "$CUR" ] && [ ! -f "$STATE/instabox-force" ] && [ -z "$(pending "$CUR")" ] && { okxbot_hook; exit 0; }
[ "$NEW" != "$CUR" ] && git reset -q --hard "$NEW"
okxbot_hook
# keep the machine's schedule in step with the repository (install.sh ran once; later schedule changes arrive here)
if [ -f "$R/deploy/instabox/sham-instabox.cron" ] && ! cmp -s "$R/deploy/instabox/sham-instabox.cron" /etc/cron.d/sham-instabox 2>/dev/null; then
  install -m 644 "$R/deploy/instabox/sham-instabox.cron" /etc/cron.d/sham-instabox 2>/dev/null && echo "$(now) schedule updated" >> "$LOG"
fi
# the machine has no cron daemon: the systemd timer is what actually runs this script, so keep its units in step too
for u in sham-instabox-updater.service sham-instabox-updater.timer; do
  if [ -f "$R/deploy/instabox/$u" ] && ! cmp -s "$R/deploy/instabox/$u" "/etc/systemd/system/$u" 2>/dev/null; then
    install -m 644 "$R/deploy/instabox/$u" "/etc/systemd/system/$u" 2>/dev/null && TIMER_CHANGED=1
  fi
done
[ -n "${TIMER_CHANGED:-}" ] && { systemctl daemon-reload; systemctl enable sham-instabox-updater.timer; echo "$(now) timer updated" >> "$LOG"; } >/dev/null 2>&1
HEAD_NOW=$(git rev-parse HEAD)
SVC=$(pending "$HEAD_NOW")
[ -f "$STATE/instabox-force" ] && SVC="$SERVICES"
rm -f "$STATE/instabox-force"
[ -z "$SVC" ] && { echo "$(now) $(git rev-parse --short HEAD) nothing to rebuild" >> "$LOG"; exit 0; }
# Athar's settings exactly as Oracle's updater gives them (its contract addresses are derived from ATHAR_META_BASE: never build without it)
export ATHAR_ADMIN_PATH="$(cat "$STATE/athar_admin_path" 2>/dev/null)" ATHAR_TURBO_KEY="$(cat "$STATE/athar_turbo_key" 2>/dev/null)"
export ATHAR_META_BASE="$(tr -d ' \r\n' < "$OR/agent/ATHAR_META_BASE" 2>/dev/null)" ATHAR_ADMIN="$(tr -d ' \r\n' < "$OR/agent/ATHAR_ADMIN" 2>/dev/null)"
case "$SVC" in *athar-web*) [ -n "$ATHAR_META_BASE" ] || { echo "$(now) ATHAR_META_BASE missing: Athar not rebuilt" >> "$LOG"; echo "$HEAD_NOW $(date +%s)" > "$STATE/instabox-failed-athar-web"; SVC=${SVC/athar-web/}; };; esac
cd "$OR"
# Docker keeps images and the build cache on the 16 GB system disk (containerd); a Next.js build needs several GB, so make room before
# EACH build, not once: 2027-01-02 the site build left too little room and Athar's image export failed "write /var/lib/containerd".
make_room() { [ "$(df --output=avail -k / | tail -1)" -lt 6000000 ] && { docker builder prune -af >/dev/null 2>&1; docker image prune -f >/dev/null 2>&1; }; return 0; }
DC="docker compose -f docker-compose.yml -f ../instabox/docker-compose.instabox.yml --profile site --profile athar"
for s in $SVC; do   # one at a time: the machine has 8 GB
  make_room
  echo "$(now) $(git -C "$R" rev-parse --short HEAD) $s building" >> "$LOG"
  if $DC build "$s" >> "$LOG" 2>&1 && $DC up -d --no-deps "$s" >> "$LOG" 2>&1; then echo "$(now) $(git -C "$R" rev-parse --short HEAD) $s OK" >> "$LOG"
    echo "$HEAD_NOW" > "$STATE/instabox-built-$s"; rm -f "$STATE/instabox-failed-$s"
  else echo "$(now) $(git -C "$R" rev-parse --short HEAD) $s FAILED (old container kept)" >> "$LOG"; echo "$HEAD_NOW $(date +%s)" > "$STATE/instabox-failed-$s"; fi
done
docker image prune -f >/dev/null 2>&1; docker builder prune -f --keep-storage 2GB >/dev/null 2>&1 || true
tail -n 400 "$LOG" > "$LOG.tmp" 2>/dev/null && mv "$LOG.tmp" "$LOG"
