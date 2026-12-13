#!/bin/bash
# cloud-init user-data for sham-web (2 OCPU / 12 GB, 150 GB): the site, Athar and the bots, restored from the 2026-12-13 backups.
# Runs once on first boot; log in /var/log/sham-restore.log. Same steps as the manual restore: unpack, move the old address to this
# server's address, then the repository's own bootstrap.sh and install-agent.sh. Sham Pro (ocarun) lives on sham-pro, not here.
exec >>/var/log/sham-restore.log 2>&1
set -u
[ -f /var/lib/sham-restore.done ] && exit 0
oci_ready; wait_bucket
log "unpacking sham-all.tgz"
obj sham-all.tgz | tar -xzf - -C / --exclude=etc/ssh --exclude=home --exclude=root --exclude=var/lib/ocarun --exclude=var/spool/cron/crontabs/ocarun || { log "sham-all failed"; exit 1; }
log "unpacking sham-final.tgz (taken with the services stopped, so it wins)"
obj sham-final.tgz | tar -xzf - -C / --exclude=var/lib/ocarun --exclude=var/spool/cron/crontabs/ocarun || { log "sham-final failed"; exit 1; }
# the old box's "done once" marks would stop the updater from installing the Sham, Zenobia, Qalam and coder runners on this new box
rm -f /var/lib/ttbik/sham_ok_* /var/lib/ttbik/zenobia_ok_* /var/lib/ttbik/zenobia_fail_* /var/lib/ttbik/qalam_ok_* /var/lib/ttbik/qalam_fail_* \
      /var/lib/ttbik/coder_sbx_ok_* /var/lib/ttbik/coder_sbx_fail_* /var/lib/ttbik/site_was_ok
W=$(curl -fsS https://api.ipify.org || curl -fsS https://ifconfig.me); D=${W//./-}
log "new address $W"
sed -i "s/89-168-89-15/$D/g; s/89\.168\.89\.15/$W/g" /opt/ttbik/deploy/oracle/*.env /etc/sham/sham.env 2>/dev/null
bash /opt/ttbik/deploy/oracle/bootstrap.sh && bash /opt/ttbik/deploy/oracle/agent/install-agent.sh || { log "bootstrap failed"; exit 1; }
touch /var/lib/sham-restore.done; log "sham-web restored"
