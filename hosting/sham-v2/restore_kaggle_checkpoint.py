#!/usr/bin/env python3
"""Restore the verified Sham v2 body and tokenizer from Kaggle to persistent disk.

Uses Kaggle's Bearer-token API directly (not the kaggle CLI, whose import path
failed in the current GitHub runner). Downloads one file at a time to a .part
file, verifies the exact file size, hashes it, then atomically installs it.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OWNER = "jonsnowjonsnow"
DATASET = "sham-v2-checkpoint"
BASE = "https://www.kaggle.com/api/v1"
FILES = {
    "final_merged.pt": 7_009_863_471,
    "sham_small_tokenizer.json": 11_422_654,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download_one(name: str, expected_size: int, dest: Path, token: str) -> str:
    url = "/".join((
        BASE,
        "datasets/download",
        urllib.parse.quote(OWNER, safe=""),
        urllib.parse.quote(DATASET, safe=""),
        urllib.parse.quote(name, safe=""),
    ))
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/octet-stream",
            "User-Agent": "Ttbik-ShamV2-Local-Recovery/1.0",
        },
    )
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    h = hashlib.sha256()
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=180) as response, part.open("wb") as out:
            first = b""
            while True:
                chunk = response.read(8 * 1024 * 1024)
                if not chunk:
                    break
                if not first:
                    first = chunk[:8]
                total += len(chunk)
                if total > expected_size:
                    raise RuntimeError(f"{name}: API returned more than the expected {expected_size} bytes")
                h.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
            content_type = response.headers.get("Content-Type", "")
        if first.startswith(b"PK\x03\x04"):
            raise RuntimeError(f"{name}: Kaggle returned a ZIP archive, not a raw file; refusing to double disk usage")
        if total != expected_size:
            raise RuntimeError(f"{name}: size mismatch; expected {expected_size}, received {total} (Content-Type: {content_type})")
        os.replace(part, dest)
        return h.hexdigest()
    except urllib.error.HTTPError as exc:
        body = exc.read(1024).decode("utf-8", "replace")
        raise RuntimeError(f"{name}: Kaggle HTTP {exc.code}: {body[:400]}") from exc
    finally:
        part.unlink(missing_ok=True)


def main() -> int:
    token = os.environ.get("KAGGLE_API_TOKEN", "").strip()
    username = os.environ.get("KAGGLE_USERNAME", OWNER).strip()
    if not token:
        print("ERROR: KAGGLE_API_TOKEN is missing; set it as a private Studio secret.", file=sys.stderr)
        return 2
    if username != OWNER:
        print(f"ERROR: this recovery is pinned to Kaggle owner {OWNER}, not {username}.", file=sys.stderr)
        return 2

    target = Path(os.environ.get("SHAM_LOCAL_MODEL_DIR", "/data/model")).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(target).free
    required = sum(size for name, size in FILES.items() if not (target / name).is_file() or (target / name).stat().st_size != size)
    if free < required + 512 * 1024 * 1024:
        print(f"ERROR: insufficient persistent disk; need {required + 512 * 1024 * 1024} free bytes, have {free}.", file=sys.stderr)
        return 3

    hashes = {}
    for name, expected_size in FILES.items():
        dest = target / name
        if dest.is_file() and dest.stat().st_size == expected_size:
            digest = sha256_file(dest)
            print(f"VERIFIED_EXISTING name={name} bytes={expected_size} sha256={digest}", flush=True)
        else:
            print(f"DOWNLOADING name={name} expected_bytes={expected_size}", flush=True)
            digest = download_one(name, expected_size, dest, token)
            print(f"RESTORED name={name} bytes={expected_size} sha256={digest}", flush=True)
        hashes[name] = {"bytes": expected_size, "sha256": digest}

    manifest = {
        "schema": 1,
        "source": f"kaggle:{OWNER}/{DATASET}",
        "model": "Jonjithup/sham-v2",
        "files": hashes,
        "pro_only_head": "not included; restore separately when an accessible head checkpoint exists",
    }
    (target / "restore_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (target / "bridge_manifest.json").write_text(
        json.dumps({"sha": hashes["final_merged.pt"]["sha256"], "source": "Kaggle Sham v2 CPU recovery"}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"RESTORE_COMPLETE directory={target}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
