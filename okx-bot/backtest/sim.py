"""Bar-by-bar portfolio replay of a strategy with the bot's own risk rules. Deliberately pessimistic:

* a signal from a bar's close is filled at the NEXT bar's open (the bot acts after the close, never at the signal price);
* inside a bar the stop is checked before anything else; a gap through the stop fills at the open;
* position exits from `exit_for` on a bar's close are filled at the next open;
* every fill pays FEE_SIDE (taker fee + slippage), and open notional pays funding every bar (always charged, never credited);
* sizing is risk.size_trade on a FIXED allocation (what the bot does: the user's amount), with the global open-position cap.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import risk
from backtest.data import BAR_MS

FEE_SIDE = 0.0007            # 0.05% taker + 0.02% slippage per side (0.14% round trip, same as the bot's paper mode)
FUNDING_8H = 0.0001          # 0.01% per 8 hours, charged on all open notional


@dataclass
class Trade:
    inst: str
    side: str
    entry_ts: int
    entry: float
    notional: float
    stop: float
    exit_ts: int = 0
    exit: float = 0.0
    pnl: float = 0.0
    costs: float = 0.0
    reason: str = ""


@dataclass
class Result:
    trades: list = field(default_factory=list)
    equity: list = field(default_factory=list)      # (ts, equity marked at close)
    allocation: float = 1000.0


def _dir(side):
    return 1 if side == "long" else -1


def run(strategies, data: dict[str, list], *, allocation=1000.0, max_open=risk.MAX_OPEN_POSITIONS, start_ts=0, end_ts=None,
        fee_side=FEE_SIDE, gate=None) -> Result:
    """`strategies`: list of Strategy sharing one bar size. `data`: inst -> candles (that bar size).
    `gate(strategy, signal, ts)` may return a bool or `(allowed, risk_scale)`; this is used to replay the same BTC regime risk scale as the live engine."""
    bar = strategies[0].bar
    bar_ms = BAR_MS[bar]
    fund_per_bar = FUNDING_8H * bar_ms / (8 * 3_600_000)
    idx = {inst: {c.ts: i for i, c in enumerate(cs)} for inst, cs in data.items()}
    times = sorted({c.ts for cs in data.values() for c in cs})
    end_ts = end_ts or times[-1] + 1
    res = Result(allocation=allocation)
    realized = 0.0
    open_t: list[Trade] = []
    pending_entries: list = []        # (strategy, signal) to fill at next open
    pending_exits: dict[int, str] = {}  # id(trade) -> reason, fill at next open
    seen = set()
    last_close: dict[str, tuple[int, float]] = {}
    for ts in times:
        if ts >= end_ts:
            break
        active = ts >= start_ts
        # 1) fills at this bar's open
        for t in list(open_t):
            if id(t) in pending_exits:
                c = data[t.inst][idx[t.inst][ts]] if ts in idx[t.inst] else None
                if c is None:
                    continue
                realized += _close(t, c.o, ts, pending_exits.pop(id(t)), fee_side)
                open_t.remove(t)
                res.trades.append(t)
        for strat, sig, signal_risk_scale in pending_entries:
            if len(open_t) >= max_open or any(t.inst == sig.inst for t in open_t):
                continue
            if sum(1 for t in open_t if t.reason == strat.id) >= strat.max_positions:
                continue
            i = idx[sig.inst].get(ts)
            if i is None:
                continue
            o = data[sig.inst][i].o
            if (sig.side == "long" and o <= sig.stop) or (sig.side == "short" and o >= sig.stop):
                continue                                          # gapped through the stop before we could enter
            lev = min(strat.max_leverage, risk.MAX_LEVERAGE)
            open_risk = [{"notional": t.notional, "entry": t.entry, "stop": t.stop} for t in open_t]
            portfolio_budget = risk.remaining_portfolio_risk(allocation, open_risk, cost_fraction=2 * fee_side)
            signal_risk_scale = max(0.0, min(1.0, float(signal_risk_scale)))
            trade_budget = min(allocation * strat.risk_per_trade * signal_risk_scale, portfolio_budget)
            if trade_budget <= 0:
                continue
            gross_left = max(0.0, allocation * risk.MAX_GROSS_EXPOSURE_MULTIPLE
                             - sum(t.notional for t in open_t))
            notional, _ = risk.size_trade(
                allocation, o, sig.stop, trade_budget / allocation, lev, 0.0,
                sum(t.notional for t in open_t), max_total_notional=gross_left,
                cost_fraction=2 * fee_side,
            )
            if notional <= 0:
                continue
            t = Trade(sig.inst, sig.side, ts, o, notional, sig.stop, reason=strat.id)
            t.costs = notional * fee_side
            open_t.append(t)
        pending_entries = []
        # 2) intrabar stops, funding
        for t in list(open_t):
            i = idx[t.inst].get(ts)
            if i is None:
                continue
            c = data[t.inst][i]
            t.costs += t.notional * fund_per_bar
            hit = (t.side == "long" and c.l <= t.stop) or (t.side == "short" and c.h >= t.stop)
            if hit:
                px = min(t.stop, c.o) if t.side == "long" else max(t.stop, c.o)
                realized += _close(t, px, ts, "stop", fee_side)
                open_t.remove(t)
                pending_exits.pop(id(t), None)
                res.trades.append(t)
        # 3) close-of-bar decisions
        by_strat = {s.id: s for s in strategies}
        for t in open_t:
            s = by_strat.get(t.reason)
            i = idx[t.inst].get(ts)
            if s is None or i is None:
                continue
            ok, why = s.exit_for(t.side, t.entry_ts, t.entry, data[t.inst][max(0, i - 300):i + 1])
            if ok:
                pending_exits[id(t)] = why
        if active:
            for s in strategies:
                for inst in s.instruments:
                    i = idx.get(inst, {}).get(ts)
                    if i is None:
                        continue
                    sig = s.signal_from(inst, data[inst][max(0, i - 300):i + 1])
                    if sig and (s.id, inst, sig.bar_ts) not in seen:
                        seen.add((s.id, inst, sig.bar_ts))
                        if gate is None:
                            allowed, signal_risk_scale = True, 1.0
                        else:
                            verdict = gate(s, sig, ts)
                            if isinstance(verdict, tuple):
                                allowed, signal_risk_scale = bool(verdict[0]), float(verdict[1])
                            else:
                                allowed, signal_risk_scale = bool(verdict), 1.0
                        if allowed and signal_risk_scale > 0:
                            pending_entries.append((s, sig, signal_risk_scale))
        for inst in data:
            i = idx[inst].get(ts)
            if i is not None:
                last_close[inst] = (ts, data[inst][i].c)
        # 4) mark to market
        unreal = 0.0
        for t in open_t:
            i = idx[t.inst].get(ts)
            if i is not None:
                px = data[t.inst][i].c
                unreal += _dir(t.side) * (px - t.entry) / t.entry * t.notional - t.costs
        if active:
            res.equity.append((ts, allocation + realized + unreal))
    for t in open_t:                       # window end: close what is still open at the last close, so every result is a realised one
        ts_c, px = last_close.get(t.inst, (t.entry_ts, t.entry))
        realized += _close(t, px, ts_c, "window end", fee_side)
        res.trades.append(t)
    if open_t and res.equity:
        res.equity[-1] = (res.equity[-1][0], allocation + realized)
    return res


def _close(t: Trade, px: float, ts: int, reason: str, fee_side: float) -> float:
    t.exit_ts, t.exit = ts, px
    t.costs += t.notional * fee_side
    t.pnl = _dir(t.side) * (px - t.entry) / t.entry * t.notional - t.costs
    t.reason = f"{t.reason}:{reason}"
    return t.pnl


def metrics(res: Result) -> dict:
    tr = res.trades
    eq = [e for _, e in res.equity]
    if not eq:
        return {"trades": 0}
    peak, mdd = eq[0], 0.0
    for e in eq:
        peak = max(peak, e)
        mdd = max(mdd, (peak - e) / peak)
    wins = [t.pnl for t in tr if t.pnl > 0]
    losses = [-t.pnl for t in tr if t.pnl <= 0]
    rets = [(eq[i] - eq[i - 1]) / res.allocation for i in range(1, len(eq))]
    bar_ms = (res.equity[1][0] - res.equity[0][0]) if len(res.equity) > 1 else 86_400_000
    per_year = 365 * 86_400_000 / bar_ms
    mu = sum(rets) / len(rets) if rets else 0.0
    sd = math.sqrt(sum((r - mu) ** 2 for r in rets) / (len(rets) - 1)) if len(rets) > 1 else 0.0
    years = (res.equity[-1][0] - res.equity[0][0]) / (365 * 86_400_000) or 1e-9
    total = (eq[-1] - res.allocation) / res.allocation
    return {
        "trades": len(tr),
        "win_rate": round(len(wins) / len(tr), 3) if tr else None,
        "profit_factor": round(sum(wins) / sum(losses), 2) if losses and sum(losses) > 0 else (None if not wins else 99.0),
        "return_pct": round(100 * total, 1),
        "per_year_pct": round(100 * total / years, 1),
        "max_dd_pct": round(100 * mdd, 1),
        "sharpe": round(mu / sd * math.sqrt(per_year), 2) if sd > 0 else None,
        "avg_trade_pct_alloc": round(100 * sum(t.pnl for t in tr) / len(tr) / res.allocation, 2) if tr else None,
        "costs_pct_alloc": round(100 * sum(t.costs for t in tr) / res.allocation, 1),
        "longs": sum(1 for t in tr if t.side == "long"),
        "shorts": sum(1 for t in tr if t.side == "short"),
    }
