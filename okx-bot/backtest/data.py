"""Download public OKX history candles (no credentials) and cache them as CSV.

OKX /api/v5/market/history-candles returns at most 100 rows per call, newest first; we page backwards with `after`.
"""
from __future__ import annotations

import csv
import math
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


FUNDING_RETENTION_DAYS = 89  # OKX documents a maximum of three months for this endpoint.


def _fetch_funding_history(inst: str, since_ms: int, client: httpx.Client, now_ms: int | None = None) -> dict[int, float | None]:
    """Fetch settled perpetual funding rates (newest-first, paginated by fundingTime)."""
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    cutoff = max(int(since_ms), now_ms - FUNDING_RETENTION_DAYS * BAR_MS["1D"])
    out: dict[int, float | None] = {}
    after = ""
    last_oldest = None
    for _ in range(30):
        params = {"instId": inst, "limit": "400"}
        if after:
            params["after"] = after  # OKX returns records earlier than this fundingTime.
        response = client.get(BASE + "/api/v5/public/funding-rate-history", params=params)
        response.raise_for_status()
        body = response.json()
        if body.get("code") != "0":
            raise RuntimeError(f"OKX funding history {body.get('code')}: {body.get('msg')}")
        rows = body.get("data", [])
        if not rows:
            break
        stamps = []
        for row in rows:
            try:
                ts = int(row["fundingTime"])
                # OKX's history response includes both fundingRate (predicted) and
                # realizedRate (actual settled). Never pass the predicted field off as actual.
                realized_raw = row.get("realizedRate")
                if ts >= cutoff:
                    if realized_raw is None:
                        out[ts] = None
                    else:
                        rate = float(realized_raw)
                        out[ts] = rate if math.isfinite(rate) else None
                stamps.append(ts)
            except (KeyError, TypeError, ValueError):
                continue
        if not stamps:
            break
        oldest = min(stamps)
        if oldest <= cutoff or oldest == last_oldest:
            break
        last_oldest = oldest
        after = str(oldest)
        time.sleep(0.22)
    return out


def load_funding_history(inst: str, since_ms: int, cache_dir: Path,
                         client: httpx.Client | None = None,
                         now_ms: int | None = None) -> dict[int, float | None]:
    """Load cached settled rates and refresh the most recent 89 days from public OKX data.

    OKX's funding-history endpoint is limited to three months. Older backtest periods are
    intentionally left absent so the portfolio simulator can report its conservative
    fallback assumption separately from observed settlement rates.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{inst}_funding.csv"
    cached: dict[int, float | None] = {}
    if path.exists():
        try:
            with path.open() as handle:
                for row in csv.reader(handle):
                    if len(row) != 2:
                        continue
                    cached[int(row[0])] = float(row[1]) if row[1] else None
        except (OSError, ValueError):
            cached = {}
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    cutoff = max(int(since_ms), now_ms - FUNDING_RETENTION_DAYS * BAR_MS["1D"])
    latest = max(cached, default=0)
    if latest < now_ms - 6 * 60 * 60_000:
        own = client is None
        client = client or httpx.Client(timeout=20)
        try:
            cached.update(_fetch_funding_history(inst, cutoff, client, now_ms))
        finally:
            if own:
                client.close()
        with path.open("w", newline="") as handle:
            writer = csv.writer(handle)
            for ts, rate in sorted(cached.items()):
                writer.writerow([ts, f"{rate:.16g}" if rate is not None else ""])
    return {ts: rate for ts, rate in cached.items() if ts >= cutoff}
