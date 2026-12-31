"""Mixed-timeframe portfolio research with conservative OHLCV execution assumptions.

No credentials, account access or orders are used. Copy-trader and native OKX grid
sleeves are excluded until timestamped historical snapshots exist; this module never
fabricates their past signals.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field

import quant
import regime
import risk
from backtest.data import BAR_MS
from marketdata import Candle
from strategies.base import Strategy

DAY = BAR_MS["1D"]
EIGHT_HOURS = 8 * 3_600_000
TAKER_FEE_BPS = 5.0
MAX_SPREAD_BPS = 20.0
MAX_IMPACT_BPS = 35.0
BASE_IMPACT_BPS = 8.0
RANGE_TO_SPREAD = 0.05
MAX_PARTICIPATION = 0.01
MIN_FILL_RATIO = 0.25
FUNDING_8H = 0.0001
CASH_RESERVE = 0.20
MAX_SINGLE = 0.50
CURRENT_AUTO_CORE_WEIGHTS = {"trend": 0.50, "lottery": 0.08}
PRO_AUTO_CANDIDATE_WEIGHTS = {"trend": 0.34, "momentum4h": 0.34, "lottery": 0.12}
LIQUIDITY_STRESS_PARTICIPATION = 0.000005  # 0.0005% of trailing quote volume: severe thin-market stress


@dataclass
class Trade:
    strategy: str
    inst: str
    bar: str
    side: str
    entry_ts: int
    entry: float
    notional: float
    stop: float
    sleeve_share: float
    fill_ratio: float
    entry_slip_bps: float
    fees: float = 0.0
    funding: float = 0.0
    funding_actual_events: int = 0
    funding_fallback_events: int = 0
    exit_ts: int = 0
    exit_price: float = 0.0
    exit_slip_bps: float = 0.0
    pnl: float = 0.0
    reason: str = ""


@dataclass
class Result:
    allocation: float = 1000.0
    trades: list[Trade] = field(default_factory=list)
    equity: list[tuple[int, float]] = field(default_factory=list)
    daily_strategy_pnl: dict[str, dict[str, float]] = field(default_factory=dict)
    stats: dict = field(default_factory=dict)


@dataclass
class _Open:
    trade: Trade
    mark: float
    next_funding_ts: int
    trail: float | None = None     # ratcheted exchange stop; risk budgeting keeps the initial stop


def allocate_sleeves(active: list[str], weights: dict[str, float]) -> dict[str, float]:
    """Dynamic active-sleeve allocation, capped per sleeve and preserving the cash reserve."""
    raw = {s: max(0.0, float(weights.get(s, 0.0))) for s in dict.fromkeys(active)}
    raw = {s: v for s, v in raw.items() if v > 0}
    total = sum(raw.values())
    if total <= 0:
        return {}
    scale = min(1.0, (1.0 - CASH_RESERVE) / total)
    return {s: min(MAX_SINGLE, math.floor(v * scale * 10_000) / 10_000) for s, v in raw.items()}


def _avg_volume(rows: list[Candle], idx: int, lookback: int = 20) -> float:
    sample = [max(0.0, c.vq) for c in rows[max(0, idx - lookback + 1):idx + 1] if math.isfinite(c.vq)]
    return sum(sample) / len(sample) if sample else 0.0


def _cost_bps(reference: Candle, notional: float, avg_volume: float, stress: bool,
              participation: float = MAX_PARTICIPATION) -> tuple[float, float]:
    """Spread proxy and market impact use only the last candle completed before the order."""
    mid = max(reference.c, 1e-12)
    range_bps = max(0.0, (reference.h - reference.l) / mid * 10_000.0)
    spread_half = min(MAX_SPREAD_BPS / 2, max(0.5, range_bps * RANGE_TO_SPREAD / 2))
    try:
        participation = float(participation)
    except (TypeError, ValueError):
        participation = MAX_PARTICIPATION
    if not math.isfinite(participation) or participation <= 0:
        participation = MAX_PARTICIPATION
    participation = min(participation, 0.05)
    capacity = max(avg_volume * participation, 1.0)
    impact = min(MAX_IMPACT_BPS, BASE_IMPACT_BPS * math.sqrt(max(0.0, notional) / capacity))
    if stress:
        spread_half = min(MAX_SPREAD_BPS, spread_half * 1.5)
        impact = min(2 * MAX_IMPACT_BPS, impact * 1.75)
        fee = 7.0
    else:
        fee = TAKER_FEE_BPS
    return fee, spread_half + impact


def _slipped(px: float, side: str, entry: bool, bps: float) -> float:
    buy = (side == "long" and entry) or (side == "short" and not entry)
    factor = 1.0 + bps / 10_000 if buy else 1.0 - bps / 10_000
    return max(1e-12, px * factor)


def _corr(x: list[float], y: list[float]) -> float | None:
    if len(x) < 3 or len(x) != len(y):
        return None
    mx, my = sum(x) / len(x), sum(y) / len(y)
    dx, dy = [a - mx for a in x], [b - my for b in y]
    vx, vy = sum(a * a for a in dx), sum(b * b for b in dy)
    return sum(a * b for a, b in zip(dx, dy)) / math.sqrt(vx * vy) if vx > 1e-18 and vy > 1e-18 else None


def metrics(res: Result) -> dict:
    trades, eq = res.trades, [v for _, v in res.equity]
    wins = sum(max(0.0, t.pnl) for t in trades)
    losses = -sum(min(0.0, t.pnl) for t in trades)
    peak, dd = res.allocation, 0.0
    for value in eq:
        peak = max(peak, value)
        dd = max(dd, (peak - value) / peak if peak > 0 else 0.0)
    returns = [eq[i] / eq[i - 1] - 1 for i in range(1, len(eq)) if eq[i - 1] > 0]
    intervals = [res.equity[i][0] - res.equity[i - 1][0] for i in range(1, len(res.equity))]
    ppy = 365.25 * DAY / (sum(intervals) / len(intervals)) if intervals else 365.25
    mean = sum(returns) / len(returns) if returns else 0.0
    sd = math.sqrt(sum((x - mean) ** 2 for x in returns) / max(1, len(returns) - 1)) if len(returns) > 1 else 0.0
    downside = math.sqrt(sum(min(0.0, x) ** 2 for x in returns) / len(returns)) if returns else 0.0
    total = (eq[-1] - res.allocation) / res.allocation if eq and res.allocation else 0.0
    years = (res.equity[-1][0] - res.equity[0][0]) / (365.25 * DAY) if len(eq) > 1 else 0.0
    annual = (1 + total) ** (1 / years) - 1 if years > 0 and total > -1 else (total / years if years > 0 else 0.0)
    by_strategy: dict[str, dict] = {}
    for sid in sorted({t.strategy for t in trades}):
        rows = [t for t in trades if t.strategy == sid]
        gw = sum(max(0.0, t.pnl) for t in rows)
        gl = -sum(min(0.0, t.pnl) for t in rows)
        by_strategy[sid] = {
            "trades": len(rows), "wins": sum(t.pnl > 0 for t in rows),
            "net_pnl": round(sum(t.pnl for t in rows), 4),
            "profit_factor": round(gw / gl, 4) if gl > 0 else None,
            "expectancy": round(sum(t.pnl for t in rows) / len(rows), 6),
            "avg_fill_ratio": round(sum(t.fill_ratio for t in rows) / len(rows), 4),
        }
    day_keys = sorted({d for group in res.daily_strategy_pnl.values() for d in group})
    corr = {}
    for a in sorted(res.daily_strategy_pnl):
        corr[a] = {}
        for b in sorted(res.daily_strategy_pnl):
            x = [res.daily_strategy_pnl[a].get(d, 0.0) for d in day_keys]
            y = [res.daily_strategy_pnl[b].get(d, 0.0) for d in day_keys]
            corr[a][b] = _corr(x, y)
    total_fees = sum(t.fees for t in trades)
    total_funding = sum(t.funding for t in trades)
    actual_funding_events = sum(t.funding_actual_events for t in trades)
    fallback_funding_events = sum(t.funding_fallback_events for t in trades)
    total_slippage = sum(t.notional * (t.entry_slip_bps + t.exit_slip_bps) / 10_000 for t in trades)
    return {
        "trades": len(trades), "wins": sum(t.pnl > 0 for t in trades),
        "win_rate": round(sum(t.pnl > 0 for t in trades) / len(trades), 4) if trades else None,
        "profit_factor": round(wins / losses, 4) if losses > 0 else None,
        "expectancy": round(sum(t.pnl for t in trades) / len(trades), 6) if trades else 0.0,
        "net_pnl": round(sum(t.pnl for t in trades), 4),
        "return_pct": round(total * 100, 4), "annualized_return_pct": round(annual * 100, 4),
        "max_drawdown_pct": round(dd * 100, 4),
        "sharpe": round(mean / sd * math.sqrt(ppy), 4) if sd > 0 else None,
        "sortino": round(mean / downside * math.sqrt(ppy), 4) if downside > 0 else None,
        "calmar": round(annual / dd, 4) if dd > 0 else None,
        "fees": round(total_fees, 4), "estimated_slippage": round(total_slippage, 4),
        "funding_cost": round(total_funding, 4),
        "actual_funding_events": actual_funding_events,
        "conservative_fallback_funding_events": fallback_funding_events,
        "partial_fills": sum(t.fill_ratio < 0.999 for t in trades),
        "avg_fill_ratio": round(sum(t.fill_ratio for t in trades) / len(trades), 4) if trades else None,
        "liquidity_rejections": res.stats.get("liquidity_rejections", 0),
        "risk_rejections": res.stats.get("risk_rejections", 0),
        "stale_signal_rejections": res.stats.get("stale_signal_rejections", 0),
        "daily_loss_halts": res.stats.get("daily_loss_halts", 0),
        "max_open_positions": res.stats.get("max_open_positions", 0),
        "by_strategy": by_strategy, "daily_strategy_correlation": corr,
    }


def run_auto_core(strategies: list[Strategy], data: dict[str, dict[str, list[Candle]]], *,
                  allocation: float = 1000.0, start_ts: int = 0, end_ts: int | None = None,
                  weights: dict[str, float] | None = None, stress: bool = False,
                  participation: float = MAX_PARTICIPATION, funding_rate: float = FUNDING_8H,
                  funding_history: dict[str, dict[int, float | None]] | None = None,
                  overlay: "Overlay | None" = None, entry_gate=None, factor_gate=None,
                  profit_lock: tuple[float, float] | dict | None = None, lock_intrabar: bool = False,
                  drawdown_brake: bool = False, compound: bool = False, auto_level: bool = False, auto_needs_wins: int = 0) -> Result:
    """Replay 1D/4H strategies through one risk budget and common execution ledger.

    Observed funding records use the exact OKX settlement timestamp and *realizedRate*
    (positive rates charge longs and credit shorts). The fallback cadence is inferred
    per instrument from observed settlement timestamps; with no observations it defaults
    to 8h. Unobserved periods are charged a conservative one-sided cost.
    """
    if allocation <= 0:
        raise ValueError("allocation must be positive")
    try:
        execution_participation = float(participation)
    except (TypeError, ValueError):
        execution_participation = MAX_PARTICIPATION
    if not math.isfinite(execution_participation) or not 0 < execution_participation <= 0.05:
        execution_participation = MAX_PARTICIPATION
    result = Result(allocation=allocation)
    if not strategies:
        return result

    series: dict[tuple[str, str], list[Candle]] = {}
    open_bars: dict[tuple[str, str], dict[int, Candle]] = {}
    index: dict[tuple[str, str], dict[int, int]] = {}
    closes: dict[int, list[tuple[str, str, int, Candle]]] = defaultdict(list)
    events = set()
    for strat in strategies:
        for inst in strat.instruments:
            rows = data.get(strat.bar, {}).get(inst, [])
            if not rows:
                continue
            key = (strat.bar, inst)
            series[key] = rows
            open_bars[key] = {c.ts: c for c in rows}
            index[key] = {c.ts: i for i, c in enumerate(rows)}
            for i, c in enumerate(rows):
                end = c.ts + BAR_MS[strat.bar]
                closes[end].append((strat.bar, inst, i, c))
                events.add(end)
    # Build instrument-specific settlement schedules. OKX may adjust a swap's
    # interval; infer its recent cadence from observed fundingTime gaps. Exact observed
    # events are retained; fallback events are generated only outside the observed window.
    market_events = set(events)
    if not market_events:
        return result
    market_start, market_end = min(market_events), max(market_events)
    funding_history = funding_history or {}
    fallback_funding_events: dict[str, set[int]] = {}
    all_funding_instruments = {inst for strat in strategies for inst in strat.instruments}
    for inst in all_funding_instruments:
        rates = funding_history.get(inst, {}) or {}
        observed_times = sorted(int(ts) for ts in rates)
        if len(observed_times) >= 2:
            gaps = [b - a for a, b in zip(observed_times, observed_times[1:]) if b > a]
            interval = int(sorted(gaps)[len(gaps) // 2]) if gaps else EIGHT_HOURS
            interval = max(60 * 60_000, min(24 * 60 * 60_000, interval))
            anchor = observed_times[0]
            first_observed, last_observed = observed_times[0], observed_times[-1]
            first_k = math.floor((market_start - anchor) / interval)
            last_k = math.ceil((market_end - anchor) / interval)
            fallback = {
                anchor + k * interval for k in range(first_k, last_k + 1)
                if market_start <= anchor + k * interval <= market_end
                and (anchor + k * interval < first_observed or anchor + k * interval > last_observed)
            }
            # A history row with no realizedRate still records a settlement timestamp;
            # the position loop will charge a conservative fallback for that row.
        elif observed_times:
            anchor = observed_times[0]
            first_observed, last_observed = observed_times[0], observed_times[-1]
            first_k = math.floor((market_start - anchor) / EIGHT_HOURS)
            last_k = math.ceil((market_end - anchor) / EIGHT_HOURS)
            fallback = {
                anchor + k * EIGHT_HOURS for k in range(first_k, last_k + 1)
                if market_start <= anchor + k * EIGHT_HOURS <= market_end
                and (anchor + k * EIGHT_HOURS < first_observed or anchor + k * EIGHT_HOURS > last_observed)
            }
        else:
            first_k = math.ceil(market_start / EIGHT_HOURS)
            last_k = math.floor(market_end / EIGHT_HOURS)
            fallback = {k * EIGHT_HOURS for k in range(first_k, last_k + 1)}
        fallback_funding_events[inst] = fallback
        events.update(ts for ts in observed_times if market_start <= ts <= market_end)
        events.update(fallback)
    times = sorted(t for t in events if t >= start_ts and (end_ts is None or t < end_ts))
    if not times:
        return result

    positions: list[_Open] = []
    last_bar_cache: dict[tuple[str, str], tuple[Candle, float]] = {}
    realized = 0.0
    peak = allocation
    day_anchor = allocation
    active_day = ""
    marks: dict[str, float] = {}
    daily_pnl: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    stats = result.stats
    stats.update({"liquidity_rejections": 0, "risk_rejections": 0, "stale_signal_rejections": 0,
                  "daily_loss_halts": 0, "portfolio_kill_halts": 0, "max_open_positions": 0})
    halted_day = ""
    kill_halted = False
    daily_btc_rows = data.get("1D", {}).get("BTC-USDT-SWAP", [])
    daily_close_times = [c.ts + DAY for c in daily_btc_rows]
    regime_cache = {}

    def close_pos(pos: _Open, raw_px: float, ts: int, reason: str, ref: Candle | None, avg_vol: float) -> None:
        nonlocal realized
        tr = pos.trade
        fee_bps, slip_bps = _cost_bps(
            ref or Candle(ts, raw_px, raw_px, raw_px, raw_px, 0),
            tr.notional, avg_vol, stress, execution_participation,
        )
        px = _slipped(raw_px, tr.side, False, slip_bps)
        tr.exit_ts, tr.exit_price, tr.exit_slip_bps, tr.exit_reason = ts, px, slip_bps, reason
        tr.fees += tr.notional * fee_bps / 10_000
        tr.pnl = (1 if tr.side == "long" else -1) * (px - tr.entry) / tr.entry * tr.notional - tr.fees - tr.funding
        realized += tr.pnl
        daily_pnl[tr.strategy][str(ts // DAY)] += tr.pnl
        result.trades.append(tr)
        positions.remove(pos)

    for ts in times:
        closed = closes.get(ts, [])
        closed_lookup = {(b, inst): (idx, c) for b, inst, idx, c in closed}
        for bar, inst, idx, candle in closed:
            key = (bar, inst)
            last_bar_cache[key] = (candle, _avg_volume(series[key], idx))
        # First reconcile funding, stops and strategy exits from completed bars.
        for pos in list(positions):
            tr = pos.trade
            inst_rates = funding_history.get(tr.inst, {}) or {}
            if ts in inst_rates and inst_rates[ts] is not None and ts > tr.entry_ts:
                settled_rate = float(inst_rates[ts])
                tr.funding += tr.notional * settled_rate * (1 if tr.side == "long" else -1)
                tr.funding_actual_events += 1
            elif (ts in fallback_funding_events.get(tr.inst, set())
                  or (ts in inst_rates and inst_rates[ts] is None)) and ts > tr.entry_ts:
                # Missing/expired realized data uses a one-sided cost regardless of direction.
                tr.funding += tr.notional * funding_rate
                tr.funding_fallback_events += 1
            pair = (tr.bar, tr.inst)
            hit_data = closed_lookup.get(pair)
            if not hit_data:
                continue
            idx, candle = hit_data
            marks[tr.inst] = candle.c
            stop_px = tr.stop if pos.trail is None else pos.trail
            hit = (tr.side == "long" and candle.l <= stop_px) or (tr.side == "short" and candle.h >= stop_px)
            avg_vol = _avg_volume(series[pair], idx)
            if hit:
                raw = min(stop_px, candle.o) if tr.side == "long" else max(stop_px, candle.o)
                # A stop may have fired before this candle was complete. Price its
                # spread/impact from the previous completed candle to avoid look-ahead.
                prior_idx = max(0, idx - 1)
                prior_bar = series[pair][prior_idx]
                prior_volume = _avg_volume(series[pair], prior_idx)
                close_pos(pos, raw, ts, "stop", prior_bar, prior_volume)
                continue
            strat = next((s for s in strategies if s.id == tr.strategy), None)
            history = series[pair][max(0, idx - 299):idx + 1]
            if strat:
                should_exit, why = strat.exit_for(tr.side, tr.entry_ts, tr.entry, history)
                next_open = open_bars[pair].get(ts)
                if should_exit and next_open:
                    close_pos(pos, next_open.o, ts, why, candle, avg_vol)
                    continue
                if overlay is not None:
                    level = quant.exchange_stop_level(strat, tr.side, tr.entry_ts, history, stop_px,
                                                      quant.trail_buffer(overlay.policy, strat.id))
                    if level is not None:
                        pos.trail = level
            rule = risk.side_rule(profit_lock.get(tr.strategy) if isinstance(profit_lock, dict) else profit_lock, tr.side)
            if rule:
                current = tr.stop if pos.trail is None else pos.trail
                mark = (candle.h if tr.side == "long" else candle.l) if lock_intrabar else candle.c
                locked = risk.profit_lock_level(tr.side, tr.entry, tr.stop, mark, current,
                                                start_r=rule[0], gap_r=rule[1])
                if locked is not None:
                    pos.trail = locked          # takes effect from the next bar (no look-ahead)

        # Generate only confirmed-bar signals. A signal executes at the next bar open at ts.
        # BTC regime is unchanged between daily closes; cache it by completed daily bar.
        # This also uses the same most-recent 300 daily candles as the live engine.
        daily_count = bisect_right(daily_close_times, ts)
        if daily_count:
            state = regime_cache.get(daily_count)
            if state is None:
                state = regime.classify_market(daily_btc_rows[max(0, daily_count - 300):daily_count])
                regime_cache[daily_count] = state
        else:
            state = None
        signals = []
        levels: dict = {}
        for bar, inst, idx, candle in closed:
            strat = next((s for s in strategies if s.bar == bar and inst in s.instruments), None)
            if not strat:
                continue
            if any(p.trade.inst == inst for p in positions):
                continue
            if state is None or state.name == "unknown":
                continue
            history = series[(bar, inst)][max(0, idx - 299):idx + 1]
            sig = strat.signal_from(inst, history)
            if sig is None:
                continue
            if strat.btc_filter and not regime.bias_allows(strat, sig.side, state.btc_bias):
                continue
            if strat.id == "lottery" and not (state.above_ema50 and state.name in ("uptrend", "transition")):
                continue
            custom_scale = 1.0
            if entry_gate is not None:
                verdict = entry_gate(strat, sig, ts, history)
                if isinstance(verdict, tuple):
                    gate_allowed, custom_scale = bool(verdict[0]), float(verdict[1])
                else:
                    gate_allowed = bool(verdict)
                if not gate_allowed:
                    continue
                if not math.isfinite(custom_scale):
                    continue
                custom_scale = max(0.0, min(1.0, custom_scale))
                if custom_scale <= 0:
                    continue
            signals.append((strat, sig, candle, idx, state.risk_scale * custom_scale))
            levels[sig.inst] = (state.name, state.confidence_pct)

        # Mark-to-market before assessing portfolio/daily loss gates.
        unreal = sum((1 if p.trade.side == "long" else -1) *
                     (marks.get(p.trade.inst, p.trade.entry) - p.trade.entry) / p.trade.entry *
                     p.trade.notional - p.trade.fees - p.trade.funding for p in positions)
        equity = allocation + realized + unreal
        day_key = str(ts // DAY)
        if day_key != active_day:
            active_day, day_anchor, halted_day = day_key, equity, ""
        peak = max(peak, equity)
        if not kill_halted and equity <= peak * (1.0 - risk.KILL_DRAWDOWN_PCT):
            kill_halted = True
            stats["portfolio_kill_halts"] += 1
            for pos in list(positions):
                close_pos(pos, marks.get(pos.trade.inst, pos.trade.entry), ts, "portfolio kill drawdown", None, 0.0)
            signals = []
            halted_day = day_key
        if equity <= day_anchor * (1.0 - risk.DAILY_LOSS_CAP_PCT) and halted_day != day_key:
            halted_day = day_key
            stats["daily_loss_halts"] += 1

        # Sleeve weights are recalculated for each decision batch, but the portfolio risk
        # ceiling and gross-exposure ceiling are shared across all strategies.
        if signals and halted_day != day_key and not kill_halted:
            shares = allocate_sleeves([s.id for s, _, _, _, _ in signals], weights or CURRENT_AUTO_CORE_WEIGHTS)
            for strat, sig, signal_bar, idx, market_scale in signals:
                share = shares.get(strat.id, 0.0)
                pair = (strat.bar, sig.inst)
                next_bar = open_bars[pair].get(ts)
                if share <= 0 or next_bar is None:
                    continue
                # Mirror the live engine's stale-signal gate: never enter after the next
                # bar has already opened beyond the planned protective stop.
                if (sig.side == "long" and next_bar.o <= sig.stop) or (sig.side == "short" and next_bar.o >= sig.stop):
                    stats["stale_signal_rejections"] += 1
                    continue
                if any(p.trade.inst == sig.inst for p in positions) or risk.open_count([{"strategy": p.trade.strategy} for p in positions], strat.id) >= risk.max_open_for(strat.id):
                    stats["risk_rejections"] += 1
                    continue
                if sum(p.trade.strategy == strat.id for p in positions) >= strat.max_positions:
                    continue
                if factor_gate is not None:
                    factor_history = series[pair][max(0, idx - 299):idx + 1]
                    factor_context = {
                        "positions": tuple(positions),
                        "closed_trades": tuple(result.trades),
                        "daily_strategy_pnl": daily_pnl,
                        "marks": marks,
                        "allocation": allocation,
                        "shares": shares,
                        "data": data,
                        "decision_ts": ts,
                    }
                    factor_verdict = factor_gate(strat, sig, ts, factor_history, factor_context)
                    if isinstance(factor_verdict, tuple):
                        factor_allowed = bool(factor_verdict[0])
                        factor_scale = float(factor_verdict[1])
                    else:
                        factor_allowed = bool(factor_verdict)
                        factor_scale = 1.0
                    if not factor_allowed or not math.isfinite(factor_scale):
                        continue
                    factor_scale = max(0.0, min(1.0, factor_scale))
                    if factor_scale <= 0.0:
                        continue
                    market_scale = max(0.0, min(1.0, market_scale * factor_scale))
                avg_vol = _avg_volume(series[pair], idx)
                part = execution_participation
                capacity = avg_vol * part
                if capacity <= 0:
                    stats["liquidity_rejections"] += 1
                    continue
                open_risk = [{"notional": p.trade.notional, "entry": p.trade.entry, "stop": p.trade.stop} for p in positions]
                base = max(0.0, equity) if compound else allocation
                remaining = risk.remaining_portfolio_risk(base, open_risk)
                brake = max(0.25, 1.0 - (peak - equity) / peak / risk.KILL_DRAWDOWN_PCT) if drawdown_brake and peak > 0 else 1.0
                budget = min(base * share * strat.risk_per_trade * max(0.0, min(1.0, market_scale)) * brake, remaining)
                if auto_level and strat.id in risk.AUTO_RAISED_STRATEGIES:
                    dd = (peak - equity) / peak if peak > 0 else 1.0
                    recent = result.trades[-auto_needs_wins:] if auto_needs_wins else []
                    if not auto_needs_wins or (len(recent) >= auto_needs_wins and sum(t.pnl for t in recent) > 0):
                        budget = min(budget * risk.auto_level(*levels[sig.inst], dd), remaining)
                if overlay is not None:
                    budget *= overlay.scale(strat, sig, series[pair][max(0, idx - 299):idx + 1], ts, positions,
                                            base, budget, share)
                    if budget <= 0:
                        stats["overlay_rejections"] = stats.get("overlay_rejections", 0) + 1
                        continue
                gross_left = max(0.0, base * risk.MAX_GROSS_EXPOSURE_MULTIPLE - risk.gross_exposure_used(open_risk))
                sleeve_open_notional = sum(
                    p.trade.notional for p in positions if p.trade.strategy == strat.id
                )
                notional, _ = risk.size_trade(
                    base * share, next_bar.o, sig.stop, budget / max(base * share, 1e-12),
                    min(strat.max_leverage, risk.MAX_LEVERAGE), 0.0,
                    sleeve_open_notional, max_total_notional=gross_left,
                )
                if notional <= 0:
                    stats["risk_rejections"] += 1
                    continue
                fill = min(notional, capacity)
                ratio = fill / notional
                if ratio < MIN_FILL_RATIO:
                    stats["liquidity_rejections"] += 1
                    continue
                fee_bps, slip_bps = _cost_bps(signal_bar, fill, avg_vol, stress, part)
                entry_px = _slipped(next_bar.o, sig.side, True, slip_bps)
                stop_risk = abs(entry_px - sig.stop) / entry_px + risk.ESTIMATED_ROUND_TRIP_COST
                if stop_risk <= 0:
                    stats["risk_rejections"] += 1
                    continue
                fill = min(fill, budget / stop_risk)
                ratio = fill / notional
                if fill <= 0:
                    stats["risk_rejections"] += 1
                    continue
                trade = Trade(
                    strat.id, sig.inst, strat.bar, sig.side, ts, entry_px, fill, sig.stop, share, ratio,
                    slip_bps, fees=fill * fee_bps / 10_000,
                )
                positions.append(_Open(trade, entry_px, ((ts // EIGHT_HOURS) + 1) * EIGHT_HOURS))
                marks[sig.inst] = entry_px
                stats["max_open_positions"] = max(stats["max_open_positions"], len(positions))

        # The event close is a fresh valuation point; missing bars retain the last observed mark.
        unreal = sum((1 if p.trade.side == "long" else -1) *
                     (marks.get(p.trade.inst, p.trade.entry) - p.trade.entry) / p.trade.entry *
                     p.trade.notional - p.trade.fees - p.trade.funding for p in positions)
        if ts >= start_ts:
            result.equity.append((ts, allocation + realized + unreal))

    # Close residual exposure conservatively at the last available close.
    # Never extend the backtest with stale prices to a requested cutoff beyond the last observed candle.
    final_ts = times[-1]
    for pos in list(positions):
        key = (pos.trade.bar, pos.trade.inst)
        last_ref, last_volume = last_bar_cache.get(key, (None, 0.0))
        close_pos(pos, marks.get(pos.trade.inst, pos.trade.entry), final_ts, "window end", last_ref, last_volume)
    result.daily_strategy_pnl = {k: dict(v) for k, v in daily_pnl.items()}
    if result.equity and result.trades:
        result.equity[-1] = (result.equity[-1][0], allocation + realized)
    if factor_gate is not None and callable(getattr(factor_gate, "report", None)):
        result.stats["adaptive_factors"] = factor_gate.report()
    return result


class Overlay:
    """Replays quant.entry_scale with only the daily bars that had closed by the decision time."""

    def __init__(self, policy: dict, data: dict):
        self.policy = {**quant.OFF, **policy}
        self.daily = data.get("1D", {})
        self._closes = {k: [c.ts + DAY for c in v] for k, v in self.daily.items()}

    def _upto(self, inst, ts, n=330):
        stamps = self._closes.get(inst)
        if not stamps:
            return []
        i = bisect_right(stamps, ts)
        return self.daily[inst][max(0, i - n):i]

    def scale(self, strat, sig, history, ts, positions, allocation, budget, share):
        open_risks = [(p.trade.inst, p.trade.side,
                       risk.trade_risk_amount(p.trade.notional, p.trade.entry, p.trade.stop)) for p in positions]
        daily = {k: self._upto(k, ts, 121) for k in {sig.inst, *(r[0] for r in open_risks)}} if open_risks else {}
        scale, _, _ = quant.entry_scale(
            self.policy, inst=sig.inst, side=sig.side, bar=strat.bar, history=history, daily=daily,
            open_risks=open_risks, allocation=allocation, budget=budget, base_risk_pct=strat.risk_per_trade)
        return scale
