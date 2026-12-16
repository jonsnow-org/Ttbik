#!/usr/bin/env bash
# Speed round 2026-12-16: time-to-first-byte of the pages and Mini Apps through the gate, Vercel and InstaBox (3 tries each: the first shows a cold start).
G=https://ttbik-gate.jonsnowx1r.workers.dev; V=https://ttbik.vercel.app; I=https://3000-agrhqlwfykdynwfxk7pwiu4d4m.instabox.tech
PATHS="/ /en /free-tools /en/free-tools /ai-tools /coder-app /mini-app /match-app /bot-app /zenobia /fadaa /khatma /prayer-times /prices /news /api/health /api/free-tools"
for p in $([ -n "$QUICK" ] && echo / || echo $PATHS); do
  for base in $G $V $I; do
    line="$(printf '%-14s %-22s' "$(echo $base | sed -E 's#https://([^.-]+).*#\1#')" "$p")"
    for i in 1 2 3; do
      r=$(curl -s -o /dev/null -m 40 -w '%{http_code}:%{time_starttransfer}:%{size_download}' -H 'accept-language: ar' "$base$p" || echo "000:40:0")
      line="$line  $r"
    done
    echo "$line"
  done
done
# which server the gate used
curl -s -m 20 -D - -o /dev/null $G/api/health | grep -i -E 'x-gate|x-vercel|server:' | head
curl -s -m 20 $G/__gate/state | head -c 600; echo
