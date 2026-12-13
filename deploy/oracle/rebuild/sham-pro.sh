#!/bin/bash
# cloud-init user-data for sham-pro (2 OCPU / 12 GB, 50 GB): Sham Pro, run as the user ocarun from ~/models exactly as on the old box
# (hosting/oracle/run.sh, started by ocarun's crontab every minute). Restored from sham-pro-home.tgz + the ocarun parts of sham-final.tgz.
exec >>/var/log/sham-restore.log 2>&1
set -u
[ -f /var/lib/sham-restore.done ] && exit 0
oci_ready; wait_bucket
id ocarun >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/ocarun --shell /bin/bash ocarun
log "unpacking sham-pro-home.tgz"
obj sham-pro-home.tgz | tar -xzf - -C / || { log "sham-pro-home failed"; exit 1; }
log "unpacking ocarun's newest .env, db and crontab from sham-final.tgz"
obj sham-final.tgz | tar -xzf - -C / --wildcards 'var/lib/ocarun/*' 'var/spool/cron/crontabs/ocarun' || log "sham-final had no ocarun parts"
chown -R ocarun:ocarun /var/lib/ocarun
[ -f /var/lib/ocarun/models/.env ] && chmod 600 /var/lib/ocarun/models/.env
if [ -f /var/spool/cron/crontabs/ocarun ]; then chown ocarun:crontab /var/spool/cron/crontabs/ocarun; chmod 600 /var/spool/cron/crontabs/ocarun; fi
systemctl enable --now cron; systemctl restart cron
fallocate -l 4G /swapfile 2>/dev/null && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile && echo '/swapfile none swap sw 0 0' >> /etc/fstab
touch /var/lib/sham-restore.done; log "sham-pro restored; ocarun's cron starts the model within a minute"
