#!/bin/bash
# Called by oracle-rebuild.yml once sham-web exists. When the restored site answers on the new address, move every link that still
# names the old server (89.168.89.15) to the new one: a pull request for the repository, then the two Cloudflare front doors
# (site-gate and athar-front) are deployed from that same change so visitors reach the new server at once. Contracts, admin and
# collection settings are not touched: only the address text changes.
set -u
cd "$(git rev-parse --show-toplevel)"
T="$OCI_CLI_TENANCY"
ID=$(oci compute instance list -c "$T" --display-name sham-web --lifecycle-state RUNNING --query 'data[0].id' --raw-output 2>/dev/null)
[ -n "$ID" ] && [ "$ID" != "null" ] || { echo "sham-web not running yet"; exit 0; }
NEW=$(oci compute instance list-vnics --instance-id "$ID" --query 'data[0]."public-ip"' --raw-output)
[ -n "$NEW" ] && [ "$NEW" != "null" ] || { echo "no public IP yet"; exit 0; }
OLD=$(python3 -c 'import json;print(json.load(open("deploy/hosting/site.json"))["oracleIp"])')
[ "$OLD" = "$NEW" ] && { echo "links already point to $NEW"; exit 0; }
D=${NEW//./-}; OD=${OLD//./-}
curl -fsS -m 20 -o /dev/null "https://$D.sslip.io/" || { echo "site on $NEW not answering yet (restore still running)"; exit 0; }
BR="claude/oracle-relink-$D"
git ls-remote --exit-code origin "refs/heads/$BR" >/dev/null 2>&1 && { echo "relink branch exists already"; exit 0; }
FILES=$(git grep -lE "$OD|${OLD//./\\.}" -- . ':!docs' || true)
for f in $FILES; do sed -i "s/$OD/$D/g; s/${OLD//./\\.}/$NEW/g" "$f"; done
git -c user.name=sham-rebuild -c user.email=noreply@github.com checkout -q -b "$BR"
git -c user.name=sham-rebuild -c user.email=noreply@github.com commit -qam "Oracle rebuild: links move from $OLD to the new server $NEW"
git push -q origin "$BR"
PR=$(gh pr create --base "$(git remote show origin | sed -n 's/.*HEAD branch: //p')" --head "$BR" \
  --title "Oracle rebuild: links to the new server $NEW" \
  --body "Before: links named the deleted server $OLD. After: they name the rebuilt sham-web at $NEW. Made by oracle-rebuild.yml once the site answered on the new address." 2>&1 | tail -1)
echo "PR: $PR"
if [ -n "${CLOUDFLARE_API_TOKEN:-}" ]; then
  (cd cloudflare/site-gate && npx --yes wrangler@4 deploy --config wrangler.jsonc) || echo "site-gate deploy failed"
  (cd cloudflare/athar-front && npx --yes wrangler@4 deploy --config wrangler.jsonc) || echo "athar-front deploy failed"
fi
if [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_OWNER_CHAT_ID:-}" ]; then
  curl -fsS -m 20 "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/sendMessage" -d chat_id="$TELEGRAM_OWNER_CHAT_ID" \
    --data-urlencode text="عاد خادم الموقع وأثر على العنوان الجديد $NEW. تحديث الروابط: $PR" >/dev/null || true
fi
