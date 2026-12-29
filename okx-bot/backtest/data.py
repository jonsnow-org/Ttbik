"""Download public OKX history candles (no credentials) and cache them as CSV.

OKX /api/v5/market/history-candles returns at most 100 rows per call, newest first; we page backwards with `after`.
"""
from __future__ import annotations

import csv
import io
import json
import math
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from marketdata import Candle

BASE = "https://www.okx.com"
BAR_MS = {"1D": 86_400_000, "4H": 14_400_000, "1H": 3_600_000, "15m": 900_000}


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


def _parse_confirmed_price_rows(rows, since_ms: int) -> list[Candle]:
    """Parse OKX mark/index history rows; never admit an unfinished bar."""
    out: dict[int, Candle] = {}
    for row in rows or []:
        try:
            if len(row) < 6 or str(row[5]) != "1":
                continue
            ts = int(row[0])
            o, h, low, close = (float(row[i]) for i in range(1, 5))
            if ts < int(since_ms) or not all(math.isfinite(v) and v > 0 for v in (o, h, low, close)):
                continue
            out[ts] = Candle(ts, o, h, low, close, 0.0)
        except (TypeError, ValueError, IndexError):
            continue
    return sorted(out.values(), key=lambda candle: candle.ts)


def _fetch_price_history(inst: str, bar: str, since_ms: int, client: httpx.Client,
                         kind: str) -> list[Candle]:
    """Fetch historical mark or index candles from the official public OKX endpoints."""
    if kind not in {"mark", "index"}:
        raise ValueError("kind must be mark or index")
    if bar not in BAR_MS:
        raise ValueError(f"unsupported historical price bar: {bar}")
    endpoint = ("/api/v5/market/history-mark-price-candles" if kind == "mark"
                else "/api/v5/market/history-index-candles")
    instrument_id = inst if kind == "mark" else inst.removesuffix("-SWAP")
    out: dict[int, Candle] = {}
    after = ""
    last_oldest = None
    for _ in range(500):
        params = {"instId": instrument_id, "bar": bar, "limit": "100"}
        if after:
            params["after"] = after
        response = None
        for attempt in range(5):
            response = client.get(BASE + endpoint, params=params)
            if response.status_code == 429:
                time.sleep(1 + attempt)
                continue
            response.raise_for_status()
            break
        if response is None or response.status_code == 429:
            raise RuntimeError(f"OKX {kind} candle rate limit persisted for {inst}/{bar}")
        body = response.json()
        code = str(body.get("code", "0"))
        if code == "52000":
            break
        if code != "0":
            raise RuntimeError(f"OKX {kind} history {code}: {body.get('msg')}")
        rows = body.get("data") or []
        if not rows:
            break
        for candle in _parse_confirmed_price_rows(rows, since_ms):
            out[candle.ts] = candle
        stamps = []
        for row in rows:
            try:
                stamps.append(int(row[0]))
            except (TypeError, ValueError, IndexError):
                continue
        if not stamps:
            break
        oldest = min(stamps)
        if oldest <= since_ms or oldest == last_oldest:
            break
        last_oldest = oldest
        after = str(oldest)
        time.sleep(0.12)
    return sorted(out.values(), key=lambda candle: candle.ts)


def load_price_history(inst: str, bar: str, since_ms: int, cache_dir: Path,
                       kind: str, client: httpx.Client | None = None) -> list[Candle]:
    """Load cached historical mark/index candles for point-in-time perpetual basis research."""
    if kind not in {"mark", "index"}:
        raise ValueError("kind must be mark or index")
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{inst}_{bar}_{kind}.csv"
    if path.exists():
        try:
            with path.open(newline="") as handle:
                rows = [Candle(int(row[0]), *map(float, row[1:6])) for row in csv.reader(handle)
                        if len(row) >= 6]
            if rows and rows[0].ts <= int(since_ms) + 7 * BAR_MS["1D"]:
                return [row for row in rows if row.ts >= int(since_ms)]
        except (OSError, ValueError, IndexError):
            pass
    own = client is None
    client = client or httpx.Client(timeout=25)
    try:
        rows = _fetch_price_history(inst, bar, since_ms, client, kind)
    finally:
        if own:
            client.close()
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        for candle in rows:
            writer.writerow([candle.ts, candle.o, candle.h, candle.l, candle.c, candle.vq])
    return rows


def _parse_funding_archive_csv(text: str, since_ms: int, until_ms: int) -> dict[int, float]:
    """Parse only an explicit realizedRate column; a predicted fundingRate is never substituted."""
    cleaned = text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned))
    fields = {str(name or "").strip().lower(): name for name in (reader.fieldnames or [])}
    ts_field = next((fields[name] for name in ("fundingtime", "funding_time", "timestamp", "ts")
                     if name in fields), None)
    rate_field = next((fields[name] for name in ("realizedrate", "realized_rate")
                       if name in fields), None)
    if ts_field is None or rate_field is None:
        return {}
    out: dict[int, float] = {}
    for row in reader:
        try:
            ts = int(float(row.get(ts_field) or 0))
            rate = float(row.get(rate_field))
            if int(since_ms) <= ts <= int(until_ms) and math.isfinite(rate):
                out[ts] = rate
        except (TypeError, ValueError):
            continue
    return out


def _next_okx_month(value: datetime) -> datetime:
    if value.month == 12:
        return value.replace(year=value.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    return value.replace(month=value.month + 1, day=1, hour=0, minute=0, second=0, microsecond=0)


def _funding_month_windows(since_ms: int, until_ms: int):
    """OKX module-3 monthly files use UTC+8 date boundaries and a maximum 10-month query."""
    okx_tz = timezone(timedelta(hours=8))
    start = datetime.fromtimestamp(int(since_ms) / 1000, tz=okx_tz)
    end = datetime.fromtimestamp(int(until_ms) / 1000, tz=okx_tz)
    cursor = start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last = end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    while cursor <= last:
        final_month = cursor
        for _ in range(9):
            if final_month >= last:
                break
            final_month = _next_okx_month(final_month)
        window_end = min(_next_okx_month(final_month) - timedelta(milliseconds=1),
                         end.replace(hour=23, minute=59, second=59, microsecond=999000))
        yield int(cursor.timestamp() * 1000), int(window_end.timestamp() * 1000)
        cursor = _next_okx_month(final_month)


def load_funding_archive(insts: list[str] | tuple[str, ...], since_ms: int, until_ms: int,
                         cache_dir: Path, client: httpx.Client | None = None) -> dict[str, dict[int, float]]:
    """Download OKX's public monthly funding archive and retain explicit realizedRate rows only.

    The monthly archive is queried in <=10-month windows for groups of at most 10 SWAP families.
    Missing/unknown archive schemas remain absent; this function never relabels predicted rates as settled.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, dict[int, float]] = {}
    pending: list[str] = []
    for inst in sorted(set(insts)):
        path = cache_dir / f"{inst}_funding_archive.csv"
        meta_path = cache_dir / f"{inst}_funding_archive.json"
        cached: dict[int, float] = {}
        try:
            if path.exists():
                with path.open(newline="") as handle:
                    for row in csv.reader(handle):
                        if len(row) == 2:
                            ts, rate = int(row[0]), float(row[1])
                            if math.isfinite(rate):
                                cached[ts] = rate
            meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        except (OSError, ValueError, json.JSONDecodeError):
            cached, meta = {}, {}
        cache_complete = (
            meta.get("retrieval_succeeded") is True
            and int(meta.get("requested_since_ms") or 0) <= int(since_ms)
            and int(meta.get("requested_until_ms") or 0) >= int(until_ms) - 3 * BAR_MS["1D"]
            and int(meta.get("archive_files_downloaded") or 0) > 0
        )
        if cache_complete:
            result[inst] = {ts: rate for ts, rate in cached.items() if since_ms <= ts <= until_ms}
        else:
            pending.append(inst)

    if not pending:
        return result
    own = client is None
    client = client or httpx.Client(timeout=45)
    try:
        rates: dict[str, dict[int, float]] = {inst: {} for inst in pending}
        failed_requests = 0
        downloaded_files = 0
        downloaded_files_by_inst = {inst: 0 for inst in pending}
        for offset in range(0, len(pending), 10):
            group = pending[offset:offset + 10]
            families = [inst.removesuffix("-SWAP") for inst in group]
            for begin, end in _funding_month_windows(since_ms, until_ms):
                params = {
                    "module": "3",
                    "instType": "SWAP",
                    "instFamilyList": ",".join(families),
                    "dateAggrType": "monthly",
                    "begin": str(begin),
                    "end": str(end),
                }
                try:
                    response = client.get(BASE + "/api/v5/public/market-data-history", params=params)
                    response.raise_for_status()
                    body = response.json()
                    if str(body.get("code", "0")) != "0":
                        raise RuntimeError(f"OKX market data history {body.get('code')}: {body.get('msg')}")
                except Exception:
                    failed_requests += 1
                    time.sleep(0.5)
                    continue

                urls: dict[str, str] = {}
                for item in body.get("data") or []:
                    for detail in item.get("details") or []:
                        family = str(detail.get("instFamily") or "")
                        for file_row in detail.get("groupDetails") or []:
                            url = str(file_row.get("url") or "")
                            filename = str(file_row.get("filename") or "")
                            for inst in group:
                                if family == inst.removesuffix("-SWAP") or inst in filename:
                                    if url.startswith("https://"):
                                        urls[url] = inst
                for url, inst in urls.items():
                    try:
                        archive_response = client.get(url)
                        archive_response.raise_for_status()
                        with zipfile.ZipFile(io.BytesIO(archive_response.content)) as archive:
                            for member in archive.namelist():
                                if not member.lower().endswith(".csv"):
                                    continue
                                raw = archive.read(member)
                                try:
                                    text = raw.decode("utf-8-sig")
                                except UnicodeDecodeError:
                                    text = raw.decode("utf-8", errors="replace")
                                rates[inst].update(_parse_funding_archive_csv(text, since_ms, until_ms))
                        downloaded_files += 1
                        downloaded_files_by_inst[inst] += 1
                    except Exception:
                        failed_requests += 1
                    time.sleep(0.03)
                time.sleep(0.45)

        for inst in pending:
            existing_path = cache_dir / f"{inst}_funding_archive.csv"
            existing = {}
            try:
                if existing_path.exists():
                    with existing_path.open(newline="") as handle:
                        for row in csv.reader(handle):
                            if len(row) == 2:
                                existing[int(row[0])] = float(row[1])
            except (OSError, ValueError):
                existing = {}
            existing.update(rates.get(inst, {}))
            with existing_path.open("w", newline="") as handle:
                writer = csv.writer(handle)
                for ts, rate in sorted(existing.items()):
                    writer.writerow([ts, f"{rate:.16g}"])
            (cache_dir / f"{inst}_funding_archive.json").write_text(json.dumps({
                "retrieval_succeeded": failed_requests == 0 and downloaded_files_by_inst.get(inst, 0) > 0,
                "archive_files_downloaded": downloaded_files_by_inst.get(inst, 0),
                "requested_since_ms": int(since_ms),
                "requested_until_ms": int(until_ms),
                "explicit_realized_rate_rows": len(existing),
                "downloaded_archives_this_run": downloaded_files,
                "failed_archive_requests": failed_requests,
                "rate_field_policy": "realizedRate only; predicted fundingRate is excluded",
            }, indent=2) + "\n")
            result[inst] = {ts: rate for ts, rate in existing.items() if since_ms <= ts <= until_ms}
    finally:
        if own:
            client.close()
    return result
