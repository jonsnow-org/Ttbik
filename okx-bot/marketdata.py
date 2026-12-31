"""Public OKX market data (no credentials). Small TTL cache so one engine tick serves every user."""
from __future__ import annotations

import math
import asyncio
import time
from dataclasses import dataclass

import httpx

import intelligence
import ws_feed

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


_gates: dict = {}


def _gate() -> asyncio.Semaphore:
    """One limiter per event loop."""
    loop = asyncio.get_running_loop()
    if loop not in _gates:
        _gates[loop] = asyncio.Semaphore(16)
    return _gates[loop]


_clients: dict = {}
_CANDLE_TTL = {"1D": 300.0, "1Dutc": 300.0, "4H": 120.0, "1H": 45.0}


def _http_client() -> httpx.AsyncClient:
    """One pooled keep-alive client per event loop (avoids fresh TLS handshakes on every public request)."""
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None or getattr(client, "is_closed", False):
        _clients.clear()
        client = _clients[loop] = httpx.AsyncClient(
            timeout=20.0,
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )
    return client


async def _request_json(path: str, params: dict) -> dict:
    """GET a public OKX JSON endpoint via the shared client, retrying transient transport errors and HTTP 429."""
    client = _http_client()
    last_exc: Exception | None = None
    for attempt in range(4):
        try:
            r = await client.get(BASE + path, params=params)
            if getattr(r, "status_code", 200) == 429 and attempt < 3:
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except httpx.TransportError as exc:
            last_exc = exc
            if attempt >= 2:
                raise
            await asyncio.sleep(0.3 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


async def _get(path: str, params: dict, ttl: float = 30.0) -> list:
    key = (path, tuple(sorted(params.items())))
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    async with _gate():                                    # OKX allows 40 candle requests per 2 s per address
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        data = (await _request_json(path, params)).get("data", [])
    _cache[key] = (time.time(), data)
    return data


async def get_ok(path: str, params: dict, ttl: float = 30.0) -> list:
    """Like _get, but an OKX error code raises instead of looking like an empty answer (so we never act on a failed lookup)."""
    key = ("ok", path, tuple(sorted(params.items())))
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    async with _gate():
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        body = await _request_json(path, params)
    if body.get("code") != "0":
        raise RuntimeError(f"okx {body.get('code')}: {body.get('msg')}")
    data = body.get("data", [])
    _cache[key] = (time.time(), data)
    return data


async def candles(inst: str, bar: str = "1D", limit: int = 120) -> list[Candle]:
    """Confirmed candles only, oldest first."""
    ttl = _CANDLE_TTL.get(bar, 30.0)
    rows = await _get("/api/v5/market/candles", {"instId": inst, "bar": bar, "limit": str(limit)}, ttl=ttl)
    out = [Candle(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[7] or 0)) for r in rows if len(r) > 8 and r[8] == "1"]
    out.sort(key=lambda x: x.ts)
    return out


_bulk: dict = {}


async def _bulk_get(path: str, params: dict) -> list:
    """Uncached public request on one shared connection, for the weekly scan of every perpetual (resmom.py)."""
    loop = asyncio.get_running_loop()
    client = _bulk.get(loop)
    if client is None:
        _bulk.clear()
        client = _bulk[loop] = httpx.AsyncClient(timeout=20)
    r = await client.get(BASE + path, params=params)
    r.raise_for_status()
    body = r.json()
    if body.get("code") != "0":
        raise RuntimeError(f"okx {body.get('code')}: {body.get('msg')}")
    return body.get("data", [])


async def swap_instruments() -> list:
    return await _bulk_get("/api/v5/public/instruments", {"instType": "SWAP"})


async def daily_utc(inst: str, limit: int) -> list[tuple[int, float, float]]:
    """(open time, close, quote volume) of confirmed UTC days."""
    rows = await _bulk_get("/api/v5/market/candles", {"instId": inst, "bar": "1Dutc", "limit": str(limit)})
    return [(int(r[0]), float(r[4]), float(r[7] or 0)) for r in rows if len(r) > 8 and r[8] == "1"]


async def last_price(inst: str) -> float:
    rows = await _get("/api/v5/market/ticker", {"instId": inst}, ttl=5)
    return float(rows[0]["last"])


async def instrument(inst: str) -> dict:
    rows = await _get("/api/v5/public/instruments", {"instType": "SWAP", "instId": inst}, ttl=3600)
    if not rows:
        raise KeyError(inst)
    r = rows[0]
    return {"ctVal": float(r["ctVal"]), "minSz": float(r["minSz"]), "lotSz": float(r["lotSz"]), "tickSz": float(r["tickSz"])}


async def spot_instrument(inst: str) -> dict:
    rows = await _get("/api/v5/public/instruments", {"instType": "SPOT", "instId": inst}, ttl=3600)
    if not rows:
        raise KeyError(inst)
    r = rows[0]
    return {"minSz": float(r["minSz"]), "lotSz": float(r["lotSz"]), "tickSz": float(r["tickSz"]), "base": r["baseCcy"]}


async def ticker(inst: str) -> dict:
    rows = await _get("/api/v5/market/ticker", {"instId": inst}, ttl=3)
    r = rows[0]
    return {"last": float(r["last"]), "open24h": float(r.get("open24h") or 0)}


def fmt_price(x: float) -> str:
    return f"{x:,.2f}" if x >= 100 else (f"{x:.4f}" if x >= 0.01 else f"{x:.8f}")


def clear_cache(path_prefix: str = "") -> None:
    for k in [k for k in _cache if k[0].startswith(path_prefix)]:
        _cache.pop(k, None)


async def grid_min_investment(inst: str, lo: float, hi: float, n: int, lev: float, direction: str = "short") -> float | None:
    """OKX's own minimum margin (USDT) for a contract grid (public endpoint). None when it cannot be read."""
    body = {"instId": inst, "algoOrdType": "contract_grid", "maxPx": f"{hi:.10g}", "minPx": f"{lo:.10g}", "gridNum": str(n),
            "runType": "1", "direction": direction, "lever": f"{lev:g}", "basePos": direction != "neutral"}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(f"{BASE}/api/v5/tradingBot/grid/min-investment", json=body)
        d = r.json()
        if d.get("code") != "0":
            return None
        return float(d["data"][0]["minInvestmentData"][0]["amt"])
    except Exception:
        return None


# A short rolling sample lets the decision engine detect abrupt open-interest contraction.
from collections import deque
_oi_samples: dict[str, deque] = {}


def seed_oi_samples(inst: str, samples: list[tuple[float, float]]) -> None:
    """Restore recent point-in-time OI samples after a process restart."""
    now = time.time()
    existing = list(_oi_samples.get(inst, ()))
    merged = {float(ts): float(value) for ts, value in existing
              if now - float(ts) <= 30 * 60 and float(value) > 0}
    for ts, value in samples:
        try:
            stamp, amount = float(ts), float(value)
        except (TypeError, ValueError):
            continue
        if 0 < amount and now - 30 * 60 <= stamp <= now + 5:
            merged[stamp] = amount
    _oi_samples[inst] = deque(sorted(merged.items())[-40:], maxlen=40)


def oi_change_10m_pct(inst: str, current_oi: float, now: float | None = None) -> float | None:
    """Compare with the latest retained observation at least ten minutes old."""
    now = time.time() if now is None else float(now)
    if not math.isfinite(current_oi) or current_oi <= 0:
        return None
    samples = _oi_samples.get(inst, ())
    eligible = [(ts, value) for ts, value in samples if ts <= now - 600 and value > 0]
    if not eligible:
        return None
    _, old = max(eligible, key=lambda item: item[0])
    return (current_oi / old - 1.0) * 100.0


async def warm_open_interest(insts) -> int:
    """Record one open-interest sample for every listed instrument, signal or not.

    The 10-minute OI filter needs a sample at least ten minutes old. Sampling only when a signal appears made every fresh
    signal (and every signal after a restart) wait ten minutes. One bulk request covers all swaps, so this never bursts
    into OKX's rate limit. Returns how many instruments were sampled; never raises."""
    wanted, sampled = set(insts), 0
    try:
        rows = await get_ok("/api/v5/public/open-interest", {"instType": "SWAP"}, ttl=30.0)
    except Exception:                                           # noqa: BLE001 - housekeeping must not stop the tick
        return 0
    now = time.time()
    for row in rows:
        inst = row.get("instId")
        if inst not in wanted:
            continue
        try:
            oi = float(row.get("oi") or 0.0)
        except (TypeError, ValueError):
            continue
        samples = _oi_samples.setdefault(inst, deque(maxlen=40))
        if oi > 0 and (not samples or now - samples[-1][0] >= 45):
            samples.append((now, oi))
            sampled += 1
    return sampled


def _near_mid_depth_usdt(levels: list, mid: float, ct_val: float, side: str,
                           band_bps: float = 10.0) -> float:
    """Quote-currency depth within a narrow band around mid, converted from swap contracts."""
    if mid <= 0 or ct_val <= 0:
        return 0.0
    total = 0.0
    for level in levels or []:
        try:
            px, size = float(level[0]), float(level[1])
        except (TypeError, ValueError, IndexError):
            continue
        if px <= 0 or size <= 0:
            continue
        within = px >= mid * (1 - band_bps / 10_000) if side == "bid" else px <= mid * (1 + band_bps / 10_000)
        if within:
            total += px * size * ct_val
    return total




async def settled_funding_history(inst: str, limit: int = 400) -> list[tuple[int, float]]:
    """Return confirmed, actually settled funding events from OKX public history.

    The history endpoint also exposes a predicted/current fundingRate in some responses;
    this collector deliberately accepts only realizedRate and never substitutes a forecast.
    """
    wanted = max(1, min(400, int(limit)))
    rows = await get_ok("/api/v5/public/funding-rate-history", {"instId": inst, "limit": str(wanted)}, ttl=300.0)
    out: dict[int, float] = {}
    cutoff = int(time.time() * 1000) - 90 * 86_400_000
    for row in rows or []:
        try:
            stamp = int(row["fundingTime"])
            raw = row.get("realizedRate")
            if raw is None or stamp < cutoff:
                continue
            rate = float(raw)
        except (KeyError, TypeError, ValueError):
            continue
        if stamp > 0 and math.isfinite(rate):
            out[stamp] = rate
    return sorted(out.items())

async def derivatives_context(inst: str) -> dict:
    """Funding, OI, spread and near-mid order-book depth from public OKX endpoints.

    Missing or malformed market microstructure data raises; the live signal path fails closed.
    Depth is a live snapshot, not a reconstructed historical order book.
    """
    import asyncio

    funding_rows, oi_rows, ticker_rows, book_rows = await asyncio.gather(
        get_ok("/api/v5/public/funding-rate", {"instId": inst}, ttl=20.0),
        get_ok("/api/v5/public/open-interest", {"instType": "SWAP", "instId": inst}, ttl=30.0),
        get_ok("/api/v5/market/ticker", {"instId": inst}, ttl=3.0),
        get_ok("/api/v5/market/books", {"instId": inst, "sz": "20"}, ttl=3.0),
    )
    if not funding_rows or not oi_rows or not ticker_rows or not book_rows:
        raise RuntimeError(f"OKX derivatives/order-book context unavailable for {inst}")

    funding = float(funding_rows[0].get("fundingRate") or 0.0)
    oi = float(oi_rows[0].get("oi") or 0.0)
    row = ticker_rows[0]
    bid, ask = float(row.get("bidPx") or 0.0), float(row.get("askPx") or 0.0)
    mid = (bid + ask) / 2 if bid > 0 and ask > 0 else 0.0
    spread_pct = (ask - bid) / mid if mid > 0 and ask >= bid else None

    info = await instrument(inst)
    ct_val = float(info["ctVal"])
    book = book_rows[0]
    bid_depth = _near_mid_depth_usdt(book.get("bids", []), mid, ct_val, "bid")
    ask_depth = _near_mid_depth_usdt(book.get("asks", []), mid, ct_val, "ask")
    depth_sum = bid_depth + ask_depth
    imbalance = (bid_depth - ask_depth) / depth_sum if depth_sum > 0 else None

    now = time.time()
    samples = _oi_samples.setdefault(inst, deque(maxlen=40))
    if oi > 0 and (not samples or now - samples[-1][0] >= 45):
        samples.append((now, oi))
    oi_change_pct = oi_change_10m_pct(inst, oi, now)

    live = ws_feed.snapshot(inst)
    return intelligence.apply_live({
        **(await microstructure_context(inst, live)),
        "instrument": inst,
        "funding_rate": funding,
        "open_interest": oi,
        "oi_change_10m_pct": oi_change_pct,
        "oi_sample_ts": int(samples[-1][0]) if samples else None,
        "spread_pct": spread_pct,
        "bid_depth_10bps_usdt": bid_depth,
        "ask_depth_10bps_usdt": ask_depth,
        "book_imbalance_10bps": imbalance,
        "book_timestamp": int(book.get("ts") or now * 1000),
        "sampled_at": int(now),
    }, live)


# ---------- microstructure (public endpoints; every one is optional) ----------
_book_tops: dict[str, deque] = {}
OFI_WINDOW = 20


def order_flow_imbalance(samples) -> float | None:
    """Cont-Kukanov-Stoikov order flow imbalance over successive (bid, bid_size, ask, ask_size) tops, in [-1, 1]."""
    flow = gross = 0.0
    rows = list(samples)
    for (pb, pbs, pa, pas), (b, bs, a, as_) in zip(rows, rows[1:]):
        e = (bs if b >= pb else 0.0) - (pbs if b <= pb else 0.0) - (as_ if a <= pa else 0.0) + (pas if a >= pa else 0.0)
        flow += e
        gross += abs(e)
    return flow / gross if gross > 0 else None


def taker_ratio(trades: list[dict]) -> float | None:
    """Share of recent volume that was buyer-initiated (cumulative volume delta as a ratio)."""
    buy = sell = 0.0
    for r in trades:
        size = float(r.get("sz") or 0.0)
        if r.get("side") == "buy":
            buy += size
        elif r.get("side") == "sell":
            sell += size
    return buy / (buy + sell) if buy + sell > 0 else None


async def microstructure_context(inst: str, live: dict | None = None) -> dict:
    """Optional fields only: an endpoint that fails leaves its field out, it never fails the caller."""
    out: dict = {}

    async def flow():
        out["taker_buy_ratio"] = taker_ratio(await get_ok("/api/v5/market/trades", {"instId": inst, "limit": "500"}, ttl=10.0))

    async def basis():
        mark = await get_ok("/api/v5/public/mark-price", {"instType": "SWAP", "instId": inst}, ttl=10.0)
        index = await get_ok("/api/v5/market/index-tickers", {"instId": inst.replace("-SWAP", "")}, ttl=10.0)
        m, i = float(mark[0]["markPx"]), float(index[0]["idxPx"])
        if m > 0 and i > 0:
            out["basis_pct"] = m / i - 1.0

    async def ratio():
        rows = await get_ok("/api/v5/rubik/stat/contracts/long-short-account-ratio-contract", {"instId": inst}, ttl=300.0)
        out["long_short_ratio"] = float(rows[0][1])

    async def ofi():
        book = (await get_ok("/api/v5/market/books", {"instId": inst, "sz": "1"}, ttl=1.0))[0]
        top = (float(book["bids"][0][0]), float(book["bids"][0][1]), float(book["asks"][0][0]), float(book["asks"][0][1]))
        samples = _book_tops.setdefault(inst, deque(maxlen=OFI_WINDOW))
        samples.append(top)
        if len(samples) >= 5:
            out["order_flow_imbalance"] = order_flow_imbalance(samples)

    async def safe(job):
        try:
            await job()
        except Exception:
            pass

    import asyncio
    jobs = [basis, ratio]
    if not intelligence.live_taker(live):          # the websocket already has it: skip the slower REST polls
        jobs.append(flow)
    if not intelligence.live_ofi(live):
        jobs.append(ofi)
    await asyncio.gather(*(safe(j) for j in jobs))
    return {k: v for k, v in out.items() if v is not None}
