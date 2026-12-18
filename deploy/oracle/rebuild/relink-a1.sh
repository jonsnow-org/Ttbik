#!/bin/bash
# Called by .github/workflows/oracle-a1-ready.yml when the relaunched Oracle A1 VM (sham-ai) is healthy.
# Moves every live reference to the deleted server 89.168.89.15 to the new IP, points the gate's PRIMARY_ORIGIN at the new VM,
# and makes a real Oracle host win the Sham Pro record over Lightning (order: Oracle, Lightning, GitHub runner).
# Never touched: src/lib/retiredHosts.ts (+ its test) which must keep naming the dead address, docs/, athar/ (protected, real money),
# deploy/oracle/rebuild/ scripts that describe the old address.
# usage: NEW_IP=a.b.c.d bash relink-a1.sh
set -u
cd "$(git rev-parse --show-toplevel)"
NEW="${NEW_IP:?NEW_IP required}"
[[ "$NEW" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "bad NEW_IP"; exit 1; }
D=${NEW//./-}
OLD=$(python3 -c 'import json;print(json.load(open("deploy/hosting/site.json"))["oracleIp"])')
OD=${OLD//./-}
echo "old=$OLD new=$NEW"
SKIP=(':!docs' ':!athar' ':!src/lib/retiredHosts.ts' ':!src/lib/__tests__/retiredHosts.test.ts' ':!deploy/oracle/rebuild' ':!cloudflare/athar-front' ':!cloudflare/athar-front-worker.js' ':!scripts/promo/projects.json' ':!.github/workflows/oracle-a1-ready.yml')
if [ "$OLD" != "$NEW" ]; then
  FILES=$(git grep -lE "$OD|${OLD//./\\.}" -- . "${SKIP[@]}" || true)
  for f in $FILES; do sed -i "s/$OD/$D/g; s/${OLD//./\\.}/$NEW/g" "$f"; echo "relinked $f"; done
fi
python3 - "$D" <<'PY'
import re, sys
p = "cloudflare/site-gate/wrangler.jsonc"; s = open(p).read(); d = sys.argv[1]
s2 = re.sub(r'"PRIMARY_ORIGIN":\s*"[^"]*"', f'"PRIMARY_ORIGIN": "https://{d}.sslip.io"', s, count=1)
open(p, "w").write(s2); print("gate PRIMARY_ORIGIN ->", f"https://{d}.sslip.io")
PY
python3 - <<'PY'
p = "hosting/gh-runner/host.py"; s = open(p).read()
marker = "# ORACLE-FIRST (oracle-a1-ready)"
if marker not in s:
    anchor = "RUNNER_STANDBY = runner_standby("
    add = (marker + "\n"
           "def oracle_vm_holds(cur: dict, now: float) -> bool:\n"
           "    \"\"\"True while the real Oracle VM (host 'oracle') holds a fresh READY record; Lightning and runners then leave it alone.\"\"\"\n"
           "    try:\n"
           "        return str(cur.get(\"host\")) == \"oracle\" and cur.get(\"phase\") == \"ready\" and now - float(cur.get(\"t\", 0)) < 600\n"
           "    except (TypeError, ValueError):\n"
           "        return False\n\n\n")
    s = s.replace(anchor, add + anchor, 1)
    guard = ("        if HOST_KIND != \"oracle\" and f.exists():   " + marker + "\n"
             "            try:\n"
             "                if oracle_vm_holds(json.loads(f.read_text()), time.time()):\n"
             "                    return\n"
             "            except Exception:  # noqa: BLE001\n"
             "                pass\n")
    tgt = "        f.write_text(json.dumps({\"model\": MODEL, \"url\": url,"
    assert tgt in s
    s = s.replace(tgt, guard + tgt, 1)
    open(p, "w").write(s); print("host.py: Oracle-first guard added")
else:
    print("host.py: Oracle-first guard already present")
PY
python3 -m py_compile hosting/gh-runner/host.py && echo "host.py compiles"
git --no-pager diff --stat
