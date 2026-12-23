"""Real-data loaders for the delta-neutral funding study (public endpoints only, no credentials).

* OKX settled funding rates: the official monthly files behind /api/v5/public/market-data-history (module 3), 2022 onwards.
* OKX spot and perpetual candles: /api/v5/market/history-candles (confirmed candles only).
* Binance settled funding (/fapi/v1/fundingRate): kept only as a cross-check / longer proxy, never mixed silently.

Usage: python -m backtest.funding_data --cache fa_cache
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx

OKX = "https://www.okx.com"
BINANCE = "https://fapi.binance.com/fapi/v1/fundingRate"
COINS = ("BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "LINK", "ADA", "AVAX", "LTC")
START_MS = int(datetime(2022, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)


def _get(client: httpx.Client, url: str, params: dict | None = None, tries: int = 8) -> httpx.Response:
    for attempt in range(tries):
        try:
            r = client.get(url, params=params)
            if r.status_code != 429:
                r.raise_for_status()
                return r
        except httpx.TransportError:
            if attempt == tries - 1:
                raise
        time.sleep(1.0 + attempt)
    raise RuntimeError(f"rate limited: {url}")


def okx_funding(client: httpx.Client, coin: str, start_ms: int, end_ms: int) -> dict[int, float]:
    """{settlement ts: realised rate} from OKX's own monthly files plus the recent public history."""
    out: dict[int, float] = {}
    step = 270 * 86_400_000
    begin = start_ms
    while begin < end_ms:
        body = _get(client, f"{OKX}/api/v5/public/market-data-history",
                    {"module": "3", "instType": "SWAP", "instFamilyList": f"{coin}-USDT", "dateAggrType": "monthly",
                     "begin": str(begin), "end": str(min(begin + step, end_ms))}).json()
        if body.get("code") != "0":
            raise RuntimeError(f"okx {body.get('code')}: {body.get('msg')}")
        for data in body.get("data", []):
            for group in data.get("details", []):
                for item in group.get("groupDetails", []):
                    archive = zipfile.ZipFile(io.BytesIO(_get(client, item["url"]).content))
                    for name in archive.namelist():
                        for row in csv.DictReader(io.TextIOWrapper(archive.open(name), "utf-8")):
                            out[int(row["funding_time"])] = float(row["funding_rate"])
        begin += step
        time.sleep(1.1)
    after = ""
    while True:                                     # the last ~3 months from the REST history (covers the open month)
        params = {"instId": f"{coin}-USDT-SWAP", "limit": "100"}
        if after:
            params["after"] = after
        rows = _get(client, f"{OKX}/api/v5/public/funding-rate-history", params).json().get("data", [])
        if not rows:
            break
        for row in rows:
            if row.get("realizedRate") not in (None, ""):
                out[int(row["fundingTime"])] = float(row["realizedRate"])
        after = rows[-1]["fundingTime"]
        time.sleep(0.25)
    return {ts: v for ts, v in sorted(out.items()) if start_ms <= ts <= end_ms}


def binance_funding(client: httpx.Client, coin: str, start_ms: int, end_ms: int) -> dict[int, float]:
    out: dict[int, float] = {}
    since = start_ms
    while since < end_ms:
        rows = _get(client, BINANCE, {"symbol": f"{coin}USDT", "startTime": str(since), "limit": "1000"}).json()
        if not rows:
            break
        for row in rows:
            out[int(row["fundingTime"]) // 3_600_000 * 3_600_000] = float(row["fundingRate"])
        since = int(rows[-1]["fundingTime"]) + 1
        time.sleep(0.7)
    return {ts: v for ts, v in sorted(out.items()) if ts <= end_ms}


def okx_candles(client: httpx.Client, inst: str, start_ms: int, bar: str = "4H") -> list[list[float]]:
    """[open ts, open, high, low, close, quote volume], oldest first."""
    out: dict[int, list[float]] = {}
    after = ""
    while True:
        params = {"instId": inst, "bar": bar, "limit": "100"}
        if after:
            params["after"] = after
        body = _get(client, f"{OKX}/api/v5/market/history-candles", params).json()
        if body.get("code") != "0":
            raise RuntimeError(f"okx {body.get('code')}: {body.get('msg')}")
        rows = body.get("data", [])
        if not rows:
            break
        for r in rows:
            if len(r) > 8 and r[8] == "1":
                out[int(r[0])] = [int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[7] or 0)]
        after = rows[-1][0]
        if int(after) <= start_ms:
            break
        time.sleep(0.11)
    return [out[k] for k in sorted(out) if k >= start_ms]


def cached(path: Path, build):
    if path.exists():
        return json.loads(path.read_text())
    value = build()
    path.write_text(json.dumps(value))
    return value


def load(cache_dir: Path, end_ms: int | None = None, coins=COINS) -> dict[str, dict]:
    """{coin: {"funding": {ts: rate}, "binance": {ts: rate}, "spot": rows, "swap": rows}}"""
    cache_dir.mkdir(parents=True, exist_ok=True)
    end_ms = end_ms or int(time.time() * 1000)
    out = {}
    with httpx.Client(timeout=60) as client:
        for coin in coins:
            item = {
                "funding": cached(cache_dir / f"okx_funding_{coin}.json", lambda: okx_funding(client, coin, START_MS, end_ms)),
                "binance": cached(cache_dir / f"binance_funding_{coin}.json", lambda: binance_funding(client, coin, START_MS, end_ms)),
                "spot": cached(cache_dir / f"spot_{coin}.json", lambda: okx_candles(client, f"{coin}-USDT", START_MS)),
                "swap": cached(cache_dir / f"swap_{coin}.json", lambda: okx_candles(client, f"{coin}-USDT-SWAP", START_MS)),
            }
            for key in ("funding", "binance"):
                item[key] = {int(k): float(v) for k, v in item[key].items()}
            out[coin] = item
            print(coin, {k: len(v) for k, v in item.items()}, flush=True)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", default="fa_cache")
    load(Path(ap.parse_args().cache))
