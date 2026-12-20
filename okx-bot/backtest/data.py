"""Download public OKX history candles (no credentials) and cache them as CSV.

OKX /api/v5/market/history-candles returns at most 100 rows per call, newest first; we page backwards with `after`.
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

import httpx

from marketdata import Candle

BASE = "https://www.okx.com"
BAR_MS = {"1D": 86_400_000, "4H": 14_400_000, "1H": 3_600_000}


def _fetch(inst: str, bar: str, since_ms: int, client: httpx.Client) -> list[Candle]:
    out: dict[int, Candle] = {}
    after = ""
    for _ in range(400):
        params = {"instId": inst, "bar": bar, "limit": "100"}
        if after:
            params["after"] = after
        for attempt in range(5):
            r = client.get(BASE + "/api/v5/market/history-candles", params=params)
            if r.status_code == 429:
                time.sleep(1 + attempt)
                continue
            r.raise_for_status()
            break
        rows = r.json().get("data", [])
        if not rows:
            break
        for x in rows:
            if len(x) > 8 and x[8] == "1":
                c = Candle(int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[7] or 0))
                out[c.ts] = c
        oldest = int(rows[-1][0])
        if oldest <= since_ms:
            break
        after = str(oldest)
        time.sleep(0.12)
    return sorted((c for c in out.values() if c.ts >= since_ms), key=lambda c: c.ts)


def load(inst: str, bar: str, since_ms: int, cache_dir: Path, client: httpx.Client | None = None) -> list[Candle]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    f = cache_dir / f"{inst}_{bar}.csv"
    if f.exists():
        with f.open() as fh:
            rows = [Candle(int(r[0]), *map(float, r[1:6])) for r in csv.reader(fh)]
        if rows and rows[0].ts <= since_ms + 7 * BAR_MS["1D"]:
            return [c for c in rows if c.ts >= since_ms]
    own = client is None
    client = client or httpx.Client(timeout=20)
    try:
        cs = _fetch(inst, bar, since_ms, client)
    finally:
        if own:
            client.close()
    with f.open("w", newline="") as fh:
        w = csv.writer(fh)
        for c in cs:
            w.writerow([c.ts, c.o, c.h, c.l, c.c, c.vq])
    return cs
