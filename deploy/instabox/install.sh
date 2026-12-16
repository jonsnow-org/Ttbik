#!/usr/bin/env bash
# One-time setup on the InstaBox machine (run as root): start the three services after every boot and check for updates every 5 minutes.
# (docker start, not compose up: compose would recreate Athar without its secret settings, which only the updater exports.)
set -euo pipefail
chmod +x /opt/ttbik/deploy/instabox/updater.sh
install -m 644 /opt/ttbik/deploy/instabox/sham-instabox.cron /etc/cron.d/sham-instabox
(systemctl enable --now cron || service cron start) >/dev/null 2>&1 || true
echo installed
