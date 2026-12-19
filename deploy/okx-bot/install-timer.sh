#!/usr/bin/env bash
# One-time install on the PRIMARY host (Oracle): its own systemd timer runs deploy.sh every 5 minutes. Idempotent.
# It does not touch deploy/oracle/** (hands-off) and it deploys nothing until deploy/okx-bot/ENABLED and /var/lib/ttbik/okxbot.env exist.
# Remove: systemctl disable --now okxbot-deploy.timer && rm /etc/systemd/system/okxbot-deploy.*
set -euo pipefail
D=/opt/ttbik/deploy/okx-bot
[ -f "$D/deploy.sh" ] || { echo "$D/deploy.sh not found: let the Oracle update agent pull the branch with this PR first"; exit 1; }
install -m 644 "$D/okxbot-deploy.service" "$D/okxbot-deploy.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now okxbot-deploy.timer
systemctl list-timers okxbot-deploy.timer --no-pager | head -3
