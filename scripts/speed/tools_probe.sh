#!/usr/bin/env bash
# Speed round 2026-12-16: every free tool page through the gate (status, seconds) and the 4 AI tools once each (status, seconds, first words of the answer).
G=https://ttbik-gate.jonsnowx1r.workers.dev
for t in $(ls src/app/free-tools | grep -v -E '\.(tsx|ts)$'); do
  for pre in "" "/en"; do
    r=$(curl -s -o /tmp/p.html -m 40 -w '%{http_code}:%{time_starttransfer}' "$G$pre/free-tools/$t" || echo "000:40")
    err=$(grep -o -E 'Application error|خطأ غير متوقع|This page could not be found|NEXT_NOT_FOUND' /tmp/p.html | head -1)
    echo "PAGE $pre/free-tools/$t $r ${err}"
  done
done
post() { local path="$1" body="$2"; local t0=$(date +%s.%N); local code; code=$(curl -s -o /tmp/a.json -m 90 -w '%{http_code}' -H 'content-type: application/json' -X POST --data "$body" "$G$path" || echo 000); echo "AI $path HTTP $code $(echo "$(date +%s.%N) - $t0" | bc | cut -c1-5)s $(head -c 220 /tmp/a.json | tr '\n' ' ')"; }
post /api/free-tools/business-name '{"description":"متجر قهوة مختصة في دمشق"}'
post /api/free-tools/text-analyzer "{\"mode\":\"$(grep -o -m1 -E '^  [a-z_]+: \{' src/app/api/free-tools/text-analyzer/route.ts | tr -d ' :{')\",\"input\":\"هذا المنتج رائع جدا وسأشتريه مرة أخرى\"}"
post /api/free-tools/writing-assistant "{\"mode\":\"$(grep -o -m1 -E '^  [a-z_]+: \{' src/app/api/free-tools/writing-assistant/route.ts | tr -d ' :{')\",\"input\":\"اكتب إعلانا قصيرا عن تطبيق تعلم البرمجة\"}"
post /api/free-tools/cv-summary '{"summary":"مطور ويب لدي خبرة خمس سنوات في React وNode","jobTitle":"مطور واجهات"}'
