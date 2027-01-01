"""Qalam's own clock for what it was asked to do later (owner's 2026 report: prospective memory). `schedule_create` keeps a job; a host of Qalam alone must be the one
that runs it, with no bot or site around. A time it understands: «YYYY-MM-DD HH:MM» (also with T), or «HH:MM» (every day when `repeat` is set, otherwise the next one).
Anything else stays listed and is never guessed. Times are the host's clock."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path


def first_due(when: str, created: dt.datetime) -> dt.datetime | None:
    w = str(when).strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}", w):
            return dt.datetime.strptime(w.replace("T", " "), "%Y-%m-%d %H:%M")
        if re.fullmatch(r"\d{1,2}:\d{2}", w):
            h, m = map(int, w.split(":"))
            at = created.replace(hour=h, minute=m, second=0, microsecond=0)
            return at if at > created else at + dt.timedelta(days=1)
    except ValueError:
        return None
    return None


def take_due(schedule: Path, now: dt.datetime) -> list[str]:
    """The tasks whose time has come. A one-off job is removed; a repeating «HH:MM» job moves to its next day (missed days are not run several times)."""
    try:
        jobs = json.loads(schedule.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    due, changed = [], False
    for jid, job in list(jobs.items()):
        if "next" not in job:
            at = first_due(job.get("when", ""), now - dt.timedelta(minutes=1))
            if at is None:
                continue
            job["next"], changed = at.isoformat(timespec="minutes"), True
        at = dt.datetime.fromisoformat(job["next"])
        if at > now:
            continue
        due.append(str(job.get("task", "")))
        changed = True
        if job.get("repeat") and re.fullmatch(r"\d{1,2}:\d{2}", str(job.get("when", "")).strip()):
            while at <= now:
                at += dt.timedelta(days=1)
            job["next"] = at.isoformat(timespec="minutes")
        else:
            jobs.pop(jid)
    if changed:
        schedule.write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
    return [t for t in due if t.strip()]
