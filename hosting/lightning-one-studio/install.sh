#!/usr/bin/env bash
# Lightning free CPU Studio as a BACKUP model host (owner 2026-12-15: everything free; Lightning hosts the projects, no training notebooks).
# Run it ONCE in the Studio's own terminal (the CLI/SDK cannot run commands in a Studio while Lightning's lockdown is on, the web terminal can):
#   HOST_CODE=<one-time code> bash install.sh
# It does exactly what the Oracle box does: hosting/oracle/run.sh install (the code is redeemed at /api/model-host/bootstrap, then cron/loop keeps the model alive and it
# registers its address in the model-endpoints branch, so the site finds it by itself). Nothing is stored in the repository.
set -eu
: "${HOST_CODE:?set HOST_CODE to the one-time setup code (valid 20 minutes, single use)}"
export HOST_SITE="${HOST_SITE:-https://ttbik.vercel.app}"
export HOST_MODELS="${HOST_MODELS:-shampro}"
# run.sh assumes the Oracle box (its public address is the Oracle sslip.io URL behind Caddy). A Studio has no such address: HOST_TUNNEL=1 makes host.py publish a Cloudflare tunnel instead
# (live 2026-12-16: without it the Studio announced https://89-168-89-15.sslip.io/sham-pro and phase=unreachable).
export HOST_TUNNEL=1
B="$HOME/models"; mkdir -p "$B"
if [ ! -d "$B/ttbik/.git" ]; then
  git clone -q --depth 1 --branch claude/free-services-marketplace-h6rwk2 https://github.com/jonsnow-org/ttbik.git "$B/ttbik"
fi
# Auto-start (owner 2026-12-15: not by hand): a Lightning Studio runs .lightning_studio/on_start.sh every time it starts, so a Studio that went to sleep and was started again
# brings the model back by itself. UNVERIFIED until the first real restart of the Studio (the file name is from Lightning's Studio convention, not from a test).
for d in "$HOME/.lightning_studio" "/teamspace/studios/this_studio/.lightning_studio"; do
  { mkdir -p "$d" 2>/dev/null && printf '#!/usr/bin/env bash\nHOST_TUNNEL=1 HOST_MODELS=%s bash %s ensure >>%s 2>&1 &\n' "'$HOST_MODELS'" "'$B/ttbik/hosting/oracle/run.sh'" "'$B/log/on_start.log'" >"$d/on_start.sh" && chmod +x "$d/on_start.sh"; } 2>/dev/null || true
done
exec bash "$B/ttbik/hosting/oracle/run.sh" install
