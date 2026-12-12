#!/usr/bin/env bash
# Open a public-key bundle made by export.sh. Run it where the owner's PRIVATE key is (never on the server):
#   bash decrypt.sh ttbik-migration-XXXX.tar.gz.enc owner_private.pem  [out_dir]
# For a passphrase bundle use:  openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -in FILE -out bundle.tar.gz
set -euo pipefail
IN="$1"; PRIV="$2"; OUT="${3:-./bundle}"
mkdir -p "$OUT"
python3 - "$IN" "$OUT/.w" "$OUT/.d" <<'PY'
import sys,struct
b=open(sys.argv[1],'rb').read(); n=struct.unpack('>I',b[:4])[0]
open(sys.argv[2],'wb').write(b[4:4+n]); open(sys.argv[3],'wb').write(b[4+n:])
PY
openssl pkeyutl -decrypt -inkey "$PRIV" -pkeyopt rsa_padding_mode:oaep -in "$OUT/.w" -out "$OUT/.k"
openssl enc -d -aes-256-cbc -pbkdf2 -iter 100000 -in "$OUT/.d" -pass file:"$OUT/.k" | tar xz -C "$OUT"
rm -f "$OUT/.w" "$OUT/.d" "$OUT/.k"; echo "opened into $OUT"
