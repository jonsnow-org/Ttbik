"""Public OKX market data (no credentials). Small TTL cache so one engine tick serves every user."""
from __future__ import annotations

import time
from dataclasses import dataclass

import httpx

BASE = "https://www.okx.com"
_cache: dict = {}


@dataclass(frozen=True)
class Candle:
    ts: int      # ms, candle open time
    o: float
    h: float
    l: float
    c: float
    vq: float    # quote volume


async def _get(path: str, params: dict, ttl: float = 30.0) -> list:
    key = (path, tuple(sorted(params.items())))
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(BASE + path, params=params)
        r.raise_for_status()
        data = r.json().get("data", [])
    _cache[key] = (now, data)
    return data


async def get_ok(path: str, params: dict, ttl: float = 30.0) -> list:
    """Like _get, but an OKX error code raises instead of looking like an empty answer (so we never act on a failed lookup)."""
    key = ("ok", path, tuple(sorted(params.items())))
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(BASE + path, params=params)
        r.raise_for_status()
        body = r.json()
    if body.get("code") != "0":
        raise RuntimeError(f"okx {body.get('code')}: {body.get('msg')}")
    _cache[key] = (now, body.get("data", []))
    return body.get("data", [])


async def candles(inst: str, bar: str = "1D", limit: int = 120) -> list[Candle]:
    """Confirmed candles only, oldest first."""
    rows = await _get("/api/v5/market/candles", {"instId": inst, "bar": bar, "limit": str(limit)})
    out = [Candle(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[7] or 0)) for r in rows if len(r) > 8 and r[8] == "1"]
    out.sort(key=lambda x: x.ts)
    return out


async def last_price(inst: str) -> float:
    rows = await _get("/api/v5/market/ticker", {"instId": inst}, ttl=5)
    return float(rows[0]["last"])


async def instrument(inst: str) -> dict:
    rows = await _get("/api/v5/public/instruments", {"instType": "SWAP", "instId": inst}, ttl=3600)
    if not rows:
        raise KeyError(inst)
    r = rows[0]
    return {"ctVal": float(r["ctVal"]), "minSz": float(r["minSz"]), "lotSz": float(r["lotSz"]), "tickSz": float(r["tickSz"])}


async def ticker(inst: str) -> dict:
    rows = await _get("/api/v5/market/ticker", {"instId": inst}, ttl=3)
    r = rows[0]
    return {"last": float(r["last"]), "open24h": float(r.get("open24h") or 0)}


def fmt_price(x: float) -> str:
    return f"{x:,.2f}" if x >= 100 else (f"{x:.4f}" if x >= 0.01 else f"{x:.8f}")


def clear_cache(path_prefix: str = "") -> None:
    for k in [k for k in _cache if k[0].startswith(path_prefix)]:
        _cache.pop(k, None)


async def grid_min_investment(inst: str, lo: float, hi: float, n: int, lev: float) -> float | None:
    """OKX's own minimum margin (USDT) for a short contract grid (public endpoint). None when it cannot be read."""
    body = {"instId": inst, "algoOrdType": "contract_grid", "maxPx": f"{hi:.10g}", "minPx": f"{lo:.10g}", "gridNum": str(n),
            "runType": "1", "direction": "short", "lever": f"{lev:g}", "basePos": True}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(f"{BASE}/api/v5/tradingBot/grid/min-investment", json=body)
        d = r.json()
        if d.get("code") != "0":
            return None
        return float(d["data"][0]["minInvestmentData"][0]["amt"])
    except Exception:
        return None
