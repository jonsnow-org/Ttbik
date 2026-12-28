"""Automatic adoption of forward-proven risk factors into Auto.

A factor is adopted only when its paper book beats the baseline paper book on the SAME trades, and it is dropped again as soon
as it stops doing so. An adopted factor can only shrink a new entry (scale in [0, 1]); it never adds size, never closes a
position and has no exchange client. Rule fixed beforehand, nothing is tuned:

* at least MIN_MATCHED closed trades present in both books (a trade the factor skipped counts as 0 for the factor);
* the factor actually changed at least MIN_CHANGED of them (otherwise the books are copies and prove nothing);
* net P&L not lower AND drawdown not deeper than the baseline, with at least one of the two strictly better;
* net P&L over the latest RECENT matched trades not lower than the baseline's.
"""
from __future__ import annotations

import asyncio
import json
import logging

import forward_factors

log = logging.getLogger("okxbot.factor_adoption")

STATE_KEY = "okx_factor_adoption_v1"
MIN_MATCHED = 100
MIN_CHANGED = 10
RECENT = 50
MAX_AGE_MS = 30 * 60_000                 # a stale verdict adopts nothing
STRATEGIES = ("trend", "lottery", "momentum4h")   # the only strategies the factor books trade, so the only ones the evidence covers
SINGLE = {names[0]: book for book, names in forward_factors.FACTOR_BOOKS.items() if len(names) == 1}
NAMES_AR = {"mtf_trend": "توافق الأطر الزمنية", "basis": "فرق العقد عن السعر", "settled_funding": "رسوم التمويل",
            "liquidity_proxy": "السيولة", "l2_depth": "عمق دفتر الأوامر", "actual_slippage": "الانزلاق الفعلي",
            "recent_performance": "الأداء الأخير", "correlation_exposure": "ارتباط الصفقات"}


def _key(trade: dict) -> str:
    return str(trade.get("trade_id") or "").partition(":")[2]


def _drawdown(pnls: list[float]) -> float:
    total = peak = worst = 0.0
    for pnl in pnls:
        total += pnl
        peak = max(peak, total)
        worst = max(worst, peak - total)
    return worst


def judge(baseline: dict, book: dict) -> dict:
    """Compare one factor book with the baseline on matched trades only."""
    mine = {_key(t): t for t in book.get("closed", []) if t.get("factor_applied")}
    skipped = set(book.get("factor_skipped") or [])
    base, fact, changed = [], [], 0
    for trade in sorted(baseline.get("closed", []), key=lambda t: int(t.get("exit_ts") or 0)):
        key = _key(trade)
        if key in mine:
            fact.append(float(mine[key].get("net_pnl") or 0.0))
            changed += float(mine[key].get("adaptive_factor_scale", 1.0)) < 0.999999
        elif key in skipped:
            fact.append(0.0)
            changed += 1
        else:
            continue
        base.append(float(trade.get("net_pnl") or 0.0))
    net_b, net_f, dd_b, dd_f = sum(base), sum(fact), _drawdown(base), _drawdown(fact)
    adopted = (len(base) >= MIN_MATCHED and changed >= MIN_CHANGED
               and net_f >= net_b - 1e-9 and dd_f <= dd_b + 1e-9
               and (net_f > net_b + 1e-9 or dd_f < dd_b - 1e-9)
               and sum(fact[-RECENT:]) >= sum(base[-RECENT:]) - 1e-9)
    return {"matched": len(base), "changed": int(changed), "net_base": round(net_b, 6), "net_factor": round(net_f, 6),
            "dd_base": round(dd_b, 6), "dd_factor": round(dd_f, 6), "adopted": bool(adopted)}


def evaluate(store, books: dict, now_ms: int) -> dict:
    baseline = books.get("factor_baseline") or {}
    factors = {name: judge(baseline, books.get(book) or {}) for name, book in SINGLE.items()}
    state = {"updated_ms": int(now_ms), "factors": factors,
             "adopted": sorted(n for n, row in factors.items() if row["adopted"])}
    store.meta_set(STATE_KEY, json.dumps(state, separators=(",", ":")))
    return state


def _state(store) -> dict:
    try:
        data = json.loads(store.meta_get(STATE_KEY) or "{}")
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def adopted(store, now_ms: int) -> list[str]:
    state = _state(store)
    age = int(now_ms) - int(state.get("updated_ms") or 0)
    if age < 0 or age > MAX_AGE_MS:
        return []
    return [n for n in state.get("adopted") or [] if n in SINGLE]


def progress(store) -> tuple[list[str], int]:
    """(adopted factor names, matched trades of the most advanced factor) for the status screen."""
    state = _state(store)
    rows = state.get("factors") or {}
    return (list(state.get("adopted") or []), max((int(r.get("matched") or 0) for r in rows.values()), default=0))


async def _values(store, md, strategy, signal, now_ms: int, open_positions: list[dict], baseline_closed: list[dict],
                  allocation: float, share: float) -> dict:
    async def candles(inst, bar):
        try:
            return await md.candles(inst, bar, 180)
        except Exception:
            return []

    history, daily, four_hour = await asyncio.gather(
        candles(signal.inst, strategy.bar), candles(signal.inst, "1D"), candles(signal.inst, "4H"))
    loader = getattr(md, "derivatives_context", None)
    try:
        context = await loader(signal.inst) if loader else {}
    except Exception:
        context = {}
    daily_by_inst = {signal.inst: daily}
    for pos in open_positions:
        if pos["inst"] not in daily_by_inst:
            daily_by_inst[pos["inst"]] = await candles(pos["inst"], "1D")
    since = int(now_ms) - 90 * 86_400_000
    snapshots = {kind: store.research_snapshots(kind, since_ts=since, limit=10000)
                 for kind in ("market_context", "settled_funding", "execution_quality")}
    values = forward_factors.calculate_scales(
        strategy=strategy, signal=signal, decision_ts=forward_factors.decision_time(context, now_ms), history=history, daily=daily, four_hour=four_hour,
        context=context or {}, market_snapshots=snapshots["market_context"],
        funding_snapshots=snapshots["settled_funding"], execution_snapshots=snapshots["execution_quality"],
        baseline_closed=baseline_closed, open_positions=open_positions, daily_by_inst=daily_by_inst,
        allocation=allocation, share=share)
    return values


RED_FLAG = 0.75          # a factor this far below neutral vetoes a raised risk level


async def red_flag(store, md, strategy, signal, now_ms: int, *, open_positions: list[dict], baseline_closed: list[dict],
                   allocation: float, share: float) -> str | None:
    """Name of a factor warning against this entry, "unavailable" if they cannot be read, else None."""
    try:
        values = await _values(store, md, strategy, signal, now_ms, open_positions, baseline_closed, allocation, share)
    except Exception as exc:  # noqa: BLE001 - no reading means no raise
        log.warning("factor check unavailable for %s: %s", signal.inst, exc)
        return "unavailable"
    return next((n for n, v in values.items() if v is not None and v < RED_FLAG), None)


async def live_scale(store, md, strategy, signal, now_ms: int, *, open_positions: list[dict], baseline_closed: list[dict],
                     allocation: float, share: float) -> tuple[float, list[str]]:
    """Multiplier for a new Auto entry from the adopted factors; 1.0 (neutral) when none apply or evidence is missing."""
    names = adopted(store, now_ms)
    if not names or strategy.id not in STRATEGIES:
        return 1.0, []
    try:
        values = await _values(store, md, strategy, signal, now_ms, open_positions, baseline_closed, allocation, share)
        # The strictest adopted factor, not their product: each was proven alone, not stacked.
        available = [forward_factors.aggregate(values, (n,)) for n in names]
        return min(available, default=1.0), names
    except Exception as exc:  # noqa: BLE001 - an optional reduction must never break an entry path
        log.warning("factor overlay unavailable for %s/%s: %s", strategy.id, signal.inst, exc)
        return 1.0, []
