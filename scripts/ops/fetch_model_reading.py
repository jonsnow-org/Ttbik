#!/usr/bin/env python3
"""Fetches one model's public reading from the site into <out>/reading.txt (blank line between documents). Needs SITE_BASE and CRON_SECRET; never prints them."""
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


def fetch_lessons(model: str, out: Path, get=None) -> int:
    """What it was taught from pictures and sounds -> <out>/lessons.json ([{kind, b64, caption}])."""
    def real(url: str) -> dict:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['CRON_SECRET']}", "User-Agent": "model-reading"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.load(r)

    try:
        lessons = (get or real)(f"{os.environ['SITE_BASE'].rstrip('/')}/api/models/reading?model={model}&media=1").get("lessons", [])
    except (OSError, ValueError) as exc:
        print(f"{model}: the site did not give its lessons ({type(exc).__name__})")
        return 0
    if lessons:
        out.mkdir(parents=True, exist_ok=True)
        (out / "lessons.json").write_text(json.dumps(lessons), encoding="utf-8")
    print(f"{model}: {len(lessons)} picture / sound lessons")
    return len(lessons)


if __name__ == "__main__":
    fetch(sys.argv[1], Path(sys.argv[2]))
    if sys.argv[1] == "qalam":
        fetch_lessons(sys.argv[1], Path(sys.argv[2]))
