"""Encrypts Sham Pro files (AES-GCM, key derived from CRON_SECRET: the same scheme as the HF ciphertext mirror) and uploads them as assets of the release `sham-pro-enc`.
The Space/host decrypts them with its private ASSET_KEY and they override the mirror's copy. Needs CRON_SECRET and GH_TOKEN. Usage: publish_pro_release.py FILE [FILE ...]"""
import os, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(__file__))
from assetcrypt import derive_key, encrypt_file

key = derive_key(os.environ["CRON_SECRET"], "shampro")
subprocess.run("gh release view sham-pro-enc >/dev/null 2>&1 || gh release create sham-pro-enc --title 'Sham Pro ciphertext' --notes 'AES-GCM ciphertext of Sham Pro head/rows files; only the host (ASSET_KEY) can open them.' --prerelease", shell=True, check=True)
for src in sys.argv[1:]:
    if not os.path.isfile(src):
        print("skip (missing)", src)
        continue
    name = os.path.basename(src)
    out = os.path.join(tempfile.mkdtemp(), name + ".enc")
    encrypt_file(src, out, key, name)
    subprocess.run(["gh", "release", "upload", "sham-pro-enc", out, "--clobber"], check=True)
    print("uploaded ciphertext", name, os.path.getsize(out))
