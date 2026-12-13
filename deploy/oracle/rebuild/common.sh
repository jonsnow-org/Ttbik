# Shared first-boot helpers for the rebuilt Oracle servers (sourced by sham-web.sh / sham-pro.sh, which cloud-init runs once as root).
# The backups sit in the private bucket sham-ai-backup; the server reads them as itself (instance principal: dynamic group
# sham-instances + one read-objects policy line, both set by the owner). Nothing here holds a secret.
NS=frnv9vc8rs0u; BUCKET=sham-ai-backup
log(){ echo "$(date -u +%FT%TZ) $*"; }
oci_ready(){
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq || true
  apt-get install -y -qq python3-venv curl git cron ca-certificates >/dev/null || true
  [ -x /opt/ocicli/bin/oci ] || { python3 -m venv /opt/ocicli && /opt/ocicli/bin/pip install -q oci-cli; }
}
obj(){ /opt/ocicli/bin/oci --auth instance_principal os object get -ns "$NS" -bn "$BUCKET" --name "$1" --file - ; }
wait_bucket(){   # the read policy may be added after this server starts: keep asking every 5 minutes, for up to 7 days
  local i=0
  until /opt/ocicli/bin/oci --auth instance_principal os object head -ns "$NS" -bn "$BUCKET" --name sham-final.tgz >/dev/null 2>&1; do
    i=$((i+1)); [ $i -gt 2016 ] && { log "no bucket access after 7 days"; exit 1; }
    log "waiting for read access to the backup bucket"; sleep 300
  done
}
