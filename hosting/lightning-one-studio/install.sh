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
B="$HOME/models"; mkdir -p "$B"
if [ ! -d "$B/ttbik/.git" ]; then
  git clone -q --depth 1 --branch claude/free-services-marketplace-h6rwk2 https://github.com/jonsnow-org/ttbik.git "$B/ttbik"
fi
exec bash "$B/ttbik/hosting/oracle/run.sh" install
