#!/usr/bin/env bash
# Export everything that exists ONLY on this Oracle server into one encrypted bundle, before the boot disk is deleted
# and recreated at 100 GB (owner's order, 2026-12-12; plan: docs/ORACLE_REBUILD_100GB.md).
#
#   Run as root, by the OWNER (the bundle contains the wallet keys: no assistant reads, prints or moves it).
#   Two ways to lock the bundle (the assistant never holds the key to either):
#    a) PUBLIC KEY (automatic, no secret needed on the server): MIG_PUBKEY=/path/owner_pub.pem  (default: deploy/oracle/migrate/owner_pub.pem).
#       Only the owner's PRIVATE key (kept off the server) opens it:  bash decrypt.sh bundle.enc private.pem
#    b) PASSPHRASE: MIG_PASS='<long passphrase>' bash export.sh ...
#   bash export.sh [--final] [--par '<write URL>'] [--telegram]
#
#   --final     stops the two containers that write data (athar-web, zenobia-ledger) for the copy, then starts them again.
#               Use it for the LAST export, right before the shutdown; the first export can be done live.
#   --par URL   uploads the encrypted bundle with a single curl PUT to an Oracle Object Storage pre-authenticated request
#               (bucket outside the boot volume, so it survives the deletion). The URL is a secret: pass it, never commit it.
#   --telegram  also sends the encrypted bundle to the owner's bot chat in 45 MB pieces (uses BOT_TOKEN/OWNER_ID from backup.env).
# The passphrase is read from MIG_PASS only (or MIG_PASS_FILE) and never printed. Without it the script refuses to run.
# Test hook: ROOT=/some/dir runs against a copy of the tree (docker steps are skipped when docker is missing).
set -uo pipefail
ROOT="${ROOT:-}"
OUT="${OUT:-$ROOT/root/ttbik-migration}"
FINAL=0; PAR=""; TG=0
while [ $# -gt 0 ]; do case "$1" in --final) FINAL=1;; --par) PAR="${2:-}"; shift;; --telegram) TG=1;; esac; shift; done
PUB="${MIG_PUBKEY:-$ROOT/opt/ttbik/deploy/oracle/migrate/owner_pub.pem}"
if [ -z "${MIG_PASS:-}" ] && [ -n "${MIG_PASS_FILE:-}" ] && [ -r "$MIG_PASS_FILE" ]; then MIG_PASS=$(cat "$MIG_PASS_FILE"); fi
MODE=""
if [ -n "${MIG_PASS:-}" ]; then
  [ "${#MIG_PASS}" -ge 12 ] || { echo "passphrase too short (use 12+ characters)"; exit 2; }
  export MIG_PASS; MODE=pass
elif [ -s "$PUB" ] && grep -q "BEGIN PUBLIC KEY" "$PUB"; then MODE=pub
else echo "no way to lock the bundle: put the owner's public key at deploy/oracle/migrate/owner_pub.pem or set MIG_PASS"; exit 2; fi
command -v openssl >/dev/null || { echo "openssl missing"; exit 2; }

STAMP=$(date -u +%Y%m%dT%H%M%SZ)
W="$OUT/work-$STAMP"; mkdir -p "$W/files" "$W/volumes"; chmod 700 "$OUT" "$W"
MAN="$W/MANIFEST.txt"; : > "$MAN"
note() { echo "$*" | tee -a "$MAN" >/dev/null; }
HAVE_DOCKER=0; command -v docker >/dev/null 2>&1 && [ -z "$ROOT" ] && HAVE_DOCKER=1

STOPPED=""
if [ "$FINAL" = 1 ] && [ "$HAVE_DOCKER" = 1 ]; then
  for c in athar-web zenobia-ledger; do docker ps -q -f "name=^$c$" | grep -q . && { docker stop "$c" >/dev/null 2>&1 && STOPPED="$STOPPED $c"; }; done
  note "final: stopped for the copy:${STOPPED:- none}"
fi
restart() { for c in $STOPPED; do docker start "$c" >/dev/null 2>&1; done; }
trap restart EXIT

# 1) plain directories and files (paths are the same on the new server)
add() { # add <abs path> : copy with permissions/owners, record size
  local p="$ROOT$1"
  if [ -e "$p" ]; then
    mkdir -p "$W/files$(dirname "$1")"; cp -a "$p" "$W/files$1" 2>/dev/null
    note "file  $1  $(du -sb "$p" 2>/dev/null | cut -f1) bytes"
  else note "absent $1"; fi
}
add /var/lib/ttbik                      # Athar data + keys (secrets dir included on purpose), flags, admin path
add /var/lib/zenobia                    # Zenobia ledger wallet (root-only 700)
add /var/backups/ttbik                  # DB dump, repo bundle, athar-data.tgz, full code copy
add /opt/ttbik/deploy/oracle/.env
add /opt/ttbik/deploy/oracle/media.env
add /opt/ttbik/deploy/oracle/backup.env
add /opt/ttbik/deploy/oracle/profiles
add /etc/fstab
for f in "$ROOT"/etc/systemd/system/*ttbik* "$ROOT"/etc/systemd/system/*sham* "$ROOT"/etc/systemd/system/*athar*; do [ -e "$f" ] && add "${f#$ROOT}"; done
# 2) schedules and firewall (text only)
mkdir -p "$W/files/_state"
for u in root ocarun ubuntu; do
  if [ -z "$ROOT" ]; then crontab -u "$u" -l > "$W/files/_state/crontab-$u.txt" 2>/dev/null && note "crontab $u: $(wc -l < "$W/files/_state/crontab-$u.txt") lines"; fi
done
[ -z "$ROOT" ] && { iptables-save > "$W/files/_state/iptables.rules" 2>/dev/null && note "iptables rules saved"; ip -4 addr show 2>/dev/null | grep -c inet | sed 's/^/ipv4 addresses: /' >> "$MAN"; }
# 3) docker volumes (certificates, Qalam state): tar each one through a throw-away container
if [ "$HAVE_DOCKER" = 1 ]; then
  for v in $(docker volume ls -q 2>/dev/null); do
    case "$v" in *caddy_data*|*caddy_config*|*qalam_state*|*qalam*)
      docker run --rm -v "$v:/v:ro" -v "$W/volumes:/o" alpine:3 sh -c "tar czf /o/$v.tgz -C /v . 2>/dev/null" && note "volume $v $(stat -c %s "$W/volumes/$v.tgz") bytes";;
    esac
  done
  docker ps -a --format '{{.Names}}|{{.Image}}' > "$W/files/_state/containers.txt" 2>/dev/null
fi
# 4) the Sham Pro model host: only the small, non-reproducible bits (the venv and the weights cache are re-created by run.sh install)
M="$ROOT/home/ocarun/models"
if [ -d "$M" ]; then
  find "$M" -maxdepth 3 \( -name '*.json' -o -name '*.env' -o -name '*.txt' -o -name '*.sh' \) -size -200k -not -path '*/venv/*' -not -path '*/.cache/*' -not -path '*/node_modules/*' 2>/dev/null \
    | while read -r f; do mkdir -p "$W/files$(dirname "${f#$ROOT}")"; cp -a "$f" "$W/files${f#$ROOT}" 2>/dev/null; done
  note "models: configs only; sizes: $(du -sb "$M" 2>/dev/null | cut -f1) bytes on disk (re-installed, not copied)"
fi

# 5) pack + encrypt (AES-256-CBC, PBKDF2 600k, random salt) + checksum
TAR="$OUT/ttbik-migration-$STAMP.tar.gz"
tar czf "$TAR" -C "$W" . || { echo "pack failed"; exit 1; }
ENC="$TAR.enc"
if [ "$MODE" = pass ]; then
  openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -in "$TAR" -out "$ENC" -pass env:MIG_PASS || { echo "encryption failed"; rm -f "$ENC"; exit 1; }
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -in "$ENC" -pass env:MIG_PASS | tar tz >/dev/null 2>&1 || { echo "VERIFY FAILED: the bundle does not open"; exit 1; }
else
  # hybrid: random 32-byte key encrypts the data, the owner's RSA public key encrypts that key. File = 4-byte length | wrapped key | AES data.
  K=$(mktemp); openssl rand -out "$K" 32
  openssl pkeyutl -encrypt -pubin -inkey "$PUB" -pkeyopt rsa_padding_mode:oaep -in "$K" -out "$K.w" || { echo "key wrap failed"; shred -u "$K" 2>/dev/null; exit 1; }
  openssl enc -aes-256-cbc -pbkdf2 -iter 100000 -salt -in "$TAR" -out "$ENC.data" -pass file:"$K" || { echo "encryption failed"; shred -u "$K" "$K.w" 2>/dev/null; exit 1; }
  python3 - "$K.w" "$ENC.data" "$ENC" <<'PY'
import sys,struct
w=open(sys.argv[1],'rb').read(); d=open(sys.argv[2],'rb').read()
open(sys.argv[3],'wb').write(struct.pack('>I',len(w))+w+d)
PY
  shred -u "$K" "$K.w" "$ENC.data" 2>/dev/null || rm -f "$K" "$K.w" "$ENC.data"
  [ -s "$ENC" ] || { echo "VERIFY FAILED: empty bundle"; exit 1; }
fi
( cd "$OUT" && sha256sum "$(basename "$ENC")" > "$(basename "$ENC").sha256" )
shred -u "$TAR" 2>/dev/null || rm -f "$TAR"
rm -rf "$W/files" "$W/volumes"   # the manifest stays (names and sizes only)
echo "bundle:   $ENC"
echo "size:     $(stat -c %s "$ENC") bytes"
echo "sha256:   $(cut -d' ' -f1 "$ENC.sha256")"
echo "manifest: $MAN"

# 6) off-box copies
if [ -n "$PAR" ]; then
  if curl -fsS -m 600 -X PUT --upload-file "$ENC" "$PAR" >/dev/null 2>&1; then echo "uploaded to the object-storage bucket: OK"; else echo "UPLOAD FAILED (check the pre-authenticated URL, it needs write permission)"; fi
fi
if [ "$TG" = 1 ]; then
  . "$ROOT/opt/ttbik/deploy/oracle/backup.env" 2>/dev/null
  if [ -n "${BOT_TOKEN:-}" ] && [ -n "${OWNER_ID:-}" ]; then
    split -b 45M -d "$ENC" "$ENC.part."
    for p in "$ENC".part.*; do curl -s -m 300 "https://api.telegram.org/bot${BOT_TOKEN}/sendDocument" -F "chat_id=$OWNER_ID" -F "document=@$p" -F "caption=Oracle migration bundle $(basename "$p") (encrypted)" >/dev/null && echo "sent $(basename "$p")"; done
    rm -f "$ENC".part.*
  else echo "telegram: BOT_TOKEN/OWNER_ID missing in backup.env, skipped"; fi
fi
echo "NOTE: the manifest below lists names and sizes only."; cat "$MAN"
