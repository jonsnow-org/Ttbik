#!/usr/bin/env bash
# One-time setup on the InstaBox machine (run as root): start the three services after every boot and check for updates every 5 minutes.
# (docker start, not compose up: compose would recreate Athar without its secret settings, which only the updater exports.)
set -euo pipefail
chmod +x /opt/ttbik/deploy/instabox/updater.sh
cat > /etc/cron.d/sham-instabox <<'CRON'
*/5 * * * * root bash /opt/ttbik/deploy/instabox/updater.sh
@reboot root sleep 20; docker start ttbik-site-1 ttbik-athar-web-1 ttbik-media-engine-1 >> /data/instabox-updater.log 2>&1
CRON
chmod 644 /etc/cron.d/sham-instabox
(systemctl enable --now cron || service cron start) >/dev/null 2>&1 || true
echo installed
