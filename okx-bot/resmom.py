"""Residual momentum: a weekly cross-sectional long/short sleeve of the Auto modes (RESEARCH.md 2026-12-30).

Each coin's daily log return minus its 60-day beta times the market return is the residual. The score is the 28-day sum
of residuals divided by their 30-day volatility. Once a week the four strongest of the 40 most liquid crypto perpetuals
are bought and the four weakest sold; a holding stays while it remains among the best eight on its side.

The parameters below are the tested ones. The book (targets) is shared by all users and kept in the store, so a restart
neither recomputes it nor loses the hysteresis. Candles are fetched in the background once a week and then dropped.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import statistics
import time
from array import array
from dataclasses import dataclass

from strategies.base import Signal, Strategy

log = logging.getLogger("resmom")

ID = "resmom"
DAY = 86_400_000
SUFFIX = "-USDT-SWAP"
STATE_KEY = "resmom_book_v1"

# ---- tested parameters
UNIVERSE = 40                 # most liquid coins by 30-day median quote volume
MARKET = 20                   # market factor: equal-weight mean of yesterday's 20 most liquid
MIN_AGE_DAYS = 90
MIN_LIQUIDITY = 2e6           # USDT per day
LIQ_N, LIQ_MIN = 30, 25
VOL_N, VOL_MIN = 30, 25
MARKET_CLIP = 0.5
BETA_N, BETA_MIN = 60, 48
MOM_N, MOM_MIN = 28, 22
IVOL_N, IVOL_MIN = 30, 24
PER_SIDE = 4
KEEP_WITHIN = 8               # hysteresis buffer: 2 x PER_SIDE
MIN_SCORED = 3 * PER_SIDE
EVERY_DAYS = 7
STOP_K, STOP_MIN, STOP_MAX = 3.0, 0.03, 0.50
COST_TOP10, COST_REST = 0.0014, 0.0020      # round-trip cost reserve used for sizing
EXCLUDED = frozenset({"SPACEX", "XAUT", "PAXG", "USDC", "USTC", "UST", "LUNC", "MNBTC", "BTTOLD", "TONCOIN", "FLEX"})
NOT_TRADED = frozenset({"LAB"})             # still ranked and part of the market factor, never held (as tested)

# The test averaged all seven weekdays. This is its first one: decide on Wednesday's UTC close, trade Thursday 00:00 UTC.
PHASE = 6
# residuals 30 + beta 60 + one lag + liquidity 30 days, plus slack
HISTORY_DAYS = 124
# The oldest market day needs the true age of coins listed up to 90 days before it.
FETCH_DAYS = IVOL_N + BETA_N + 1 + MIN_AGE_DAYS + EVERY_DAYS + 4
FETCH_GAP_S = 0.15            # at most about 7 requests a second, below OKX's 20 a second
FETCH_WORKERS = 3
MAX_FAILED_SHARE = 0.03
RETRY_S = 900
SETTLE_MS = 60_000            # let OKX confirm the bar that just closed
GATE_RETRY_S = 600
MIN_DEPTH = 500.0             # USDT within 10 bps; these orders are about 1 USDT on a 70 USDT account
DEPTH_MULTIPLE = 100.0
OPEN_REASON, CLOSE_REASON = "residual momentum rank", "residual momentum rebalance"
NOTE = (" الزخم المتبقي: محفظة أسبوعية (4 شراء و4 بيع) بمخاطرة 0.15% للمركز وسقف 1.2%، ومخاطرة الطرق الأخرى ×0.6.",
        " Residual momentum: weekly book (4 long, 4 short) at 0.15% risk per position, 1.2% cap; other methods at x0.6 risk.")


class ResidualMomentum(Strategy):
    id = ID
    instruments = ()          # the universe is recomputed every week; see book()
    bar = "1D"
    risk_per_trade = 0.0015   # of the whole account
    max_leverage = 3.0
    max_positions = 2 * PER_SIDE
    protection_profile = ID

    def signal_from(self, inst, cs):
        return None


STRATEGY = ResidualMomentum()


@dataclass
class ResSignal(Signal):
    dist: float = 0.0
    cost: float = COST_REST


# ---------------------------------------------------------------- pure maths
def _std(xs: list[float], need: int) -> float | None:
    if len(xs) < max(need, 2):
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def stop_distance(vol: float) -> float:
    return min(STOP_MAX, max(STOP_MIN, STOP_K * vol))


def last_closed_day(now_ms: int) -> int:
    return now_ms // DAY - 1


def rebalance_day(now_ms: int) -> int:
    """Epoch day of the latest decision bar that has closed."""
    d = last_closed_day(now_ms)
    return d - (d - PHASE) % EVERY_DAYS


def candidates(rows: list[dict], day: int) -> dict[str, int]:
    """Live crypto USDT perpetuals old enough to be ranked on `day` -> their listing day (0 if unknown)."""
    out = {}
    for r in rows or []:
        inst = str(r.get("instId") or "")
        coin = inst[:-len(SUFFIX)]
        if (not inst.endswith(SUFFIX) or coin.startswith("TEST") or coin in EXCLUDED
                or str(r.get("instCategory")) != "1" or r.get("state", "live") != "live"):
            continue
        try:
            listed = int(r.get("listTime") or 0) // DAY
        except (TypeError, ValueError):
            listed = 0
        if listed and day - listed < MIN_AGE_DAYS:
            continue
        out[inst] = listed
    return dict(sorted(out.items()))


class Series:
    """Closes and quote volumes of one coin on a fixed window of days; index 0 is `start`."""
    __slots__ = ("c", "v", "first", "born")

    def __init__(self, bars, start: int, n: int, older: bool = False):
        self.c, self.v, self.first = array("d", [math.nan]) * n, array("d", [math.nan]) * n, None
        self.born = 0
        earliest = None
        for ts, close, vol in bars:
            i = ts // DAY - start
            if earliest is None or i < earliest:
                earliest = i
            if 0 <= i < n and close > 0 and math.isfinite(close):
                self.c[i], self.v[i] = close, vol if math.isfinite(vol) else 0.0
                if self.first is None or i < self.first:
                    self.first = i
        if self.first is not None:
            # index of the first traded day; far in the past when the history goes back beyond what was fetched
            self.born = -10**6 if older else earliest
            for i in range(self.first + 1, n):
                if math.isnan(self.c[i]):
                    self.c[i], self.v[i] = self.c[i - 1], 0.0

    def ret(self, i: int) -> float | None:
        return math.log(self.c[i] / self.c[i - 1]) if self.first is not None and i > self.first else None

    def rets(self, i: int, n: int) -> list[float]:
        if self.first is None:
            return []
        return [math.log(self.c[k] / self.c[k - 1]) for k in range(max(self.first + 1, i - n + 1, 1), i + 1)]

    def liquidity(self, i: int) -> float | None:
        if self.first is None or i - self.born < MIN_AGE_DAYS:
            return None
        w = self.v[max(self.first, i - LIQ_N + 1):i + 1]
        if len(w) < LIQ_MIN:
            return None
        med = statistics.median(w)
        return med if med > MIN_LIQUIDITY else None


def ranking(panel: dict[str, Series], i: int) -> list[str]:
    rows = []
    for inst, s in panel.items():
        liq = s.liquidity(i)
        if liq is not None:
            rows.append((-liq, inst))
    rows.sort()
    return [inst for _, inst in rows]


def market(panel: dict[str, Series], lo: int, hi: int) -> dict[int, float]:
    out = {}
    for i in range(lo, hi + 1):
        xs = [max(-MARKET_CLIP, min(MARKET_CLIP, r)) for inst in ranking(panel, i - 1)[:MARKET]
              if (r := panel[inst].ret(i)) is not None]
        out[i] = sum(xs) / len(xs) if xs else 0.0
    return out


def beta(s: Series, mk: dict[int, float], i: int) -> float | None:
    lo = i - BETA_N + 1
    m_all = [mk[k] for k in range(lo, i + 1)]
    pairs = [(r, mk[k]) for k in range(lo, i + 1) if (r := s.ret(k)) is not None]
    n = len(pairs)
    if n < BETA_MIN:
        return None
    mm = sum(m_all) / len(m_all)
    var = sum((m - mm) ** 2 for m in m_all) / (len(m_all) - 1)
    if var <= 0:
        return None
    rx, mx = sum(p[0] for p in pairs) / n, sum(p[1] for p in pairs) / n
    return sum((r - rx) * (m - mx) for r, m in pairs) / (n - 1) / var


def score(s: Series, mk: dict[int, float], i: int) -> float | None:
    res = {}
    for k in range(i - max(MOM_N, IVOL_N) + 1, i + 1):
        r = s.ret(k)
        b = beta(s, mk, k - 1) if r is not None else None      # yesterday's beta
        if b is not None:
            res[k] = r - b * mk[k]
    ivol = _std([res[k] for k in range(i - IVOL_N + 1, i + 1) if k in res], IVOL_MIN)
    mom = [res[k] for k in range(i - MOM_N + 1, i + 1) if k in res]
    if not ivol or len(mom) < MOM_MIN:
        return None
    out = sum(mom) / ivol
    return out if math.isfinite(out) else None


def select(scores: dict[str, float], previous: dict[str, str]) -> dict[str, str]:
    """inst -> side. Holdings inside the buffer are kept first, then the best remaining fill the side."""
    if len(scores) < MIN_SCORED:
        return {}
    order = sorted(sorted(scores), key=lambda k: -scores[k])
    out = {}
    for side, arr in (("long", order), ("short", order[::-1])):
        keep = [k for k in arr[:KEEP_WITHIN] if previous.get(k) == side][:PER_SIDE]
        for k in arr:
            if len(keep) >= PER_SIDE:
                break
            if k not in keep:
                keep.append(k)
        out.update({k: side for k in keep})
    return out


def build_book(panel: dict[str, Series], day: int, previous: dict[str, str]) -> dict:
    """The week's targets from a panel whose last index is `day`."""
    i = HISTORY_DAYS - 1
    ranked = ranking(panel, i)
    rank = {inst: n + 1 for n, inst in enumerate(ranked)}
    uni = [inst for inst in ranked[:UNIVERSE] if inst[:-len(SUFFIX)] not in NOT_TRADED]
    span = max(MOM_N, IVOL_N)
    mk = market(panel, i - span - BETA_N + 1, i)
    scores = {}
    for inst in uni:
        v = score(panel[inst], mk, i)
        if v is not None:
            scores[inst] = v
    picks = select(scores, previous)
    asc = sorted(scores, key=lambda k: scores[k])
    prio = {k: abs((n + 1) / len(asc) - 0.5) for n, k in enumerate(asc)}
    targets = []
    for inst in sorted(picks, key=lambda k: (-prio[k], k)):
        s = panel[inst]
        vol = _std(s.rets(i, VOL_N), VOL_MIN)
        targets.append({"inst": inst, "side": picks[inst], "score": round(scores[inst], 4), "close": s.c[i],
                        "dist": stop_distance(vol) if vol is not None else None,
                        "cost": COST_TOP10 if rank[inst] <= 10 else COST_REST})
    return {"day": day, "vol_day": day, "scored": len(scores), "targets": targets}


# ---------------------------------------------------------------- sizing helpers
def leverage_for(dist: float, cap: float) -> int:
    """Isolated margin: keep liquidation at least about twice as far away as the stop."""
    return max(1, min(int(cap), int(0.5 / dist + 1e-9))) if dist > 0 else 1


def others(positions: list[dict]) -> list[dict]:
    return [p for p in positions if p.get("strategy") != ID]


def mine(positions: list[dict]) -> list[dict]:
    return [p for p in positions if p.get("strategy") == ID]


def signals(state: dict | None, now_ms: int) -> list[ResSignal]:
    """Standing entries for the current week's targets, at most one attempt per coin per day."""
    if not state or state.get("day") != rebalance_day(now_ms):
        return []
    d = last_closed_day(now_ms)
    if state.get("vol_day") != d:
        return []
    out = []
    for t in state.get("targets") or []:
        dist, px = t.get("dist"), float(t.get("close") or 0)
        if not dist or px <= 0:
            continue
        sign = 1 if t["side"] == "long" else -1
        out.append(ResSignal(ID, t["inst"], t["side"], px, px * (1 - sign * dist), None, OPEN_REASON, d * DAY,
                             dist=dist, cost=t.get("cost", COST_REST)))
    return out


def should_exit(state: dict | None, pos: dict) -> bool:
    """Only a book decided after the entry can close it; a missing book never does."""
    if not state or (int(state.get("day", 0)) + 1) * DAY <= int(pos["opened_ts"]):
        return False
    return not any(t["inst"] == pos["inst"] and t["side"] == pos["side"] for t in state.get("targets") or [])


# ---------------------------------------------------------------- state and background refresh
_cache: dict = {"raw": None, "state": None}
_task: asyncio.Task | None = None
_retry_at = 0.0
_gate_wait: dict[tuple[str, str], float] = {}


def book(store) -> dict | None:
    raw = store.meta_get(STATE_KEY)
    if not raw:
        return None
    if raw != _cache["raw"]:
        try:
            state = json.loads(raw)
        except ValueError:
            state = None
        _cache.update(raw=raw, state=state if isinstance(state, dict) and "day" in state else None)
    return _cache["state"]


def save(store, state: dict) -> None:
    store.meta_set(STATE_KEY, json.dumps(state, separators=(",", ":")))


def allowed(store, inst: str) -> bool:
    state = book(store)
    return bool(state) and any(t["inst"] == inst for t in state.get("targets") or [])


async def _fetch(fetch, insts: list[str], limit: int) -> tuple[dict, list[str]]:
    got, failed, queue = {}, [], iter(insts)

    async def worker():
        for inst in queue:
            for attempt in range(3):
                await asyncio.sleep(FETCH_GAP_S * FETCH_WORKERS)
                try:
                    got[inst] = await fetch(inst, limit)
                    break
                except Exception as exc:  # noqa: BLE001
                    if attempt == 2:
                        failed.append(inst)
                        log.info("resmom candles %s failed: %s", inst, exc)
                    else:
                        await asyncio.sleep(FETCH_GAP_S * 10)

    await asyncio.gather(*(worker() for _ in range(FETCH_WORKERS)))
    return got, failed


def _compute(data: dict, day: int, previous: dict) -> dict:
    start = day - HISTORY_DAYS + 1
    panel = {}
    for inst, bars in data.items():
        if any(b[0] // DAY == day for b in bars):
            older = min(b[0] for b in bars) // DAY <= day - (FETCH_DAYS - EVERY_DAYS - 2)
            panel[inst] = Series(bars, start, HISTORY_DAYS, older)
    return build_book(panel, day, previous)


async def refresh(store, md, now_ms: int) -> dict:
    state = book(store)
    day, today = rebalance_day(now_ms), last_closed_day(now_ms)
    if not state or state["day"] != day:
        insts = candidates(await md.swap_instruments(), day)
        if len(insts) < MIN_SCORED:
            raise RuntimeError("too few instruments listed")
        data, failed = await _fetch(md.daily_utc, list(insts), FETCH_DAYS)
        if len(failed) > MAX_FAILED_SHARE * len(insts):
            raise RuntimeError(f"{len(failed)} of {len(insts)} candle requests failed")
        if not any(b[0] // DAY == day for bars in data.values() for b in bars):
            raise RuntimeError("decision bar not available yet")
        previous = {t["inst"]: t["side"] for t in (state or {}).get("targets") or []}
        state = await asyncio.to_thread(_compute, data, day, previous)
        if state["scored"] < MIN_SCORED:
            raise RuntimeError(f"only {state['scored']} coins could be scored")
        if today > day:
            _update_vol(state, data, today)
        save(store, state)
        log.info("resmom book %s: %s", day, ", ".join(f"{t['side']} {t['inst']}" for t in state["targets"]))
        return state
    if state.get("vol_day") != today:
        insts = [t["inst"] for t in state["targets"]]
        data, failed = await _fetch(md.daily_utc, insts, VOL_N + 3)
        if failed:
            live = {r.get("instId") for r in await md.swap_instruments() if r.get("state", "live") == "live"}
            if any(inst in live for inst in failed):
                raise RuntimeError("daily volatility refresh failed")
        if data and not any(b[0] // DAY == today for bars in data.values() for b in bars):
            raise RuntimeError("latest daily bar not available yet")
        state = json.loads(json.dumps(state))
        _update_vol(state, data, today)
        save(store, state)
    return state


def _update_vol(state: dict, data: dict, today: int) -> None:
    n = VOL_N + 1
    state["vol_day"] = today
    for t in state["targets"]:
        bars = data.get(t["inst"]) or []
        if not any(b[0] // DAY == today for b in bars):
            t["dist"] = None                     # delisted or no fresh bar: no entry today
            continue
        s = Series(bars, today - n + 1, n)
        vol = _std(s.rets(n - 1, VOL_N), VOL_MIN)
        t["close"], t["dist"] = s.c[n - 1], (stop_distance(vol) if vol is not None else None)


def schedule(store, md, now_ms: int) -> None:
    """Start the weekly (or daily volatility) refresh in the background when it is due. Never blocks the tick."""
    global _task
    if not hasattr(md, "daily_utc") or (_task is not None and not _task.done()) or time.time() < _retry_at:
        return
    if now_ms % DAY < SETTLE_MS:
        return
    state = book(store)
    if state and state["day"] == rebalance_day(now_ms) and state.get("vol_day") == last_closed_day(now_ms):
        return

    async def run():
        global _retry_at
        try:
            await refresh(store, md, now_ms)
        except Exception as exc:  # noqa: BLE001 - open positions keep their stops; entries wait
            _retry_at = time.time() + RETRY_S
            log.warning("resmom refresh failed: %s", exc)

    _task = asyncio.create_task(run())


async def flush() -> None:
    if _task is not None and not _task.done():
        await _task


async def entry_gate(md, sig, notional: float = 0.0) -> str:
    """'' when the market is fit to enter. The usual spread, funding and OI checks apply. Depth must cover the order
    100 times (at least 500 USDT, never more than the usual floor). The soft microstructure scaling was not part of
    the test and the size already follows volatility."""
    ctx_fn = getattr(md, "derivatives_context", None)
    if ctx_fn is None:
        return ""
    key = (sig.inst, sig.side)
    if time.time() < _gate_wait.get(key, 0.0):
        return "waiting"
    import intelligence
    try:
        ctx = await ctx_fn(sig.inst)
        hard = {k: ctx.get(k) for k in ("funding_rate", "spread_pct", "oi_change_10m_pct",
                                        "bid_depth_10bps_usdt", "ask_depth_10bps_usdt")}
        side_key = "ask_depth_10bps_usdt" if sig.side == "long" else "bid_depth_10bps_usdt"
        need = min(intelligence.MIN_NEAR_BOOK_DEPTH_USDT, max(MIN_DEPTH, DEPTH_MULTIPLE * notional))
        if hard[side_key] is not None and math.isfinite(float(hard[side_key])) and float(hard[side_key]) >= need:
            hard[side_key] = max(float(hard[side_key]), intelligence.MIN_NEAR_BOOK_DEPTH_USDT)
        if hard["oi_change_10m_pct"] is None:
            hard["oi_change_10m_pct"] = 0.0      # coins outside the warm-up list have no 10-minute history
        ok, _, why = intelligence.evaluate_derivatives_signal(sig.side, hard)
    except Exception:  # noqa: BLE001
        ok, why = False, "market_context_unavailable"
    if ok:
        _gate_wait.pop(key, None)
        return ""
    if len(_gate_wait) > 64:
        _gate_wait.clear()
    _gate_wait[key] = time.time() + GATE_RETRY_S
    return why
