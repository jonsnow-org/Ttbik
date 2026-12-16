#!/usr/bin/env bash
# Site round 2026-12-16: every URL in the sitemap answers 200 (Vercel, the address search engines know), and the slowest ones.
V=https://ttbik.vercel.app
curl -s -m 60 $V/sitemap.xml | grep -o '<loc>[^<]*' | sed 's/<loc>//' | sort -u > urls.txt
echo "sitemap urls: $(wc -l < urls.txt)"
: > res.txt
while read -r u; do
  r=$(curl -s -o /dev/null -m 30 -w '%{http_code} %{time_starttransfer}' "$u" || echo "000 30"); echo "$r $u" >> res.txt
done < <(head -400 urls.txt)
echo "status counts:"; awk '{print $1}' res.txt | sort | uniq -c
echo "not 200:"; awk '$1!="200"' res.txt | head -60
echo "slowest:"; sort -k2 -nr res.txt | head -12
