"""Encrypted copy of the published Sham 1 line in a GitHub release (owner approved 2026-12-28: the InstaBox host gets 404 from Kaggle and kept serving old weights).

Only ciphertext is uploaded (AES-256-GCM, hosting/hf-space/assetcrypt.py). The key is derived from the Sham 1 host token, which the host already holds and this job
derives from CRON_SECRET; no new secret. line.json (plaintext) names the step and its files and is uploaded last, so a host never reads a half-written set.
Env: CRON_SECRET, KAGGLE_API_TOKEN, KAGGLE_USERNAME, GH_TOKEN, GITHUB_REPOSITORY."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hosting/hf-space"))
from assetcrypt import derive_key, encrypt_file  # noqa: E402

DATASET = "jonsnowjonsnow/sham-one-checkpoint"
RELEASE = "sham1-line-enc"
FILES = ("final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt")


def line_key(cron_secret: str) -> bytes:
    token = hmac.new(cron_secret.strip().encode(), b"model-token:sham1", hashlib.sha256).hexdigest()      # what host.py derived_token("sham1") gives the host
    return derive_key(token, "sham1-line")


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(list(args), check=check, capture_output=True, text=True)


def kaggle_file(name: str, to: Path) -> Path:
    run("kaggle", "datasets", "download", "-d", DATASET, "-f", name, "-p", str(to), "--unzip", "-q")
    found = next(to.rglob(name), None)
    if found is None:
        raise SystemExit(f"{name} did not arrive")
    return found


def published_step(repo: str) -> int:
    r = run("gh", "release", "download", RELEASE, "-R", repo, "-p", "line.json", "-O", "-", check=False)
    try:
        return int(json.loads(r.stdout)["step"])
    except Exception:  # noqa: BLE001 - no release or no line yet
        return 0


def main() -> int:
    repo, secret = os.environ["GITHUB_REPOSITORY"], os.environ.get("CRON_SECRET", "").strip()
    if not secret:
        raise SystemExit("CRON_SECRET missing: nothing is published without a key")
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        step = int(json.loads(kaggle_file("line_report.json", work / "r").read_text())["step"])
        have = published_step(repo)
        if step == have:
            print(f"the release already holds step {step}")
            return 0
        if run("gh", "release", "view", RELEASE, "-R", repo, check=False).returncode:
            run("gh", "release", "create", RELEASE, "-R", repo, "--prerelease", "--title", "Sham 1 line (encrypted)", "--notes", "Ciphertext only. Written by sham1-line-mirror.yml.")
        key, names = line_key(secret), []
        for name in FILES:
            src = kaggle_file(name, work / "d")
            asset = f"{step}__{name}.enc"
            enc = work / asset
            encrypt_file(str(src), str(enc), key, name)
            src.unlink()
            run("gh", "release", "upload", RELEASE, str(enc), "-R", repo, "--clobber")
            enc.unlink()
            names.append(name)
            print(f"uploaded {asset}")
        (work / "line.json").write_text(json.dumps({"step": step, "files": names}), encoding="utf-8")
        run("gh", "release", "upload", RELEASE, str(work / "line.json"), "-R", repo, "--clobber")
        assets = run("gh", "release", "view", RELEASE, "-R", repo, "--json", "assets", "-q", ".assets[].name").stdout.split()
        for old in assets:                                   # the steps before the previous one are removed; the previous stays for a host mid-download
            if old.endswith(".enc") and not old.startswith((f"{step}__", f"{have}__")):
                run("gh", "release", "delete-asset", RELEASE, old, "-R", repo, "-y", check=False)
        print(f"the release holds step {step}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
