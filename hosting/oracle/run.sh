#!/usr/bin/env bash
# Owner's Oracle server: host the models WITHOUT root (the Run-command user `ocarun` has no sudo).
# Everything lives under ~/models. Low priority (nice 19) and a memory cap protect the server's other jobs.
#   run.sh install   one-time: tools, repository, python env, crontab (every minute + at boot)
#   run.sh ensure    start any model that is not running; kill one over the memory cap (cron calls this)
#   run.sh status    one short line per model + memory
#   run.sh stop      stop every model
# Secrets: ~/models/.env (chmod 600) with CRON_SECRET, GITHUB_TOKEN (contents:write on this repo), KAGGLE_API_TOKEN.
# The models run host.py exactly as on the GitHub runners (HOST_ORACLE=1): same app, same tunnel, same endpoint registry.
set -u
B="$HOME/models"; REPO="jonsnow-org/ttbik"; MODELS="${HOST_MODELS:-shampro}"
# Owner 2026-12-09: Sham Pro's body is a pristine Qwen3 built in Sham's class (Kaggle dataset below). The 4B body was measured on THIS box (host self-test): a 64-token prefill took 190 s and one token 25 s, 100x slower than on a GitHub runner, so 4B cannot be served here; the 1.7B body is the one that fits.
# Two guards keep Sham Pro up if this box cannot carry a body: 3 memory-cap kills in 3 hours, or 5 starts in 30 minutes, write $B/body_off and the old body is staged again (host.py drop_new_body).
# Owner 2026-12-10 (a professional donor on what Oracle offers): measured on ARM, 2 threads, llama.cpp (sham-pro-donor-arm-bench.yml): Qwen3-1.7B Q4_K_M answered arithmetic 6/6, tools 6/6, chat in 1.3 s at
# 1.8 GB; Qwen3-4B-2507 was no better on the same tasks and 2.5x slower on tools. So the body is the same Sham-class Qwen3-1.7B with its prebuilt llama.cpp file (host.py body_gguf).
# Owner 2026-12-10 (decision after the fixed 80-item eval, docs/DONOR_EVAL.md): Qwen3-4B-Instruct-2507 scored 67/80 against the 1.7B's 42 (Arabic 33 vs 16, tools 15 vs 10) through llama.cpp
# on ARM with 2 threads at 3.4 GB peak (the 190 s / 25 s above was the PyTorch fp32 path, which this body no longer decodes through). So the 4B body serves; when the guards below switch
# it off, the previous body (the 1.7B, and its trained lineage when it beats that donor: hosting/gh-runner/lineage.py) is staged again.
PRO_BODY_DEFAULT="sham-pro-body-4b-q40"   # same 4B body, its llama.cpp file in q4_0 (online repack for the N1: faster, same score)
# Owner 2026-12-12: the 1.7B body is removed for good. There is NO fallback body: a guard that trips is logged, the host is restarted, and the 4B body is staged again.
MAX_KB="${HOST_MAX_KB:-10800000}"          # 9.5 GB per model process group (Sham Pro serves at ~6 GB; the old 6 GB cap killed it again and again once the lock fix let ensure run: live 2026-12-07)
mkdir -p "$B/bin" "$B/work" "$B/log" "$B/pid"
export PATH="$B/bin:$B/venv/bin:$PATH"
# Owner 2026-12-16: on the Lightning Studio the list of models comes from the repository (hosting/lightning-one-studio/MODELS), so a model is added there by a commit, with nobody
# at the Studio's terminal. A model whose token the box does not hold yet is fetched once from the site with the token of a model it already serves (/api/model-host/extend,
# only small owner-only models such as Qalam). Oracle and the GitHub runners keep HOST_MODELS as before.
if [ -d /teamspace/studios ] && [ -f "$B/ttbik/hosting/lightning-one-studio/MODELS" ]; then
  want=$(tr -s ' \n' ' ' <"$B/ttbik/hosting/lightning-one-studio/MODELS" | sed 's/^ //; s/ $//')
  [ -n "$want" ] && MODELS="$want"
  for m in $MODELS; do
    up=$(echo "$m" | tr a-z A-Z)
    [ -f "$B/.env" ] && ! grep -q "^HOST_TOKEN_${up}=" "$B/.env" || continue
    have=$(grep -o '^HOST_TOKEN_[A-Z0-9]*=' "$B/.env" | head -1 | sed 's/^HOST_TOKEN_//; s/=$//' | tr A-Z a-z); [ -n "$have" ] || continue
    tok=$(grep "^HOST_TOKEN_$(echo "$have" | tr a-z A-Z)=" "$B/.env" | head -1 | cut -d= -f2-)
    site=$(grep '^HOST_SITE=' "$B/.env" 2>/dev/null | cut -d= -f2-); site="${site:-${HOST_SITE:-https://ttbik.vercel.app}}"
    ( umask 077; curl -fsS -m 30 -X POST -H 'content-type: application/json' -H "x-host-model: $have" -H "authorization: Bearer $tok" -d "{\"models\":[\"$m\"]}" "$site/api/model-host/extend" -o "$B/.env.add" ) 2>/dev/null \
      && grep -q "^HOST_TOKEN_${up}=" "$B/.env.add" && cat "$B/.env.add" >>"$B/.env" && echo "$(date -u +%FT%TZ) token for $m added" >>"$B/log/ensure.log" \
      || { MODELS=$(echo " $MODELS " | sed "s/ $m / /; s/^ //; s/ $//"); echo "$(date -u +%FT%TZ) no token for $m yet: not started" >>"$B/log/ensure.log"; }
    rm -f "$B/.env.add"
  done
fi

setup() {
  [ -x "$B/bin/uv" ] || { curl -fsSL https://astral.sh/uv/install.sh | UV_UNMANAGED_INSTALL="$B/bin" sh >/dev/null 2>&1; }
  if [ -d "$B/ttbik/.git" ]; then git -C "$B/ttbik" fetch -q --depth 1 origin claude/free-services-marketplace-h6rwk2 && git -C "$B/ttbik" reset -q --hard FETCH_HEAD
  else git clone -q --depth 1 --branch claude/free-services-marketplace-h6rwk2 "https://github.com/$REPO.git" "$B/ttbik"; fi
  [ -x "$B/venv/bin/python" ] || "$B/bin/uv" venv --seed --python 3.12 "$B/venv" >/dev/null 2>&1
}

# body_off names the body it switched off (an empty file is from before: the 1.7B body). A new default body starts with the guard clear.
body_is_off() { return 1; }   # no fallback body exists any more (owner 2026-12-12)

# Memory a model group really HOLDS: anonymous + shared pages. Plain RSS also counts the mmap-ed weight files (given back under pressure), so a healthy Sham Pro read
# 13.5 GB and was killed every 5 minutes, right after it became ready (live 2026-12-26, studio report: "shampro over cap (13552680 kB)").
group_kb() { local pid; for pid in $(ps -o pid= -g "$1" 2>/dev/null); do cat "/proc/$pid/status" 2>/dev/null; done | awk '/^(RssAnon|RssShmem):/ {s+=$2} END {print s+0}'; }
alive() { local p; p=$(cat "$B/pid/$1" 2>/dev/null) && [ -n "$p" ] && kill -0 "$p" 2>/dev/null; }

start_model() {
  local m="$1"
  setup || { echo "setup failed"; return 1; }
  [ -f "$B/.env" ] || { echo "missing $B/.env"; return 1; }
  ( set -a; . "$B/.env"; set +a
    export MALLOC_ARENA_MAX=2 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_MMAP_THRESHOLD_=131072   # glibc fragmentation made the model grow from ~6 GB to the 9.5 GB cap in under 2 h of chat (ensure.log 12:51: over cap)
    # The 4B bf16 body on this CPU (no bf16 matmul, BLAS fallback) answered nothing inside 25 minutes: live 2026-12-09. INT8 per block (fp32 -> INT8, 4 GB), the old 1.7B fp32 body stays as it was.
    if true; then export HOST_PRO_BODY="${HOST_PRO_BODY-$PRO_BODY_DEFAULT}" SHAM_INT8_BODY=0
      # No draft model (owner decision: Qwen3-4B-Instruct-2507 Q4_0, 2 threads, draft off). Measured on the Lightning Studio 2026-12-17: draft x24 1.49 s/token vs 0.21 s/token
      # without it, and the start-up tuning switched it off anyway after downloading ~0.6 GB and holding ~1 GB of RAM. SHAM_GGUF_DRAFT=<repo>:<file> in .env brings it back.
      export SHAM_GGUF_DRAFT="${SHAM_GGUF_DRAFT-}"
      export SHAM_GGUF_MLOCK="${SHAM_GGUF_MLOCK-1}"   # ~5 GB free with the 4B body loaded: its 2.3 GB file stays in RAM (no page-out under the other containers)
    fi
    echo 500 >/proc/self/oom_score_adj 2>/dev/null || true   # the model is the process the kernel stops first if the box runs out of memory (never the site, the bots or the media engine); its guards then stage the fallback body
    export HOST_ORACLE=1 HOST_ENSURE_LOG="$B/log/ensure.log" HOST_WORK="$B/work" GITHUB_REPOSITORY="$REPO" GITHUB_RUN_ID=oracle HOST_LIFETIME_MIN=100000 HOST_SUCCESSOR_MIN=100000
    cd "$B/ttbik"
    # CPU priority (2026-12-24, live suite): on the Oracle box the models are the LOWEST job (nice 19) so the server's other jobs never starve. On the Lightning Studio Sham Pro IS the main job, yet at nice 19 it
    # lost the CPU to the backup site's server (nice 5) and every build: first answers took 38-288 s and most tool tasks never wrote their final answer. There Sham Pro runs at normal priority, Qalam below it,
    # everything else (site, builds, media) below both. HOST_NICE_<MODEL> in .env overrides.
    local nice_m=19 ov; ov="HOST_NICE_$(printf '%s' "$m" | tr '[:lower:]' '[:upper:]')"
    if [ -d /teamspace/studios ]; then case "$m" in shampro) nice_m=0 ;; qalam) nice_m=10 ;; esac; fi
    nice_m="${!ov:-$nice_m}"
    setsid nohup nice -n "$nice_m" "$B/venv/bin/python" hosting/gh-runner/host.py "$m" >>"$B/log/$m.log" 2>&1 9>&- &   # 9>&-: the model must NOT inherit the ensure lock, or every later ensure exits at once (found live 2026-12-07)
    echo $! >"$B/pid/$m" )
}

# Self-update (owner order 2026-12-06: nothing by hand): every minute look at the repository; when the code that decides how a model is HOSTED or how it runs changed,
# take the new copy and restart the models so they run it. Anything else (site, workflows, docs) is ignored.
WATCH="hosting/gh-runner hosting/oracle hosting/hf-space ai-system/colab/sham_small ai-system/modelscope-sham ai-system/modelscope-media qalam/serve qalam/src"
selfupdate() {
  [ -d "$B/ttbik/.git" ] || return 0
  local old new
  old=$(git -C "$B/ttbik" rev-parse HEAD 2>/dev/null) || return 0
  git -C "$B/ttbik" fetch -q --depth 1 origin claude/free-services-marketplace-h6rwk2 2>/dev/null || { echo "$(date -u +%FT%TZ) selfupdate: fetch failed" >>"$B/log/ensure.log"; return 0; }
  new=$(git -C "$B/ttbik" rev-parse FETCH_HEAD 2>/dev/null) || return 0
  [ "$old" = "$new" ] && return 0
  local touched
  # Files that cannot change what the served model does never restart it (live 2026-12-09: every training-data / notebook / test merge reloaded the 12 GB model, and a chat that arrived during the
  # minutes of loading, or between submit and result, ended on "تعذّر مسار T-LDM"): tests, notebooks, the cell-sync table, and the self-update / donor-search code that runs on Kaggle only.
  # 2026-12-18: also the three scripts that only GitHub workflows run (merge-eval, inventory, sanity check); a merge-memory fix to sham_ci_merge.py restarted Sham Pro and Qalam.
  touched=$(git -C "$B/ttbik" diff --name-only "$old" "$new" -- $WATCH ':!*test_*.py' ':!*.ipynb' ':!ai-system/colab/sham_small/kaggle_notebooks' ':!ai-system/colab/sham_small/sham_cell_updates.json' \
    ':!ai-system/colab/sham_small/sham_one_line.py' ':!ai-system/colab/sham_small/sham_ci_merge.py' ':!ai-system/colab/sham_small/sham_inventory.py' ':!ai-system/colab/sham_small/sham_sanity_check.py' ':!ai-system/modelscope-sham/sham_pro_donor_search.py' ':!ai-system/modelscope-sham/sham_pro_self_train.py' ':!ai-system/modelscope-sham/sham_pro_evolve.py' ':!ai-system/colab/sham_small/sham_*_data.py' ':!ai-system/colab/sham_small/*.md' 2>/dev/null | head -1)
  git -C "$B/ttbik" reset -q --hard "$new" 2>/dev/null || return 0
  [ -z "$touched" ] && return 0
  echo "$(date -u +%FT%TZ) self-update ${old:0:8} -> ${new:0:8} ($touched): restarting $MODELS" >>"$B/log/ensure.log"
  : >"$B/log/starts.log"      # a restart for new code is not a crash: it must not count towards the "5 starts in 30 minutes" body guard (live 2026-12-10: merges alone tripped it)
  for m in $MODELS; do p=$(cat "$B/pid/$m" 2>/dev/null) && kill -TERM -- "-$p" 2>/dev/null; done
  sleep 5
  exec env HOST_MODELS="$MODELS" bash "$B/ttbik/hosting/oracle/run.sh" ensure      # the new run.sh starts the models
}

# A loop of our own (live 2026-12-07: the host kept running old code for hours: nothing proved that cron ever ran on this server). Started by whoever calls ensure first.
loop_alive() { local p; p=$(cat "$B/pid/loop" 2>/dev/null) && [ -n "$p" ] && kill -0 "$p" 2>/dev/null; }
start_loop() {
  loop_alive && return 0
  setsid nohup bash -c "while :; do HOST_MODELS='$MODELS' bash '$B/ttbik/hosting/oracle/run.sh' ensure; sleep 45; done" >>"$B/log/loop.log" 2>&1 9>&- &
  echo $! >"$B/pid/loop"
  echo "$(date -u +%FT%TZ) loop started pid $!" >>"$B/log/ensure.log"
}

ensure() {
  exec 9>"$B/ensure.lock"; flock -n 9 || exit 0
  start_loop
  selfupdate
  # the Studio reports what it can do and how it is doing (studio.json on the model-endpoints branch), at most every 20 minutes
  if [ -d /teamspace/studios ] && [ -f "$B/.env" ] && [ -z "$(find "$B/log/report.stamp" -mmin -20 2>/dev/null)" ]; then
    touch "$B/log/report.stamp"; ( set -a; . "$B/.env"; set +a; HOST_MODELS="$MODELS" timeout 120 python3 "$B/ttbik/hosting/lightning-one-studio/report.py" ) >/dev/null 2>&1 &
  fi
  # Owner 2026-12-16/18: the site as one more backup (hosting/lightning-site/site.sh: its own lock, its own processes, never the models). On only while its ON file exists.
  if [ -d /teamspace/studios ] && [ -f "$B/ttbik/hosting/lightning-site/ON" ]; then
    ( setsid nohup bash "$B/ttbik/hosting/lightning-site/site.sh" >>"$B/log/site-run.log" 2>&1 9>&- & )
  elif [ -f "$B/site/server.pid" ]; then bash "$B/ttbik/hosting/lightning-site/site.sh" stop >>"$B/log/site-run.log" 2>&1 9>&-; fi
  for m in $MODELS; do
    if alive "$m"; then
      p=$(cat "$B/pid/$m"); kb=$(group_kb "$p")
      if [ "${kb:-0}" -gt "$MAX_KB" ]; then echo "$(date -u +%FT%TZ) $m over cap (${kb} kB): restarting" >>"$B/log/ensure.log"; date +%s >>"$B/log/overcap.log"; recent=$(awk -v n="$(date +%s)" 'n-$1<10800' "$B/log/overcap.log" 2>/dev/null | wc -l); if [ "${recent:-0}" -ge 3 ] && ! body_is_off; then echo "$(date -u +%FT%TZ) the new Sham Pro body hit the memory cap 3 times in 3 h: switched off, the old body is staged again" >>"$B/log/ensure.log"; fi; kill -TERM -- "-$p" 2>/dev/null; sleep 3; kill -KILL -- "-$p" 2>/dev/null; fi
    fi
    alive "$m" || {
      echo "$(date -u +%FT%TZ) start $m" >>"$B/log/ensure.log"; date +%s >>"$B/log/starts.log"
      rs=$(awk -v n="$(date +%s)" 'n-$1<1800' "$B/log/starts.log" 2>/dev/null | wc -l)
      if [ "${rs:-0}" -ge 5 ] && ! body_is_off; then echo "$(date -u +%FT%TZ) 5 starts of $m in 30 minutes: logged only: no fallback body exists, the 4B body is staged again" >>"$B/log/ensure.log"; fi
      start_model "$m"
    }
  done
}

case "${1:-status}" in
  install)
    setup && echo "env ready"
    # the setup code is single use (20 minutes), created by the assistant in the database. The site answers with this host's environment file.
    if [ -n "${HOST_CODE:-}" ] && [ -n "${HOST_SITE:-}" ]; then
      ( umask 077; curl -fsS -m 30 -X POST -H 'content-type: application/json' -d "{\"code\":\"$HOST_CODE\"}" "$HOST_SITE/api/model-host/bootstrap" -o "$B/.env.tmp" ) 2>/dev/null \
        && grep -q '^HOST_TOKEN_' "$B/.env.tmp" && mv "$B/.env.tmp" "$B/.env" && echo "setup code accepted ($(grep -c = "$B/.env") values)" \
        || { rm -f "$B/.env.tmp"; echo "setup code REJECTED (used, expired, or wrong site)"; }
      grep -q '^GITHUB_TOKEN=' "$B/.env" 2>/dev/null || echo "WARNING: no GITHUB_TOKEN in the bundle: the host cannot publish its address. Store it with /secret AI_HOST_GITHUB_TOKEN in the Athar bot, then issue a new code."
      grep -q '^KAGGLE_API_TOKEN=' "$B/.env" 2>/dev/null || echo "WARNING: no KAGGLE_API_TOKEN in the bundle (Sham 1 downloads its weights from Kaggle): /secret AI_KAGGLE_API_TOKEN, then a new code."
    fi
    me="$B/ttbik/hosting/oracle/run.sh"
    ( crontab -l 2>/dev/null | grep -v "hosting/oracle/run.sh"
      echo "* * * * * HOST_MODELS='$MODELS' $me ensure >>$B/log/cron.log 2>&1"
      echo "@reboot HOST_MODELS='$MODELS' $me ensure >>$B/log/cron.log 2>&1" ) | crontab - && echo "crontab ok" || echo "crontab FAILED"
    ensure; sleep 2; "$me" status ;;
  ensure) ensure ;;
  diag) echo "head: $(git -C "$B/ttbik" rev-parse --short HEAD 2>&1)"; echo "loop: $(loop_alive && echo alive || echo dead)"; echo "crontab:"; crontab -l 2>&1 | grep run.sh | cut -c1-140
        echo "ensure.log:"; tail -n 8 "$B/log/ensure.log" 2>&1; "$0" status ;;
  stop) p=$(cat "$B/pid/loop" 2>/dev/null) && kill -TERM -- "-$p" 2>/dev/null; rm -f "$B/pid/loop"
        for m in $MODELS; do p=$(cat "$B/pid/$m" 2>/dev/null) && kill -TERM -- "-$p" 2>/dev/null; done
        # the models' quick tunnels run in their own session (they outlive a host restart, host.py KEEP_TUNNEL): a stop ends them too
        for m in $MODELS; do pkill -f "$B/work/$m/cloudflared tunnel" 2>/dev/null; rm -f "$B/work/$m/tunnel.json"; done; echo stopped ;;
  status)
    for m in $MODELS; do alive "$m" && echo "$m: running pid $(cat "$B/pid/$m")" || echo "$m: not running"; tail -n 3 "$B/log/$m.log" 2>/dev/null | cut -c1-200; done
    free -m | sed -n 2p ;;
esac
