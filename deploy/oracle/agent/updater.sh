#!/usr/bin/env bash
# Pull-based auto-deploy for the Oracle VM (runs every 2 minutes from systemd).
# Pulls the branch; if files that matter here changed, rebuilds the containers.
# A failed build leaves the previous containers running.
set -uo pipefail
. /opt/ttbik/deploy/oracle/agent/common.sh
exec 9>/var/lock/ttbik-updater.lock; flock -n 9 || exit 0
# The production line is `main` (the same one Vercel and Cloudflare deploy), never a working branch: the file agent/BRANCH can name another
# branch for an emergency (e.g. to pin an older fix), and deleting it falls back to main.
BR="${BRANCH:-$(tr -d ' \n' < "$OR/agent/BRANCH" 2>/dev/null)}"; BR="${BR:-main}"
wait_idle() {   # fail-open: any problem with the check means "idle"
  local i b
  for i in $(seq 1 40); do
    b=$(cd "$OR" && timeout 20 docker compose --profile site exec -T site node -e "fetch('http://127.0.0.1:3000/api/ops/coder-busy',{headers:{authorization:'Bearer '+process.env.CRON_SECRET}}).then(r=>r.json()).then(j=>console.log(j.busy)).catch(()=>console.log(0))" 2>/dev/null | tr -dc '0-9')
    [ -z "$b" ] && return 0
    [ "$b" = 0 ] && return 0
    sleep 15
  done
  return 0
}
cd /opt/ttbik || exit 0
bash "$OR/agent/ensure-model-port.sh" >/dev/null 2>&1 || true      # the reverse proxy reaches the Sham Pro host on this machine (port 7860, Docker ranges only)
if ! git fetch -q --depth 1 origin "$BR" 2>/dev/null; then echo "$(now) fetch failed" > "$STATE/last_update"; report; exit 0; fi
NEW=$(git rev-parse FETCH_HEAD); CUR=$(git rev-parse HEAD)
# the site's settings come from Vercel with no hand copying, only inside the window the owner opens from the bot panel (agent/env-sync.sh)
[ -f "$OR/agent/SITE_ON" ] && [ -f "$OR/agent/env-sync.sh" ] && { bash "$OR/agent/env-sync.sh" >/dev/null 2>&1 || true; }
PROFILES=$(cat "$OR/profiles" 2>/dev/null || true)   # e.g. "--profile site"
PATHS='^(media-bot/|deploy/oracle/)'
case "$PROFILES" in *site*) PATHS='^(media-bot/|deploy/oracle/|src/|public/|prisma/|package(-lock)?\.json|next\.config\.mjs|vercel\.json)';; esac
[ -f "$OR/agent/ATHAR_ON" ] && PATHS="$PATHS|^athar/"
# the site itself (agent/SITE_ON, docs/HOSTING.md): its sources count too
[ -f "$OR/agent/SITE_ON" ] && PATHS="$PATHS|^(src/|public/|prisma/|package(-lock)?\.json|next\.config\.mjs|vercel\.json|scripts/hosting/|deploy/hosting/)"
if [ "$NEW" != "$CUR" ] || [ -f "$STATE/force-update" ]; then
  CHANGED=$(git diff --name-only "$CUR" "$NEW" 2>/dev/null | grep -E "$PATHS" || true)
  # 2026-12-12 (owner: relieve Oracle): the machine has 2 ARM cores shared with Athar, the media engine and the model host, and the production line gets 2-4 commits an hour, each of
  # which rebuilt the whole Next.js site (a load spike and a container swap every time). A change that touches ONLY the site's own sources waits until the last site build is at
  # least SITE_REBUILD_MIN minutes old (default 45); nothing is reset meanwhile, so the next tick looks again and the accumulated changes go out together. Never held: a commit whose
  # message carries [deploy], a forced update, and any change to media-bot/, athar/ or deploy/oracle/ (those are not site-only).
  SITE_ONLY='^(src/|public/|prisma/|package(-lock)?\.json|next\.config\.mjs|vercel\.json|scripts/hosting/|deploy/hosting/)'
  if [ ! -f "$STATE/force-update" ] && [ -n "$CHANGED" ] && ! printf '%s\n' "$CHANGED" | grep -qvE "$SITE_ONLY"; then
    case "$(git log -1 --format=%B FETCH_HEAD 2>/dev/null)" in
      *"[deploy]"*) ;;
      *)
        LASTB=$(cat "$STATE/site_built_epoch" 2>/dev/null || echo 0); case "$LASTB" in ''|*[!0-9]*) LASTB=0;; esac
        if [ $(( $(date +%s) - LASTB )) -lt $(( ${SITE_REBUILD_MIN:-45} * 60 )) ]; then
          echo "$(now) site-only change held (last site build under ${SITE_REBUILD_MIN:-45} min ago)" > "$STATE/update_hold"
          report; exit 0
        fi;;
    esac
  fi
  rm -f "$STATE/update_hold"
  git reset -q --hard "$NEW"
  bash "$OR/agent/ensure-sweeper.sh" >/dev/null 2>&1 || true
  bash "$OR/agent/migrate.sh" >/dev/null 2>&1 || true      # new database scripts (deploy/oracle/migrations) are applied here, once each
  if [ -n "$CHANGED" ] || [ -f "$STATE/force-update" ]; then
    rm -f "$STATE/force-update"
    cd "$OR"
    # shellcheck disable=SC2086
    # build first (the old containers keep serving), then let running Nova tasks finish (at most 10 minutes) before the swap, so a deploy never
    # cuts a task in the middle. If the check cannot be made, the swap goes ahead at once.
    if docker compose $PROFILES build > "$STATE/update.log" 2>&1 && { wait_idle; docker compose $PROFILES up -d >> "$STATE/update.log" 2>&1; }; then
      echo "$(now) OK $(git -C /opt/ttbik rev-parse --short HEAD)" > "$STATE/last_update"
      docker image prune -f >/dev/null 2>&1
      docker builder prune -f --reserved-space 12GB >/dev/null 2>&1 || docker builder prune -f --keep-storage 12GB >/dev/null 2>&1 || true   # the build cache never grows past about 12 GB
    else
      echo "$(now) FAILED $(git -C /opt/ttbik rev-parse --short HEAD)" > "$STATE/last_update"
      tg_notify "فشل بناء التحديث $(git -C /opt/ttbik rev-parse --short HEAD). النسخة القديمة ما زالت تعمل."
    fi
    # The site (Next.js: pages, API, bot webhooks, mini apps) is built on its own too (agent/SITE_ON): a failed build leaves the running site in
    # place, can never block the media engine or Athar, and the gate (cloudflare/site-gate) sends visitors to Vercel while this one is down.
    if [ -f "$OR/agent/SITE_ON" ]; then
      if ! grep -qE '^DATABASE_URL=.+' "$OR/.env" 2>/dev/null; then
        echo "$(now) WAITING for the settings: tap «نقل الإعدادات إلى Oracle» in the bot panel" > "$STATE/site_status"
      elif docker compose --profile site up -d --build site > "$STATE/site.log" 2>&1; then
        echo "$(now) OK $(git -C /opt/ttbik rev-parse --short HEAD)" > "$STATE/site_status"
        date +%s > "$STATE/site_built_epoch"
        [ -f "$STATE/site_was_ok" ] || { touch "$STATE/site_was_ok"; tg_notify "الموقع يعمل الآن على Oracle. جرّب /api/health?deep=1 ثم اختر الوضع من لوحة الاستضافة."; }
      else
        echo "$(now) FAILED: $(tail -3 "$STATE/site.log" | tr '\n' ' ' | mask | cut -c1-200)" > "$STATE/site_status"
        tg_notify "فشل بناء الموقع على Oracle. النسخة السابقة ما زالت تعمل (إن وُجدت)، والبوابة تحوّل إلى Vercel عند الحاجة."
      fi
    fi
    # Athar is built on its own so a problem there can never block the media engine or the rest.
    if [ -f "$OR/agent/ATHAR_ON" ]; then
      # public address of the management wallet (not a secret); put it in agent/ATHAR_ADMIN to switch the app from "soon" to live
      # secret address of the management panel: created once, kept on this machine, sent only to the owner on Telegram
      NEWPATH=""
      if [ ! -s "$STATE/athar_admin_path" ]; then head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n' | cut -c1-24 > "$STATE/athar_admin_path"; chmod 600 "$STATE/athar_admin_path"; NEWPATH=1; fi
      export ATHAR_ADMIN_PATH="$(cat "$STATE/athar_admin_path")"
      # throw-away key that only signs free (under 100 KiB) permanent uploads; it holds nothing
      [ -s "$STATE/athar_turbo_key" ] || { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$STATE/athar_turbo_key"; chmod 600 "$STATE/athar_turbo_key"; }
      export ATHAR_TURBO_KEY="$(cat "$STATE/athar_turbo_key")"
      # where token metadata/pictures are asked for (written into the contract at launch): the Vercel mirror in front of this server
      [ -s "$OR/agent/ATHAR_META_BASE" ] && export ATHAR_META_BASE="$(tr -d ' \r\n' < "$OR/agent/ATHAR_META_BASE")"
      [ -f "$OR/agent/ATHAR_ADMIN" ] && export ATHAR_ADMIN="$(tr -d ' \r\n' < "$OR/agent/ATHAR_ADMIN")"
      if docker compose --profile athar up -d --build athar-web > "$STATE/athar.log" 2>&1; then
        echo "$(now) OK" > "$STATE/athar_status"
        if [ -n "$NEWPATH" ]; then tg_notify "رابط إدارة أثر (سرّي، لا تشاركه): https://athar.$(getkv "$OR/.env" PUBLIC_HOST)/$ATHAR_ADMIN_PATH"; fi
        # Test-network twin of the app (same code, own hostname): rehearse and show test tokens without touching the real one.
        # Switched on by agent/ATHAR_TEST_ADMIN (the test wallet's public address). A failure here never affects the real app.
        if [ -s "$OR/agent/ATHAR_TEST_ADMIN" ]; then
          export ATHAR_TEST_ADMIN="$(tr -d ' \r\n' < "$OR/agent/ATHAR_TEST_ADMIN")"
          if docker compose --profile athar up -d --build athar-web-test > "$STATE/athar_test.log" 2>&1; then echo "$(now) OK" > "$STATE/athar_test_status"; else echo "$(now) FAILED: $(tail -3 "$STATE/athar_test.log" | tr '\n' ' ' | mask | cut -c1-200)" > "$STATE/athar_test_status"; fi
        else
          # owner order 2026-12-12: the test twin is retired (no file = no container): stop and remove it, once, quietly
          docker compose --profile athar rm -sf athar-web-test >/dev/null 2>&1 || true; rm -f "$STATE/athar_test_status" "$STATE/athar_test.log"
        fi
        # Caddyfile is a single-file bind mount: git replaces the file, so the container keeps seeing the old one
        # until it restarts. Restart Caddy only when the file is newer than the running container (certificates persist).
        cid=$(docker compose ps -q caddy 2>/dev/null | head -1)
        cse=$(date -d "$(docker inspect -f '{{.State.StartedAt}}' "$cid" 2>/dev/null)" +%s 2>/dev/null || echo 0)
        cf=$(stat -c %Y "$OR/Caddyfile" 2>/dev/null || echo 0)
        if [ -n "$cid" ] && [ "$cf" -gt "$cse" ]; then docker compose restart caddy >> "$STATE/athar.log" 2>&1 || true; fi
      else
        echo "$(now) FAILED: $(tail -3 "$STATE/athar.log" | tr '\n' ' ' | mask | cut -c1-200)" > "$STATE/athar_status"
        tg_notify "فشل بناء تطبيق أثر. باقي الخدمات لم تتأثر."
      fi
    fi
  else
    echo "$(now) OK (no relevant changes) $(git rev-parse --short HEAD)" > "$STATE/last_update"
  fi
fi
# Use the room of an enlarged boot volume (agent/grow-disk.sh): a read-only check unless the owner raised the size in the Oracle console.
[ -f "$OR/agent/grow-disk.sh" ] && { bash "$OR/agent/grow-disk.sh" >/dev/null 2>&1 || true; }
# The isolated runner of the Sham notebooks (agent/install-sham.sh, owner-approved; it never touches Athar or the media engine). Done outside the
# update block above, once per version of the installer: when the update that brings it arrives, the running updater is still the old file.
if [ -f "$OR/agent/SHAM_ON" ] && [ -f "$OR/agent/install-sham.sh" ]; then
  SV=$(sha1sum "$OR/agent/install-sham.sh" | cut -c1-12)
  [ -f "$STATE/sham_ok_$SV" ] || { bash "$OR/agent/install-sham.sh" > "$STATE/sham_install.log" 2>&1 && touch "$STATE/sham_ok_$SV"; }
fi
# The Zenobia ledger wallet (agent/install-zenobia.sh, owner-approved 2026-10-12; isolated like the Sham runner, never touches Athar or the media engine).
# Done once per version of its files; a failure here changes nothing else.
if [ -f "$OR/agent/ZENOBIA_ON" ] && [ -f "$OR/agent/install-zenobia.sh" ]; then
  ZV=$(cat "$OR/agent/install-zenobia.sh" "$OR/zenobia-ledger/ledger.mjs" "$OR/zenobia-ledger/sweep.mjs" "$OR/zenobia-ledger/Dockerfile" "$OR/zenobia-ledger/package.json" "$OR/zenobia-ledger/contracts/"*.b64 "$OR/agent/ZENOBIA_COLLECTION_ON" "$OR/agent/ZENOBIA_SILK_ON" "$OR/agent/ZENOBIA_MINT_TO" 2>/dev/null | sha1sum | cut -c1-12)
  # a failed version is retried at most every 6 hours, and the owner is told only the first time
  if [ ! -f "$STATE/zenobia_ok_$ZV" ] && [ -z "$(find "$STATE" -maxdepth 1 -name "zenobia_fail_$ZV" -mmin -360 2>/dev/null)" ]; then
    if bash "$OR/agent/install-zenobia.sh" > "$STATE/zenobia_install.log" 2>&1; then
      touch "$STATE/zenobia_ok_$ZV"
    else
      [ -f "$STATE/zenobia_fail_$ZV" ] || tg_notify "تعذّر تشغيل محفظة سجل زنوبيا. باقي الخدمات لم تتأثر."
      touch "$STATE/zenobia_fail_$ZV"
    fi
  fi
fi
# Encrypted off-box copy of everything that exists only on this disk (owner's order 2026-12-12, before the 100 GB rebuild; deploy/oracle/migrate/).
# Runs only while agent/MIGRATE_EXPORT_ON exists AND the owner's PUBLIC key is committed at migrate/owner_pub.pem (only the owner's private key opens the
# bundle). Once per content of the flag file (put the word "final" in it for the last copy, which pauses the two writer containers for a moment).
if [ -f "$OR/agent/MIGRATE_EXPORT_ON" ] && [ -s "$OR/migrate/owner_pub.pem" ] && [ -f "$OR/migrate/export.sh" ]; then
  MV=$(sha1sum "$OR/agent/MIGRATE_EXPORT_ON" | cut -c1-12)
  if [ ! -f "$STATE/migrate_export_ok_$MV" ] && [ -z "$(find "$STATE" -maxdepth 1 -name "migrate_export_fail_$MV" -mmin -120 2>/dev/null)" ]; then
    MARGS="--telegram"; grep -qi final "$OR/agent/MIGRATE_EXPORT_ON" && MARGS="--final --telegram"
    if bash "$OR/migrate/export.sh" $MARGS > "$STATE/migrate_export.log" 2>&1 && ! grep -q "FAILED\|failed" "$STATE/migrate_export.log"; then
      touch "$STATE/migrate_export_ok_$MV"; tg_notify "اكتمل تصدير نسخة الانتقال المشفّرة وأُرسلت إلى هذه المحادثة. لا يفتحها إلا مفتاحك الخاص."
    else touch "$STATE/migrate_export_fail_$MV"; tg_notify "تعذّر تصدير نسخة الانتقال. السجل على الخادم: migrate_export.log"; fi
  fi
fi
# The coder sandbox runner (agent/install-coder-sandbox.sh, owner-approved 2026-10-21; isolated like the two above). Once per version of its
# files; a failed version is retried at most every 6 hours. A failure here changes nothing else.
if [ -f "$OR/agent/CODER_SANDBOX_ON" ] && [ -f "$OR/agent/install-coder-sandbox.sh" ]; then
  CV=$(cat "$OR/agent/install-coder-sandbox.sh" /opt/ttbik/coder-sandbox/install.sh /opt/ttbik/coder-sandbox/runner.mjs /opt/ttbik/coder-sandbox/docker-compose.yml /opt/ttbik/coder-sandbox/Dockerfile.* "$OR/Caddyfile" 2>/dev/null | sha1sum | cut -c1-12)
  if [ ! -f "$STATE/coder_sbx_ok_$CV" ] && [ -z "$(find "$STATE" -maxdepth 1 -name "coder_sbx_fail_$CV" -mmin -360 2>/dev/null)" ]; then
    if bash "$OR/agent/install-coder-sandbox.sh" > "$STATE/coder_sbx_install.log" 2>&1; then touch "$STATE/coder_sbx_ok_$CV"; else touch "$STATE/coder_sbx_fail_$CV"; fi
  fi
fi
# Qalam's inference server (qalam/serve/server.py, owner order 2026-12-10: Qalam must be testable in the Mini App). Enabled by agent/QALAM_ON; built and started on its own
# (profile "qalam"), once per version of its files, a failed version retried at most every 6 hours. A failure here changes nothing else: the site and the media engine
# are separate services. The image is small and the model lazy (loaded at the first message, dropped after 15 quiet minutes): see Dockerfile.qalam.
if [ -f "$OR/agent/QALAM_ON" ] && [ -f "$OR/Dockerfile.qalam" ]; then
  QV=$(cat "$OR/Dockerfile.qalam" /opt/ttbik/qalam/serve/server.py "$OR/docker-compose.yml" 2>/dev/null | sha1sum | cut -c1-12)
  if [ ! -f "$STATE/qalam_ok_$QV" ] && [ -z "$(find "$STATE" -maxdepth 1 -name "qalam_fail_$QV" -mmin -360 2>/dev/null)" ]; then
    if (cd "$OR" && docker compose --profile qalam up -d --build qalam > "$STATE/qalam.log" 2>&1); then
      touch "$STATE/qalam_ok_$QV"; echo "$(now) OK" > "$STATE/qalam_status"
      cid=$(cd "$OR" && docker compose ps -q caddy 2>/dev/null | head -1)      # the Caddyfile gained /qalam-srv/: restart Caddy once if it is older than the file (certificates persist)
      cse=$(date -d "$(docker inspect -f '{{.State.StartedAt}}' "$cid" 2>/dev/null)" +%s 2>/dev/null || echo 0)
      [ -n "$cid" ] && [ "$(stat -c %Y "$OR/Caddyfile" 2>/dev/null || echo 0)" -gt "$cse" ] && (cd "$OR" && docker compose restart caddy >> "$STATE/qalam.log" 2>&1) || true
    else
      touch "$STATE/qalam_fail_$QV"; echo "$(now) FAILED: $(tail -3 "$STATE/qalam.log" | tr '\n' ' ' | mask | cut -c1-200)" > "$STATE/qalam_status"
      tg_notify "تعذّر تشغيل خادم قلم. باقي الخدمات لم تتأثر."
    fi
  fi
fi
report
