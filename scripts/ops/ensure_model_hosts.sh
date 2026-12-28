#!/usr/bin/env bash
# Keeps a warm path for every model: when a model's registry heartbeat (model-endpoints/<model>.json) is stale and no host-model run is queued or running, start a runner host.
# Same rule as the `ensure` job in host-model.yml, but started from the restarter tick (every ~15 minutes), because GitHub's own `schedule:` never fires in this repository
# (live 2026-12-15: the media host died at 09:38 and nobody replaced it for 14 hours). Any host counts as the heartbeat: Oracle, the Lightning Studio or a runner.
# env: GH_TOKEN, GITHUB_REPOSITORY
set -u
repo="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY not set}"
ref="${HOST_REF:-claude/free-services-marketplace-h6rwk2}"
# Owner 2026-12-25: GitHub is a backup only; hosting/gh-runner/GH_HOSTING says which models may run on a runner (`off` = none).
ALLOWED=",$(curl -fsS -m 15 "https://raw.githubusercontent.com/$repo/$ref/hosting/gh-runner/GH_HOSTING" 2>/dev/null | head -n1 | tr -d ' \r\n' | tr 'A-Z' 'a-z'),"
case "$ALLOWED" in ",off,"|",none,"|",,") echo "GitHub hosting is off (GH_HOSTING): no runner host is started"; exit 0 ;; esac
for m in sham1 shampro computer; do   # the Nova "media" host is gone (owner 2026-12-25: Nova is deleted; the Shams make media with their own tokens)
  case "$ALLOWED" in *",$m,"*) ;; *) echo "$m: not allowed on GitHub"; continue ;; esac
  t=$(curl -fsS -m 15 "https://raw.githubusercontent.com/$repo/model-endpoints/$m.json" 2>/dev/null | python3 -c "import json,sys,time;d=json.load(sys.stdin);print(int(time.time()-d['t']) if d.get('phase')=='ready' else 99999)" 2>/dev/null || echo 99999)   # a record that is fresh but not ready (a host stuck on its tunnel: InstaBox 2026-12-19, the computer sat on tunnel-retry) is no warm path
  act=0
  for st in queued in_progress; do
    n=$(gh api "repos/$repo/actions/workflows/host-model.yml/runs?status=$st&per_page=50" --jq "[.workflow_runs[]|select(.display_title|contains(\"host-model $m\"))]|length" 2>/dev/null || echo 0)
    act=$((act + n))
  done
  echo "$m heartbeat_age=${t}s active_runs=$act"
  # nothing active and a silent registry, or an active run that has been silent for 25 minutes with fewer than two runs
  if { [ "$act" = 0 ] && [ "$t" -gt 400 ]; } || { [ "$t" -gt 1500 ] && [ "$act" -lt 2 ]; }; then
    gh api -X POST "repos/$repo/actions/workflows/host-model.yml/dispatches" -f ref="$ref" -f "inputs[model]=$m" >/dev/null && echo "$m: host started"
  fi
done
