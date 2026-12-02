#!/usr/bin/env python3
"""Restore the verified Sham v2 body and tokenizer from Kaggle to persistent disk.

Kaggle sometimes wraps an individual file in a same-named ZIP. When that happens,
read its central directory and extract the member via HTTP Range requests so we
never store a second 7 GB archive beside the checkpoint.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import urllib.parse
import zipfile
from pathlib import Path

import requests

OWNER = "jonsnowjonsnow"
DATASET = "sham-v2-checkpoint"
BASE = "https://www.kaggle.com/api/v1"
FILES = {
    "final_merged.pt": 7_009_863_471,
    "sham_small_tokenizer.json": 11_422_654,
}
PAGE_BYTES = 64 * 1024 * 1024


class HttpRangeReader:
    """Seekable, one-page-cached reader over a pre-signed HTTP object URL."""
    def __init__(self, url: str, total_size: int, session=None):
        self.url = url
        self.total_size = total_size
        self.session = session or requests.Session()
        self.position = 0
        self.cache_start = -1
        self.cache = b""

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        if whence == 0:
            position = offset
        elif whence == 1:
            position = self.position + offset
        elif whence == 2:
            position = self.total_size + offset
        else:
            raise ValueError("invalid whence")
        if position < 0:
            raise ValueError("negative seek")
        self.position = min(position, self.total_size)
        return self.position

    def _page(self, page_start: int):
        if self.cache_start == page_start:
            return
        end = min(self.total_size, page_start + PAGE_BYTES) - 1
        response = self.session.get(
            self.url,
            headers={"Range": f"bytes={page_start}-{end}"},
            stream=True,
            timeout=(30, 180),
        )
        try:
            if response.status_code != 206:
                raise RuntimeError(
                    f"Kaggle storage did not honor byte ranges (HTTP {response.status_code}); "
                    "refusing to download a second full archive."
                )
            content_range = response.headers.get("Content-Range", "")
            expected_prefix = f"bytes {page_start}-"
            if not content_range.startswith(expected_prefix):
                raise RuntimeError(f"invalid Content-Range from Kaggle storage: {content_range[:120]}")
            body = response.content
            if len(body) != end - page_start + 1:
                raise RuntimeError("short byte-range response from Kaggle storage")
            self.cache_start, self.cache = page_start, body
        finally:
            response.close()

    def read(self, size=-1):
        if self.position >= self.total_size:
            return b""
        if size is None or size < 0:
            size = self.total_size - self.position
        size = min(size, self.total_size - self.position)
        output = bytearray()
        remaining = size
        while remaining:
            page_start = (self.position // PAGE_BYTES) * PAGE_BYTES
            self._page(page_start)
            offset = self.position - page_start
            take = min(remaining, len(self.cache) - offset)
            if take <= 0:
                break
            output.extend(self.cache[offset:offset + take])
            self.position += take
            remaining -= take
        return bytes(output)

    def close(self):
        self.cache = b""
        try:
            self.session.close()
        except Exception:
            pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_stream(stream, dest: Path, expected_size: int) -> str:
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    h = hashlib.sha256()
    total = 0
    try:
        with part.open("wb") as out:
            while True:
                chunk = stream.read(8 * 1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > expected_size:
                    raise RuntimeError(f"{dest.name}: received more than expected {expected_size} bytes")
                h.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if total != expected_size:
            raise RuntimeError(f"{dest.name}: expected {expected_size} bytes, received {total}")
        os.replace(part, dest)
        return h.hexdigest()
    finally:
        part.unlink(missing_ok=True)


def download_one(name: str, expected_size: int, dest: Path, token: str) -> str:
    url = "/".join((
        BASE, "datasets/download",
        urllib.parse.quote(OWNER, safe=""),
        urllib.parse.quote(DATASET, safe=""),
        urllib.parse.quote(name, safe=""),
    ))
    response = requests.get(
        url,
        headers={"Authorization": "Bearer " + token, "Accept": "application/octet-stream"},
        stream=True,
        allow_redirects=True,
        timeout=(30, 180),
    )
    try:
        response.raise_for_status()
        final_name = urllib.parse.urlparse(response.url).path.rsplit("/", 1)[-1]
        if final_name == name + ".zip":
            total_size = int(response.headers.get("Content-Length") or 0)
            if total_size <= 0 or response.headers.get("Accept-Ranges", "").lower() != "bytes":
                raise RuntimeError(
                    f"{name}: Kaggle returned a ZIP but storage does not advertise byte ranges; "
                    "cannot extract within the free-disk budget."
                )
            download_url = response.url
            response.close()
            reader = HttpRangeReader(download_url, total_size)
            try:
                with zipfile.ZipFile(reader, "r") as archive:
                    matches = [item for item in archive.infolist() if item.filename == name]
                    if len(matches) != 1:
                        raise RuntimeError(f"{name}: expected one ZIP member with exact name; found {len(matches)}")
                    member = matches[0]
                    if member.file_size != expected_size:
                        raise RuntimeError(f"{name}: ZIP member size {member.file_size} != expected {expected_size}")
                    with archive.open(member, "r") as member_stream:
                        return _write_stream(member_stream, dest, expected_size)
            finally:
                reader.close()

        first = response.raw.read(8, decode_content=False)
        if first.startswith(b"PK\x03\x04"):
            raise RuntimeError(f"{name}: response is a ZIP but its final URL does not identify the expected .zip member.")
        class PrefixStream:
            def __init__(self, prefix, raw):
                self.prefix, self.raw = prefix, raw
            def read(self, size=-1):
                if self.prefix:
                    if size < 0:
                        out, self.prefix = self.prefix + self.raw.read(), b""
                        return out
                    out, self.prefix = self.prefix[:size], self.prefix[size:]
                    if len(out) < size:
                        out += self.raw.read(size - len(out))
                    return out
                return self.raw.read(size)
        return _write_stream(PrefixStream(first, response.raw), dest, expected_size)
    finally:
        response.close()


def main() -> int:
    token = os.environ.get("KAGGLE_API_TOKEN", "").strip()
    username = os.environ.get("KAGGLE_USERNAME", OWNER).strip()
    if not token:
        print("ERROR: KAGGLE_API_TOKEN is missing; set it as a private host secret.", file=sys.stderr)
        return 2
    if username != OWNER:
        print(f"ERROR: this restore is pinned to Kaggle owner {OWNER}, not {username}.", file=sys.stderr)
        return 2

    target = Path(os.environ.get("SHAM_LOCAL_MODEL_DIR", "/data/model")).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(target).free
    required = sum(
        size for name, size in FILES.items()
        if not (target / name).is_file() or (target / name).stat().st_size != size
    )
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
            print(f"RESTORING name={name} expected_bytes={expected_size}", flush=True)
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
