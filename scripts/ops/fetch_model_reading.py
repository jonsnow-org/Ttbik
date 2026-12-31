#!/usr/bin/env python3
"""Fetches one model's public reading from the site into <out>/reading.txt (blank line between documents). Needs SITE_BASE and CRON_SECRET; never prints them."""
import hashlib
import hmac
import json
import os
import sys
import urllib.request
from pathlib import Path


def fetch(model: str, out: Path, get=None) -> int:
    def real(url: str) -> dict:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['CRON_SECRET']}", "User-Agent": "model-reading"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)

    try:
        reply = (get or real)(f"{os.environ['SITE_BASE'].rstrip('/')}/api/models/reading?model={model}")
    except (OSError, ValueError) as exc:          # the site is not there or does not have the path yet: a round without reading, said plainly
        print(f"{model}: the site did not give its reading ({type(exc).__name__})")
        return 0
    texts = [t.replace("\n\n", "\n").strip() for t in reply.get("texts", [])]
    texts = [t for t in texts if t]
    if texts:
        out.mkdir(parents=True, exist_ok=True)
        (out / "reading.txt").write_text("\n\n".join(texts) + "\n", encoding="utf-8")
    print(f"{model}: {len(texts)} documents read")
    return len(texts)


def fetch_from_model(out: Path, get=None) -> int:
    """What Qalam kept itself, wherever it is hosted: GET /learned on its own server (address from the model-endpoints branch). Adds to what is already in <out>."""
    def real(url: str, headers: dict) -> dict:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=300) as r:
            return json.load(r)

    get = get or real
    try:
        where = get("https://raw.githubusercontent.com/jonsnow-org/Ttbik/model-endpoints/qalam.json", {"User-Agent": "model-reading"})["url"].rstrip("/")
        key = hmac.new(os.environ["CRON_SECRET"].strip().encode(), b"model-token:qalam", hashlib.sha256).hexdigest()
        got = get(f"{where}/learned", {"Authorization": f"Bearer {key}", "User-Agent": "model-reading"})
    except (OSError, ValueError, KeyError) as exc:
        print(f"qalam: its server did not give what it learned ({type(exc).__name__})")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    texts, lessons = got.get("texts", []), got.get("lessons", [])
    if texts:
        with (out / "reading.txt").open("a", encoding="utf-8") as f:
            f.write("\n\n" + "\n\n".join(" ".join(t.split()) for t in texts))
    if lessons:
        have = out / "lessons.json"
        old = json.loads(have.read_text(encoding="utf-8")) if have.exists() else []
        have.write_text(json.dumps(old + lessons), encoding="utf-8")
    print(f"qalam: its own server gave {len(texts)} readings and {len(lessons)} lessons")
    return len(texts) + len(lessons)


if __name__ == "__main__":
    fetch(sys.argv[1], Path(sys.argv[2]))
    if sys.argv[1] == "qalam":
        fetch_from_model(Path(sys.argv[2]))
