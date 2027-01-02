"""Token-unlock short: sell a coin before a large scheduled unlock for insiders (RESEARCH.md 2027-01-01).

The rule is the tested one: a cliff of at least 5% of the circulating supply, at least half of it for the team and
investors; short three days before, leave seven days after, stop 30% away, no leverage. It first trades on paper. Real
Auto entries start by themselves once the paper results pass `ready`, and stop by themselves if they stop passing.
Schedules are DefiLlama's public dataset. The remote data only says when; the coins are the fixed list below.
"""
from __future__ import annotations

import asyncio
import json
import logging
import statistics
import time
from pathlib import Path

import httpx

from strategies.base import Signal, Strategy

log = logging.getLogger("unlock")

ID = "unlock"
DAY = 86_400_000
BOOK_KEY = "unlock_book_v1"
URL = "https://defillama-datasets.llama.fi/emissions/"
COINS: dict[str, str] = json.loads((Path(__file__).parent / "strategies" / "unlock_coins.json").read_text())

# ---- tested parameters
MIN_PCT, MIN_INSIDER = 0.05, 0.5
LEAD_DAYS, EXIT_DAYS = 3, 7
HOLD_DAYS = LEAD_DAYS + EXIT_DAYS
STOP = 0.30
ROUND_TRIP = 0.0014
# ---- automatic activation: measured on the paper trades only
MIN_TRADES, MIN_PF, WINDOW = 15, 1.3, 30
MAX_POSITIONS = 4
RISK = 0.0015                      # of the whole account
MIN_CONTRACT_RISK = 0.005          # the smallest exchange order may risk up to this

REFRESH_S = 7 * 86_400
STALE_S = 21 * 86_400              # no entry from a calendar older than this
RETRY_S = 3600
CHECK_S = 900                      # paper book is reviewed at most this often
OPEN_REASON, CLOSE_REASON = "token unlock", "token unlock window ended"


class TokenUnlockShort(Strategy):
    id = ID
    instruments = ()               # from the calendar
    bar = "1D"
    risk_per_trade = RISK
    max_leverage = 1.0             # a 30% stop: never borrowed exposure
    max_positions = MAX_POSITIONS

    def signal_from(self, inst, cs):
        return None


STRATEGY = TokenUnlockShort()


# ---------------------------------------------------------------- pure functions
def parse_events(doc: dict, sym: str, now_ms: int) -> list[dict]:
    """Qualifying cliff unlocks from one dataset file, from a little before now to four months ahead."""
    series: dict[int, float] = {}
    for part in (doc.get("documentedData") or {}).get("data") or []:
        for p in part.get("data") or []:
            series[int(p["timestamp"])] = series.get(int(p["timestamp"]), 0.0) + float(p.get("unlocked") or 0)
    stamps = sorted(series)
    out = []
    for event in (doc.get("metadata") or {}).get("unlockEvents") or []:
        ts = int(event.get("timestamp") or 0)
        if not now_ms // 1000 - 15 * 86_400 < ts < now_ms // 1000 + 120 * 86_400:
            continue
        cliffs = event.get("cliffAllocations") or []
        amount = sum(float(c.get("amount") or 0) for c in cliffs)
        before = [s for s in stamps if s < ts - 43_200]
        supply = series[before[-1]] if before else 0.0
        if amount <= 0 or supply <= 0 or amount / supply < MIN_PCT:
            continue
        insiders = sum(float(c.get("amount") or 0) for c in cliffs if c.get("category") in ("insiders", "privateSale"))
        if insiders / amount >= MIN_INSIDER:
            out.append({"sym": sym, "day": ts // 86_400, "pct": round(amount / supply, 4)})
    return out


def stats(trades: list[dict]) -> dict:
    rets = [t["ret"] for t in trades if t.get("ret") is not None][-WINDOW:]
    gains, losses = sum(r for r in rets if r > 0), -sum(r for r in rets if r < 0)
    return {"n": len(rets), "mean": statistics.fmean(rets) if rets else 0.0,
            "pf": gains / losses if losses else (99.0 if gains else 0.0)}


def ready(book: dict | None) -> bool:
    s = stats((book or {}).get("trades") or [])
    return s["n"] >= MIN_TRADES and s["mean"] > 0 and s["pf"] >= MIN_PF


def due(book: dict, now_ms: int) -> list[dict]:
    """Events whose entry day is today and whose coin has no paper trade still open."""
    today = now_ms // DAY
    busy = {t["sym"] for t in book.get("trades") or [] if t.get("ret") is None}
    out = []
    for e in sorted(book.get("events") or [], key=lambda e: (e["day"], e["sym"])):
        if e["day"] - LEAD_DAYS == today and e["sym"] not in busy:
            busy.add(e["sym"])
            out.append(e)
    return out


def paper_return(entry: float, exit_price: float, funding: float) -> float:
    """Short: price fall, minus fees and slippage, plus the funding a short receives (negative when it pays)."""
    return (entry - exit_price) / entry - ROUND_TRIP + funding


def signals(book: dict | None, now_ms: int) -> list[Signal]:
    """Real entries, only once the paper results pass and only on the entry day."""
    if not ready(book) or now_ms / 1000 - book.get("fetched", 0) > STALE_S:
        return []
    today = now_ms // DAY
    return [Signal(ID, f"{t['sym']}-USDT-SWAP", "short", t["entry"], t["entry"] * (1 + STOP), None, OPEN_REASON,
                   today * DAY)
            for t in book.get("trades") or [] if t.get("ret") is None and t["opened_day"] == today]


def expired(opened_ts: int, now_ms: int) -> bool:
    return now_ms // DAY - int(opened_ts) // DAY >= HOLD_DAYS


def note(book: dict | None) -> tuple[str, str]:
    s = stats((book or {}).get("trades") or [])
    if ready(book):
        return (f" بيع ما قبل فك التجميد: مفعّل (اجتاز المراقبة، معامل الربح {s['pf']:.2f}).",
                f" Pre-unlock short: active (passed the paper watch, profit factor {s['pf']:.2f}).")
    return (f" بيع ما قبل فك التجميد: تحت المراقبة بلا مال ({s['n']}/{MIN_TRADES} صفقة).",
            f" Pre-unlock short: paper watch only ({s['n']}/{MIN_TRADES} trades).")


# ---------------------------------------------------------------- state and background work
def book(store) -> dict:
    try:
        state = json.loads(store.meta_get(BOOK_KEY) or "{}")
    except ValueError:
        state = {}
    return state if isinstance(state, dict) else {}


def save(store, state: dict) -> None:
    state["trades"] = (state.get("trades") or [])[-200:]
    store.meta_set(BOOK_KEY, json.dumps(state, separators=(",", ":")))


async def fetch_calendar(now_ms: int) -> list[dict]:
    events, failed = [], 0
    async with httpx.AsyncClient(timeout=60.0) as client:
        for slug, sym in COINS.items():          # one file at a time: the container has little spare memory
            try:
                res = await client.get(URL + slug)
                res.raise_for_status()
                events += await asyncio.to_thread(lambda r=res, s=sym: parse_events(r.json(), s, now_ms))
            except Exception as exc:  # noqa: BLE001
                failed += 1
                log.info("unlock schedule %s failed: %s", slug, type(exc).__name__)
    if failed > len(COINS) // 4:
        raise RuntimeError(f"{failed} of {len(COINS)} unlock schedules failed")
    return events


async def update_paper(state: dict, md, now_ms: int) -> None:
    today = now_ms // DAY
    for trade in state.get("trades") or []:
        if trade.get("ret") is not None:
            continue
        inst = f"{trade['sym']}-USDT-SWAP"
        try:
            rows = [c for c in await md.candles(inst, "1H", 300) if c.ts >= trade["opened_ts"]]
            stop = trade["entry"] * (1 + STOP)
            hit = next((c for c in rows if c.h >= stop), None)
            if hit is not None:
                exit_price, exit_ts = max(stop, hit.o), hit.ts
            elif today - trade["opened_day"] >= HOLD_DAYS:
                exit_price, exit_ts = await md.last_price(inst), now_ms
            else:
                continue
            paid = getattr(md, "settled_funding_history", None)
            rates = await paid(inst) if paid else []
            trade["ret"] = paper_return(trade["entry"], exit_price,
                                        sum(r for ts, r in rates if trade["opened_ts"] < ts <= exit_ts))
        except Exception as exc:  # noqa: BLE001 - tried again on the next review
            log.warning("unlock paper %s: %s", inst, type(exc).__name__)
    if now_ms / 1000 - state.get("fetched", 0) > STALE_S:
        return
    for e in due(state, now_ms):
        try:
            price = await md.last_price(f"{e['sym']}-USDT-SWAP")
        except Exception:  # noqa: BLE001 - not listed or unavailable
            continue
        state.setdefault("trades", []).append({"sym": e["sym"], "event_day": e["day"], "opened_day": today,
                                               "opened_ts": now_ms, "entry": price, "ret": None})


async def refresh(store, md, now_ms: int) -> None:
    state = book(store)
    if now_ms / 1000 - state.get("fetched", 0) > REFRESH_S:
        state["events"] = await fetch_calendar(now_ms)
        state["fetched"] = now_ms // 1000
        log.info("unlock calendar: %s qualifying events", len(state["events"]))
    await update_paper(state, md, now_ms)
    save(store, state)


_task: asyncio.Task | None = None
_next_at = 0.0


def schedule(store, md, now_ms: int) -> None:
    """Review the paper book (and weekly the calendar) in the background. Never blocks the tick."""
    global _task, _next_at
    if not hasattr(md, "settled_funding_history") or (_task is not None and not _task.done()) or time.time() < _next_at:
        return
    _next_at = time.time() + CHECK_S

    async def run():
        global _next_at
        try:
            await refresh(store, md, now_ms)
        except Exception as exc:  # noqa: BLE001
            _next_at = time.time() + RETRY_S
            log.warning("unlock refresh failed: %s", exc)

    _task = asyncio.create_task(run())
