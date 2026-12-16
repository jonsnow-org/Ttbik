#!/usr/bin/env bash
# Earnings round 2026-12-16: which ad zones the pages and Mini Apps really load (public client config, no secret).
for u in https://ttbik-gate.jonsnowx1r.workers.dev/mini-app https://ttbik-gate.jonsnowx1r.workers.dev/coder-app https://ttbik-gate.jonsnowx1r.workers.dev/ https://ttbik.vercel.app/ https://ttbik-gate.jonsnowx1r.workers.dev/free-tools/qr-generator; do
  curl -s -m 30 "$u" -o page.html
  echo "$u"
  grep -o -E 'libtl\.com/sdk\.js[^>]{0,120}|data-zone[^ ,>]{0,40}|show_[0-9]{6,9}|zone[\\"]*[:=][\\" ]*[0-9]{7,9}|highperformanceformat\.com/[a-z0-9/]{0,60}|effectivegatecpm[^"]{0,80}|profitableratecpm[^"]{0,80}|adsterra[^"]{0,60}|[0-9a-f]{32}/invoke\.js' page.html | sort -u | head -12
done
for f in $(curl -s -m 30 https://ttbik-gate.jonsnowx1r.workers.dev/mini-app | grep -o '/_next/static/chunks/[^"]*\.js' | sort -u | head -40); do
  curl -s -m 20 "https://ttbik-gate.jonsnowx1r.workers.dev$f" | grep -o -E 'libtl\.com/sdk\.js|show_[0-9]{6,9}|"[0-9]{8}"' | sort -u | sed "s#^#$f #" | head -3
done
