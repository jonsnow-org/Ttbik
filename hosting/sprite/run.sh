#!/usr/bin/env bash
# Nova's computer hub on a Sprite (Fly.io): 8 vCPU / 16 GB, isolated from Athar and from every secret. Started as two Sprite services:
#   hub : run.sh hub   -> computer_studio_app.py on 127.0.0.1:7880 (shell box, browser, desktop)
#   gate: run.sh gate  -> hosting/hf-space/mux.py on 8080, the Sprite URL's port; every path needs the derived bearer (HOST_TOKEN_COMPUTER)
# ~/hub/.env (chmod 600) holds HOST_TOKEN_COMPUTER only; it comes from a one-time setup code redeemed at /api/model-host/bootstrap, never from a repository.
set -u
H="$HOME/hub"; R="$H/ttbik"
[ -f "$H/.env" ] && { set -a; . "$H/.env"; set +a; }
export PATH="$H/venv/bin:$PATH" PYTHONUNBUFFERED=1
case "${1:-}" in
  hub)
    # update the code on every start (public repository, no credentials)
    # the service runs as root while the checkout belongs to the sprite user: git refuses such a repository («dubious ownership») and, with -q, said nothing, so the hub kept the code of 2026-12-10 for days
    # (live 2026-12-13: the desktop fixes never arrived). safe.directory=* is allowed here: the checkout is this machine's own and the remote is the public repository.
    if git -c safe.directory='*' -C "$R" fetch -q --depth 1 origin claude/free-services-marketplace-h6rwk2 && git -c safe.directory='*' -C "$R" reset -q --hard FETCH_HEAD; then
      echo "hub code updated to $(git -c safe.directory='*' -C "$R" rev-parse --short HEAD)"
    else
      echo "WARNING: hub code NOT updated (fetch or reset failed); running $(git -c safe.directory='*' -C "$R" rev-parse --short HEAD 2>/dev/null || echo unknown)"
    fi
    # the hub must never see the bearer that guards it
    unset HOST_TOKEN_COMPUTER
    export PORT=7880 BOX_STORE="$H/box" BROWSER_STORE="$H/browser"
    cd "$R/ai-system/modelscope-media" && exec python computer_studio_app.py ;;
  gate)
    : "${HOST_TOKEN_COMPUTER:?missing HOST_TOKEN_COMPUTER in ~/hub/.env}"
    export MUX_DEFAULT_PORT=7880 MUX_GUARD_DEFAULT_TOKEN="$HOST_TOKEN_COMPUTER" PORT=8080
    cd "$R/hosting/hf-space" && exec python -c "import uvicorn, mux; uvicorn.run(mux.app, host='0.0.0.0', port=8080)" ;;
  *) echo "usage: run.sh hub|gate" ;;
esac
