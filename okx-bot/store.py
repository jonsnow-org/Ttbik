"""Small SQLite store: user settings, consent and an audit log. No tokens are kept here."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

_FIELDS = {"lang", "consent_ts", "consent_ver", "mode", "amount", "paused", "connected"}


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users(
                    tg_id INTEGER PRIMARY KEY,
                    lang TEXT NOT NULL DEFAULT 'ar',
                    consent_ts INTEGER, consent_ver TEXT,
                    mode TEXT NOT NULL DEFAULT 'paper',
                    amount REAL, paused INTEGER NOT NULL DEFAULT 1,
                    connected INTEGER NOT NULL DEFAULT 0,
                    created_ts INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL, tg_id INTEGER, event TEXT NOT NULL, detail TEXT
                );
                """
            )
            self._db.commit()

    def user(self, tg_id: int) -> dict:
        with self._lock:
            row = self._db.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,)).fetchone()
            if row is None:
                self._db.execute("INSERT INTO users(tg_id, created_ts) VALUES(?,?)", (tg_id, int(time.time())))
                self._db.commit()
                row = self._db.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,)).fetchone()
            return dict(row)

    def set(self, tg_id: int, **fields) -> None:
        bad = set(fields) - _FIELDS
        if bad:
            raise ValueError(f"unknown fields: {bad}")
        self.user(tg_id)
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._db.execute(f"UPDATE users SET {cols} WHERE tg_id=?", (*fields.values(), tg_id))
            self._db.commit()

    def log(self, tg_id: int | None, event: str, detail: str = "") -> None:
        with self._lock:
            self._db.execute("INSERT INTO audit(ts, tg_id, event, detail) VALUES(?,?,?,?)", (int(time.time()), tg_id, event, detail[:500]))
            self._db.commit()

    def recent_audit(self, tg_id: int, limit: int = 10) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT ts, event, detail FROM audit WHERE tg_id=? ORDER BY id DESC LIMIT ?", (tg_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def delete_user(self, tg_id: int) -> None:
        with self._lock:
            self._db.execute("DELETE FROM users WHERE tg_id=?", (tg_id,))
            self._db.commit()
