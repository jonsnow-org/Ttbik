"""Sham's memory of how its own tasks went, inside Sham (owner 2026-12-31: every ability lives in the model, wherever it is hosted). One file beside its
self-learning queue, per user; before a similar request it reads one line of it, in the words its tool training shows (sham_tools_data.lesson_line)."""
from __future__ import annotations

import json
import re
import threading
import time

from self_learn import _dir

PREFIX = "خبرة سابقة في طلب مشابه"
KEEP = 2000
_lock = threading.Lock()


def _words(t: str) -> set[str]:
    t = re.sub("[أإآ]", "ا", str(t).lower()).replace("ة", "ه").replace("ى", "ي")
    return set(re.findall(r"[\w./-]{3,}", t))


def _rows() -> list[dict]:
    try:
        return json.loads((_dir() / "experience.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def keep(user: str, request: str, steps: list[dict]) -> None:
    """A finished task that used tools: which worked and which did not."""
    used = list(dict.fromkeys(str(s.get("name")) for s in steps))
    if not user or not used:
        return
    failed = list(dict.fromkeys(str(s.get("name")) for s in steps if str(s.get("result", "")).lstrip().lower().startswith("error")))
    row = {"user": user, "request": str(request)[:600], "used": used[:8], "failed": failed[:8], "ok": not str(steps[-1].get("result", "")).lstrip().lower().startswith("error"),
           "at": time.time()}
    with _lock:
        (_dir() / "experience.json").write_text(json.dumps((_rows() + [row])[-KEEP:], ensure_ascii=False), encoding="utf-8")


def line(user: str, request: str) -> str:
    x = _words(request)
    if not user or not x or PREFIX in request:
        return ""
    best, score = None, 0.34
    for r in _rows():
        y = _words(r.get("request", ""))
        if r.get("user") != user or not y:
            continue
        s = len(x & y) / len(x | y)
        if s >= score:
            best, score = r, s
    if not best:
        return ""
    failed = best["failed"][:3]
    worked = [t for t in best["used"] if t not in failed][:4]
    if best["ok"] and worked:
        return f"{PREFIX}: نجحت الأدوات {'، '.join(worked)}." + (f" وفشلت {'، '.join(failed)}." if failed else "")
    tried = failed or worked
    return f"{PREFIX}: لم تنجح {'، '.join(tried)}، فجرّب طريقة أخرى." if tried else ""
