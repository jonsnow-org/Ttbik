"""Qalam's own library: everything it looked up and the newest articles of the day, kept on its host with their dates. It grows by itself and answers when the
network or a single source does not, so what Qalam can draw on stays current without retraining (owner 2027-01-01). One SQLite full-text index, nothing else."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .grounding import _words, relevant

KEEP = 200_000                      # passages; the oldest leave first
FEEDS = (("ar", "wikipedia"), ("en", "wikipedia"), ("ar", "wikinews"), ("en", "wikinews"))


def _fetch(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "qalam-serve"}), timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


class Library:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock, self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS page (id INTEGER PRIMARY KEY, url TEXT UNIQUE, text TEXT NOT NULL, added REAL NOT NULL)")
            self.db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(bag)")

    def add(self, text: str, url: str, now: float | None = None) -> None:
        """A newer copy of the same page replaces the old one: the library holds what is true now, not every version."""
        text = text.strip()[:1200]
        if not text:
            return
        key = url or text[:120]
        with self.lock, self.db:
            old = self.db.execute("SELECT id FROM page WHERE url = ?", (key,)).fetchone()
            if old:
                self.db.execute("DELETE FROM page WHERE id = ?", old)
                self.db.execute("DELETE FROM words WHERE rowid = ?", old)
            row = self.db.execute("INSERT INTO page (url, text, added) VALUES (?, ?, ?)", (key, text, now or time.time())).lastrowid
            self.db.execute("INSERT INTO words (rowid, bag) VALUES (?, ?)", (row, " ".join(sorted(_words(text)))))
            for (gone,) in self.db.execute("SELECT id FROM page ORDER BY added DESC LIMIT -1 OFFSET ?", (KEEP,)).fetchall():
                self.db.execute("DELETE FROM page WHERE id = ?", (gone,))
                self.db.execute("DELETE FROM words WHERE rowid = ?", (gone,))

    def find(self, question: str) -> tuple[str, str] | None:
        want = _words(question)
        if not want:
            return None
        query = " OR ".join(f'"{w}"' for w in sorted(want))
        with self.lock:
            rows = self.db.execute("SELECT page.text, page.url, page.added FROM words JOIN page ON page.id = words.rowid WHERE words MATCH ? ORDER BY bm25(words) LIMIT 8",
                                   (query,)).fetchall()
        good = [r for r in rows if relevant(question, r[0])]
        if not good:
            return None
        text, url, _added = max(good, key=lambda r: r[2])          # of the pages about it, the newest
        return text, url if url.startswith("http") else ""

    def refresh(self, fetch=_fetch, per: int = 60) -> int:
        """Today's new and edited articles and news, Arabic and English. A feed that fails is skipped."""
        added = 0
        for lang, site in FEEDS:
            query = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "recentchanges", "grcnamespace": 0, "grctype": "new|edit",
                                            "grclimit": min(per, 50), "prop": "extracts|info", "exintro": 1, "explaintext": 1, "exlimit": "max", "inprop": "url"})
            try:
                pages = fetch(f"https://{lang}.{site}.org/w/api.php?{query}")["query"]["pages"].values()
            except (OSError, ValueError, KeyError, TypeError):
                continue
            for p in pages:
                if len(p.get("extract", "")) > 80:
                    self.add(f"{p.get('title', '')}: {p['extract']}", str(p.get("fullurl", "")))
                    added += 1
        return added

    def state(self) -> dict:
        with self.lock:
            n, newest = self.db.execute("SELECT count(*), max(added) FROM page").fetchone()
        return {"pages": n, "newest_age_h": None if newest is None else round((time.time() - newest) / 3600, 1)}
