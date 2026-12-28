"""Read-only: clone every Studio of the account and report what it holds that this repository (all history) does not. Names are printed; the content goes into a tar for encryption."""
import json, os, re, subprocess, sys, tarfile, urllib.request

T, OWNER, MS = os.environ["T"], "novaai2026", "https://www.modelscope.cn"
NAMES = sys.argv[1].split()
repo = os.getcwd()
blobs = set(l.split()[0] for l in subprocess.run(["git", "rev-list", "--all", "--objects"], capture_output=True, text=True).stdout.splitlines())
tar = tarfile.open("/tmp/unique.tar.gz", "w:gz")
seen = set()
for name in NAMES:
    d = f"/tmp/s/{name}"
    r = subprocess.run(["git", "clone", "--quiet", f"https://oauth2:{T}@www.modelscope.cn/studios/{OWNER}/{name}.git", d], env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"}, capture_output=True, text=True)
    if r.returncode:
        print(name, "CLONE FAILED", r.stderr.replace(T, "***")[-160:]); continue
    files = subprocess.run(["git", "-C", d, "ls-files", "-s", "-z"], capture_output=True, text=True).stdout.split("\0")
    uniq, big, total = [], [], 0
    for line in filter(None, files):
        meta, path = line.split("\t", 1)
        sha = meta.split()[1]
        total += 1
        full = os.path.join(d, path)
        size = os.path.getsize(full) if os.path.isfile(full) else 0
        head = open(full, "rb").read(200) if size else b""
        if head.startswith(b"version https://git-lfs"):
            m = re.search(rb"size (\d+)", head)
            big.append(f"{path}:{int(m.group(1)) if m else 0}"); continue
        if sha in blobs:
            continue
        uniq.append(f"{path}:{size}")
        if size < 400_000 and sha not in seen and b"\0" not in head:
            seen.add(sha)
            tar.add(full, arcname=f"{name}/{path}")
    print(f"== {name}: files {total}, not in our repo {len(uniq)}, large {len(big)}")
    print("   unique:", " ".join(uniq[:40]))
    print("   large:", " ".join(big[:20]))
tar.close()
