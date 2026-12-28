"""Research-only adaptive factor ablation for the OKX Auto portfolio.

This module is deliberately imported only by the offline backtest workflow. It does
not import the live engine, credentials, order clients or live-position managers.
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import sqlite3
import statistics
from statistics import NormalDist
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import quant
from backtest import data as D
from backtest.portfolio import (
    CURRENT_AUTO_CORE_WEIGHTS,
    PRO_AUTO_CANDIDATE_WEIGHTS,
    LIQUIDITY_STRESS_PARTICIPATION,
    Overlay,
    Result,
    metrics,
    run_auto_core,
)
from marketdata import Candle
from strategies.lottery import BreakoutLottery
from strategies.momentum import TimeSeriesMomentum4H
from strategies.trend import TrendDonchian

DAY = D.BAR_MS["1D"]
FOUR_HOURS = D.BAR_MS["4H"]
WARMUP = int(datetime(2021, 3, 1, tzinfo=timezone.utc).timestamp() * 1000)
FULL_START = int(datetime(2022, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
FULL_END = int(datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
MIN_SLIPPAGE_SAMPLES = 8
MIN_RECENT_PERFORMANCE_SAMPLES = 20
RECENT_PERFORMANCE_LOOKBACK_MS = 180 * DAY
SNAPSHOT_MAX_AGE_MS = 15 * 60_000
FACTOR_NAMES = (
    "mtf_trend",
    "basis",
    "settled_funding",
    "liquidity_proxy",
    "l2_depth",
    "actual_slippage",
    "recent_performance",
    "correlation_exposure",
)

VARIANTS = {
    "baseline": (),
    "mtf_trend": ("mtf_trend",),
    "basis": ("basis",),
    "settled_funding": ("settled_funding",),
    "carry_combo": ("basis", "settled_funding"),
    "liquidity_proxy": ("liquidity_proxy",),
    "l2_depth": ("l2_depth",),
    "actual_slippage": ("actual_slippage",),
    "recent_performance": ("recent_performance",),
    "correlation_exposure": ("correlation_exposure",),
    "trend_performance": ("mtf_trend", "recent_performance"),
    "combined": FACTOR_NAMES,
    "combined_geometric": FACTOR_NAMES,
    "combined_arithmetic": FACTOR_NAMES,
}

VARIANT_AGGREGATION = {
    "combined_geometric": "geometric_mean",
    "combined_arithmetic": "arithmetic_mean",
}


class Momentum4HCore(TimeSeriesMomentum4H):
    id = "momentum4h_core"
    instruments = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP")
    max_positions = 3
    risk_per_trade = 0.01


def ms(year: int, month: int = 1, day: int = 1) -> int:
    return int(datetime(year, month, day, tzinfo=timezone.utc).timestamp() * 1000)


def _completed_rows(rows: list[Candle], bar: str, decision_ts: int,
                    limit: int = 300) -> list[Candle]:
    if not rows:
        return []
    close_times = [int(row.ts) + D.BAR_MS[bar] for row in rows]
    stop = bisect.bisect_right(close_times, int(decision_ts))
    return rows[max(0, stop - limit):stop]


def _ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    alpha = 2.0 / (period + 1.0)
    value = values[0]
    for item in values[1:]:
        value = alpha * item + (1.0 - alpha) * value
    return value


def _trend_direction(rows: list[Candle], bar: str, decision_ts: int) -> int | None:
    """-1/0/+1 from fully completed candles only; None means insufficient history."""
    completed = _completed_rows(rows, bar, decision_ts, 160)
    closes = [float(row.c) for row in completed if math.isfinite(float(row.c)) and float(row.c) > 0]
    if len(closes) < 61:
        return None
    ema50 = _ema(closes[-100:], 50)
    if ema50 is None or closes[-21] <= 0 or closes[-61] <= 0:
        return None
    roc20 = closes[-1] / closes[-21] - 1.0
    roc60 = closes[-1] / closes[-61] - 1.0
    if closes[-1] > ema50 and roc20 > 0 and roc60 > 0:
        return 1
    if closes[-1] < ema50 and roc20 < 0 and roc60 < 0:
        return -1
    return 0


def _mtf_trend_scale(inst: str, side: str, decision_ts: int,
                     data: dict[str, dict[str, list[Candle]]]) -> float | None:
    daily = _trend_direction(data.get("1D", {}).get(inst, []), "1D", decision_ts)
    four_hour = _trend_direction(data.get("4H", {}).get(inst, []), "4H", decision_ts)
    if daily is None or four_hour is None:
        return None
    desired = 1 if side == "long" else -1
    a, b = daily == desired, four_hour == desired
    if a and b:
        return 1.0
    # Neutral or mixed evidence is not itself a reason to cut a valid signal.
    # Scale down only when both completed horizons disagree, or one is strongly
    # opposed while the other is neutral. This avoids penalizing missing conviction
    # as though it were evidence of a bad trade.
    if daily == -desired and four_hour == -desired:
        return 0.60
    if daily == -desired or four_hour == -desired:
        return 0.82
    return 1.0


def _asof(mapping: dict[int, float], decision_ts: int, max_age_ms: int | None = None) -> float | None:
    if not mapping:
        return None
    stamps = sorted(int(stamp) for stamp in mapping)
    idx = bisect.bisect_right(stamps, int(decision_ts)) - 1
    if idx < 0:
        return None
    stamp = stamps[idx]
    if max_age_ms is not None and int(decision_ts) - stamp > int(max_age_ms):
        return None
    value = mapping.get(stamp)
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _basis_scale(inst: str, side: str, bar: str, decision_ts: int,
                 basis_by_bar: dict[str, dict[str, dict[int, float]]]) -> float | None:
    series = basis_by_bar.get(bar, {}).get(inst, {})
    basis = _asof(series, decision_ts, max_age_ms=2 * D.BAR_MS[bar])
    if basis is None:
        return None
    side_sign = 1.0 if side == "long" else -1.0
    adverse_bps = side_sign * basis * 10_000.0
    if adverse_bps <= 0:
        return 1.0

    # Ordinary positive/negative basis is common in perps. Penalize only an
    # unusually adverse reading relative to the instrument's own prior basis
    # distribution, never relative to observations after the decision time.
    cutoff = int(decision_ts) - 90 * DAY
    prior_adverse = sorted(
        side_sign * float(value) * 10_000.0
        for stamp, value in series.items()
        if cutoff <= int(stamp) < int(decision_ts)
        and math.isfinite(float(value))
        and side_sign * float(value) > 0
    )
    threshold = 5.0
    if len(prior_adverse) >= 20:
        threshold = max(threshold, prior_adverse[min(len(prior_adverse) - 1,
                                                     math.ceil(0.90 * len(prior_adverse)) - 1)])
    excess_bps = adverse_bps - threshold
    if excess_bps <= 0:
        return 1.0
    return max(0.65, 1.0 - 0.35 * min(1.0, excess_bps / max(threshold, 5.0)))


def _funding_scale(inst: str, side: str, decision_ts: int,
                   funding_history: dict[str, dict[int, float | None]]) -> float | None:
    rows = funding_history.get(inst, {}) or {}
    cutoff = int(decision_ts) - 30 * DAY
    settled = []
    for stamp, rate in rows.items():
        try:
            ts, value = int(stamp), float(rate)
        except (TypeError, ValueError):
            continue
        if cutoff <= ts <= int(decision_ts) and math.isfinite(value):
            settled.append((ts, value))
    settled = sorted(settled)[-3:]
    if len(settled) < 2:
        return None
    mean_rate = sum(value for _, value in settled) / len(settled)
    side_sign = 1.0 if side == "long" else -1.0
    adverse_bps = side_sign * mean_rate * 10_000.0
    if adverse_bps <= 0:
        return 1.0
    return max(0.50, 1.0 - 0.40 * min(1.0, adverse_bps / 5.0))


def _target_notional(strat, context: dict) -> float:
    allocation = max(0.0, float(context.get("allocation") or 0.0))
    share = max(0.0, float((context.get("shares") or {}).get(strat.id, 0.0)))
    leverage = max(1.0, min(3.0, float(getattr(strat, "max_leverage", 1.0))))
    return allocation * share * leverage


def _liquidity_proxy_scale(strat, sig, decision_ts: int, history: list[Candle],
                           context: dict) -> float | None:
    rows = history[-20:]
    if len(rows) < 10:
        return None
    volumes = [float(row.vq) for row in rows if math.isfinite(float(row.vq)) and float(row.vq) > 0]
    if len(volumes) < 10:
        return None
    average_quote_volume = sum(volumes) / len(volumes)
    target = _target_notional(strat, context)
    if average_quote_volume <= 0 or target <= 0:
        return None
    participation = target / average_quote_volume
    volume_scale = min(1.0, math.sqrt(0.01 / max(participation, 1e-12)))
    ranges = [
        (float(row.h) - float(row.l)) / float(row.c) * 10_000.0
        for row in rows if float(row.c) > 0
    ]
    if not ranges:
        return None
    average_range_bps = sum(ranges) / len(ranges)
    range_scale = 1.0 if average_range_bps <= 250.0 else max(0.65, 250.0 / average_range_bps)
    return max(0.35, min(1.0, volume_scale * range_scale))


def _latest_snapshot(rows: list[dict], decision_ts: int) -> dict | None:
    eligible = [row for row in rows if int(row.get("ts") or 0) <= int(decision_ts)
                and int(decision_ts) - int(row.get("ts") or 0) <= SNAPSHOT_MAX_AGE_MS]
    return max(eligible, key=lambda row: int(row["ts"])) if eligible else None


def _l2_depth_scale(inst: str, strat, context: dict, market_snapshots: dict[str, list[dict]]) -> float | None:
    decision_ts = int(context["decision_ts"])
    latest = _latest_snapshot(market_snapshots.get(inst, []), decision_ts)
    if latest is None:
        return None
    payload = latest.get("payload") or {}
    try:
        spread_pct = float(payload["spread_pct"])
        bid_depth = float(payload["bid_depth_10bps_usdt"])
        ask_depth = float(payload["ask_depth_10bps_usdt"])
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (spread_pct, bid_depth, ask_depth)) or min(bid_depth, ask_depth) <= 0:
        return None
    target = _target_notional(strat, context)
    if target <= 0 or spread_pct < 0:
        return None
    spread_bps = spread_pct * 10_000.0
    spread_scale = 1.0 if spread_bps <= 8.0 else max(0.45, 1.0 - (spread_bps - 8.0) / 40.0)
    depth_ratio = min(bid_depth, ask_depth) / max(2.0 * target, 1.0)
    depth_scale = min(1.0, math.sqrt(max(0.0, depth_ratio)))
    return max(0.35, min(1.0, spread_scale * depth_scale))


def _actual_slippage_scale(strat, inst: str, decision_ts: int,
                           execution_samples: dict[tuple[str, str], list[dict]]) -> float | None:
    rows = execution_samples.get((strat.id, inst), [])
    cutoff = int(decision_ts) - 90 * DAY
    values = []
    for row in rows:
        if cutoff <= int(row.get("ts") or 0) <= int(decision_ts):
            try:
                slip = float(row["slippage_bps"])
            except (KeyError, TypeError, ValueError):
                continue
            if math.isfinite(slip):
                values.append(slip)
    if len(values) < MIN_SLIPPAGE_SAMPLES:
        return None
    values.sort()
    p90 = values[min(len(values) - 1, math.ceil(0.90 * len(values)) - 1)]
    if p90 <= 3.0:
        return 1.0
    return max(0.40, 1.0 - 0.02 * min(30.0, p90 - 3.0))


def _recent_performance_scale(strat, decision_ts: int, closed_trades,
                              inst: str | None = None) -> float | None:
    """Confidence-gated recent net performance in initial-risk units (R).

    Use instrument-local trades when there are enough; otherwise fall back to
    a larger strategy-level sample. Small losing streaks cannot throttle a sleeve.
    """
    cutoff = int(decision_ts) - RECENT_PERFORMANCE_LOOKBACK_MS
    eligible = [
        trade for trade in closed_trades
        if getattr(trade, "strategy", None) == strat.id
        and cutoff <= int(getattr(trade, "exit_ts", 0) or 0) < int(decision_ts)
    ]
    eligible.sort(key=lambda trade: int(getattr(trade, "exit_ts", 0) or 0))

    local = [trade for trade in eligible if inst and getattr(trade, "inst", None) == inst]
    if len(local) >= MIN_RECENT_PERFORMANCE_SAMPLES:
        rows = local[-40:]
    elif len(eligible) >= 30:
        rows = eligible[-40:]
    else:
        return None

    net_r = []
    for trade in rows:
        try:
            entry = float(trade.entry)
            stop = float(trade.stop)
            notional = float(trade.notional)
            pnl = float(trade.pnl)
            initial_risk = notional * abs(entry - stop) / entry if entry > 0 else 0.0
        except (AttributeError, TypeError, ValueError, ZeroDivisionError):
            continue
        if initial_risk <= 0 or not all(math.isfinite(v) for v in (initial_risk, pnl)):
            continue
        # Wins from long trend tails remain meaningful but cannot dominate a short
        # sample; costs are already embedded in the realized net PnL.
        net_r.append(max(-3.0, min(5.0, pnl / initial_risk)))

    if len(net_r) < MIN_RECENT_PERFORMANCE_SAMPLES:
        return None
    mean_r = statistics.mean(net_r)
    std_r = statistics.stdev(net_r) if len(net_r) > 1 else 0.0
    if std_r <= 1e-9:
        probability_negative = 1.0 if mean_r < 0 else 0.0
    else:
        standard_error = std_r / math.sqrt(len(net_r))
        probability_negative = NormalDist().cdf(-mean_r / standard_error)

    # Require 80% statistical confidence of negative net expectancy before
    # reducing risk. The reduction ramps from 0% to at most 30%.
    if probability_negative <= 0.80:
        return 1.0
    confidence = min(1.0, max(0.0, (probability_negative - 0.80) / 0.20))
    return max(0.70, 1.0 - 0.30 * confidence)


def _daily_return_map(inst: str, decision_ts: int,
                      data: dict[str, dict[str, list[Candle]]]) -> dict[int, float]:
    rows = _completed_rows(data.get("1D", {}).get(inst, []), "1D", decision_ts, 40)
    out = {}
    for previous, current in zip(rows, rows[1:]):
        if previous.c > 0 and current.c > 0:
            out[current.ts + DAY] = current.c / previous.c - 1.0
    return out


def _correlation(x: list[float], y: list[float]) -> float | None:
    if len(x) < 20 or len(x) != len(y):
        return None
    mx, my = sum(x) / len(x), sum(y) / len(y)
    dx, dy = [value - mx for value in x], [value - my for value in y]
    vx, vy = sum(value * value for value in dx), sum(value * value for value in dy)
    if vx <= 1e-18 or vy <= 1e-18:
        return None
    return sum(a * b for a, b in zip(dx, dy)) / math.sqrt(vx * vy)


def _correlation_exposure_scale(strat, sig, decision_ts: int, context: dict) -> float | None:
    positions = context.get("positions") or ()
    if not positions:
        return 1.0
    candidate_returns = _daily_return_map(sig.inst, decision_ts, context["data"])
    if len(candidate_returns) < 20:
        return None
    allocation = float(context.get("allocation") or 0.0)
    share = float((context.get("shares") or {}).get(strat.id, 0.0))
    candidate_risk = allocation * share * float(getattr(strat, "risk_per_trade", 0.0))
    if allocation <= 0 or candidate_risk <= 0:
        return None
    correlated_risk = 0.0
    for position in positions:
        trade = getattr(position, "trade", None)
        if trade is None or trade.side != sig.side:
            continue
        if trade.inst == sig.inst:
            continue
        other_returns = _daily_return_map(trade.inst, decision_ts, context["data"])
        common = sorted(set(candidate_returns).intersection(other_returns))[-30:]
        if len(common) < 20:
            continue
        corr = _correlation([candidate_returns[stamp] for stamp in common],
                            [other_returns[stamp] for stamp in common])
        if corr is None or corr < 0.65:
            continue
        try:
            stop_risk = float(trade.notional) * abs(float(trade.entry) - float(trade.stop)) / float(trade.entry)
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if math.isfinite(stop_risk) and stop_risk > 0:
            correlated_risk += stop_risk * corr
    if correlated_risk <= 0:
        return 1.0
    cluster_cap = allocation * 0.015
    remaining = max(0.0, cluster_cap - correlated_risk)
    return max(0.0, min(1.0, remaining / candidate_risk))


def _factor_values(strat, sig, decision_ts: int, history: list[Candle], context: dict,
                   inputs: dict) -> dict[str, float | None]:
    inst = sig.inst
    side = sig.side
    basis = _basis_scale(inst, side, strat.bar, decision_ts, inputs["basis"])
    funding = _funding_scale(inst, side, decision_ts, inputs["funding"])
    carry = None
    available_carry = [value for value in (basis, funding) if value is not None]
    if available_carry:
        carry = math.prod(available_carry) ** (1.0 / len(available_carry))
    return {
        "mtf_trend": _mtf_trend_scale(inst, side, decision_ts, inputs["data"]),
        "basis": basis,
        "settled_funding": funding,
        "carry_combo": carry,
        "liquidity_proxy": _liquidity_proxy_scale(strat, sig, decision_ts, history, context),
        "l2_depth": _l2_depth_scale(inst, strat, context, inputs["market_snapshots"]),
        "actual_slippage": _actual_slippage_scale(strat, inst, decision_ts, inputs["execution_samples"]),
        "recent_performance": _recent_performance_scale(
            strat, decision_ts, context.get("closed_trades") or (), inst=inst,
        ),
        "correlation_exposure": _correlation_exposure_scale(strat, sig, decision_ts, context),
    }


def make_factor_gate(enabled: tuple[str, ...] | list[str], inputs: dict,
                     aggregation: str = "product"):
    """Create a deterministic, risk-reducing research gate with explicit aggregation."""
    if aggregation not in {"product", "geometric_mean", "arithmetic_mean"}:
        raise ValueError(f"unsupported factor aggregation: {aggregation}")
    counters = {
        name: {"evaluations": 0, "available": 0, "missing": 0, "blocked": 0, "scale_sum": 0.0}
        for name in set(enabled)
    }
    strategy_counters: dict[str, dict] = {}

    def gate(strat, sig, decision_ts, history, context):
        values = _factor_values(strat, sig, int(decision_ts), history, context, inputs)
        scales = []
        strategy = strategy_counters.setdefault(strat.id, {
            name: {"evaluations": 0, "available": 0, "missing": 0, "blocked": 0, "scale_sum": 0.0}
            for name in set(enabled)
        })
        for name in enabled:
            counter = counters[name]
            by_strategy = strategy[name]
            counter["evaluations"] += 1
            by_strategy["evaluations"] += 1
            value = values.get(name)
            if value is None or not math.isfinite(float(value)):
                counter["missing"] += 1
                by_strategy["missing"] += 1
                continue
            scale = max(0.0, min(1.0, float(value)))
            counter["available"] += 1
            by_strategy["available"] += 1
            counter["scale_sum"] += scale
            by_strategy["scale_sum"] += scale
            if scale < 0.999999:
                counter["blocked"] += 1
                by_strategy["blocked"] += 1
            scales.append(scale)

        if not scales:
            combined = 1.0
        elif aggregation == "product":
            combined = math.prod(scales)
        elif aggregation == "geometric_mean":
            combined = math.prod(scales) ** (1.0 / len(scales))
        else:
            combined = sum(scales) / len(scales)
        return combined > 0.0, min(1.0, max(0.0, combined))

    def _summarize(counter):
        available = counter["available"]
        return {
            "evaluations": counter["evaluations"],
            "available": available,
            "missing": counter["missing"],
            "blocked_or_scaled": counter["blocked"],
            "coverage_pct": round(100.0 * available / counter["evaluations"], 2)
            if counter["evaluations"] else 0.0,
            "mean_applied_scale": round(counter["scale_sum"] / available, 6) if available else None,
        }

    def report():
        out = {name: _summarize(counter) for name, counter in counters.items()}
        out["_aggregation"] = aggregation
        out["_by_strategy"] = {
            strategy_id: {name: _summarize(counter) for name, counter in row.items()}
            for strategy_id, row in strategy_counters.items()
        }
        return out

    gate.report = report
    return gate


def build_basis_series(price_data: dict[str, dict[str, dict[str, list[Candle]]]]) -> dict:
    """Align only same-bar mark/index closes and key basis by candle close timestamp."""
    result: dict[str, dict[str, dict[int, float]]] = {"1D": {}, "4H": {}}
    for bar in ("1D", "4H"):
        for inst, mark_rows in price_data.get("mark", {}).get(bar, {}).items():
            index_rows = price_data.get("index", {}).get(bar, {}).get(inst, [])
            index_by_ts = {int(row.ts): float(row.c) for row in index_rows if row.c > 0}
            aligned = {}
            for mark in mark_rows:
                index_close = index_by_ts.get(int(mark.ts))
                if index_close and mark.c > 0:
                    basis = float(mark.c) / index_close - 1.0
                    if math.isfinite(basis):
                        aligned[int(mark.ts) + D.BAR_MS[bar]] = basis
            result[bar][inst] = aligned
    return result


def load_forward_snapshots(db_path: str | Path | None):
    """Load anonymized public market snapshots and live fill slippage, never account/position identifiers."""
    market: dict[str, list[dict]] = defaultdict(list)
    execution: dict[tuple[str, str], list[dict]] = defaultdict(list)
    if not db_path or not Path(db_path).is_file():
        return market, execution, {"available": False, "market_context_rows": 0, "valid_execution_fills": 0}
    uri = f"file:{Path(db_path).resolve()}?mode=ro"
    connection = None
    try:
        connection = sqlite3.connect(uri, uri=True)
        rows = connection.execute(
            "SELECT ts, kind, inst, snapshot_key, payload FROM research_snapshots "
            "WHERE kind IN ('market_context', 'execution_quality') ORDER BY ts ASC"
        ).fetchall()
    except sqlite3.Error as exc:
        return market, execution, {
            "available": False,
            "market_context_rows": 0,
            "valid_execution_fills": 0,
            "error": str(exc)[:180],
        }
    finally:
        if connection is not None:
            connection.close()
    valid_fills = 0
    for stamp, kind, inst, snapshot_key, raw in rows:
        try:
            ts = int(stamp)
            payload = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(payload, dict):
                continue
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        instrument = str(inst or "")
        if kind == "market_context":
            # Older snapshots and newer wrappers use slightly different envelopes.
            context = payload.get("context") if isinstance(payload.get("context"), dict) else payload
            market[instrument].append({"ts": ts, "payload": context})
        elif kind == "execution_quality":
            source = str(payload.get("reference_source") or "").lower()
            if not source or "last" in source or "trade" in source:
                continue
            try:
                slip = float(payload["slippage_bps"])
            except (KeyError, TypeError, ValueError):
                continue
            if not math.isfinite(slip):
                continue
            # The key's pseudonymous prefix is intentionally discarded; output is grouped by strategy and instrument.
            strategy = str(snapshot_key or "").rsplit(":", 1)[-1]
            if not strategy:
                continue
            execution[(strategy, instrument)].append({
                "ts": ts,
                "slippage_bps": slip,
            })
            valid_fills += 1
    for rows in market.values():
        rows.sort(key=lambda row: int(row["ts"]))
    for rows in execution.values():
        rows.sort(key=lambda row: int(row["ts"]))
    return market, execution, {
        "available": True,
        "market_context_rows": sum(len(rows) for rows in market.values()),
        "valid_execution_fills": valid_fills,
        "identifiers_retained": False,
    }


def _slice_result(result: Result, start_ts: int, end_ts: int) -> Result:
    before = [equity for stamp, equity in result.equity if stamp < start_ts]
    start_equity = before[-1] if before else float(result.allocation)
    equity = [(stamp, value) for stamp, value in result.equity if start_ts <= stamp < end_ts]
    trades = [trade for trade in result.trades if start_ts <= int(trade.exit_ts) < end_ts]
    daily = defaultdict(lambda: defaultdict(float))
    for trade in trades:
        daily[trade.strategy][str(int(trade.exit_ts) // DAY)] += float(trade.pnl)
    return Result(
        allocation=start_equity,
        trades=trades,
        equity=equity,
        daily_strategy_pnl={key: dict(value) for key, value in daily.items()},
        stats=result.stats,
    )


def _period_metrics(result: Result) -> dict:
    return metrics(result)


def _build_summary(result: Result) -> dict:
    periods = {
        "full_2022_2026": (FULL_START, FULL_END),
        "design_2022_2024": (ms(2022), ms(2025)),
        "year_2025": (ms(2025), ms(2026)),
        "year_2026": (ms(2026), ms(2027)),
        "holdout_2025_2026": (ms(2025), ms(2027)),
    }
    return {
        label: _period_metrics(_slice_result(result, start, end))
        for label, (start, end) in periods.items()
    }


def _make_candidates():
    return [
        ("current_auto_ohlcv_core", [TrendDonchian(), BreakoutLottery()], CURRENT_AUTO_CORE_WEIGHTS),
        ("trend_plus_momentum_4h_core", [TrendDonchian(), Momentum4HCore()],
         {"trend": 0.40, "momentum4h_core": 0.40}),
        ("auto_with_pro_research_candidate", [TrendDonchian(), TimeSeriesMomentum4H(), BreakoutLottery()],
         PRO_AUTO_CANDIDATE_WEIGHTS),
    ]


def _load_market_data(cache_dir: Path):
    candidates = _make_candidates()
    universe: dict[str, set[str]] = {"1D": set(), "4H": set()}
    for _, strategies, _ in candidates:
        for strat in strategies:
            universe.setdefault(strat.bar, set()).update(strat.instruments)
    data: dict[str, dict[str, list[Candle]]] = {bar: {} for bar in universe}
    insts = sorted(set().union(*universe.values()))
    for bar, instruments in universe.items():
        for inst in sorted(instruments):
            try:
                data[bar][inst] = D.load(inst, bar, WARMUP, cache_dir)
                print(f"Adaptive input {inst} {bar}: {len(data[bar][inst])} bars", flush=True)
            except Exception as exc:
                data[bar][inst] = []
                print(f"Adaptive input {inst} {bar} unavailable: {exc}", flush=True)
    return candidates, data, insts


def _load_factor_inputs(insts: list[str], cache_dir: Path, snapshot_db: str | None, data: dict):
    price_data = {"mark": {"1D": {}, "4H": {}}, "index": {"1D": {}, "4H": {}}}
    for bar in ("1D", "4H"):
        for inst in insts:
            for kind in ("mark", "index"):
                try:
                    price_data[kind][bar][inst] = D.load_price_history(inst, bar, WARMUP, cache_dir, kind)
                    print(f"Adaptive {kind} {inst} {bar}: {len(price_data[kind][bar][inst])} bars", flush=True)
                except Exception as exc:
                    price_data[kind][bar][inst] = []
                    print(f"Adaptive {kind} {inst} {bar} unavailable: {exc}", flush=True)
    basis = build_basis_series(price_data)

    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    archive_funding = {}
    try:
        archive_funding = D.load_funding_archive(insts, ms(2022), now_ms, cache_dir)
    except Exception as exc:
        print(f"Adaptive archived funding unavailable: {exc}", flush=True)
    funding = {}
    for inst in insts:
        merged = dict(archive_funding.get(inst, {}) or {})
        try:
            recent = D.load_funding_history(inst, ms(2022), cache_dir, now_ms=now_ms)
            merged.update(recent)
        except Exception as exc:
            print(f"Adaptive recent settled funding {inst} unavailable: {exc}", flush=True)
        funding[inst] = merged
        print(f"Adaptive settled funding {inst}: {len(merged)} actual rates", flush=True)

    market, execution, snapshot_meta = load_forward_snapshots(snapshot_db)
    return {
        "data": data,
        "basis": basis,
        "funding": funding,
        "funding_coverage": {inst: len(rates) for inst, rates in funding.items()},
        "market_snapshots": market,
        "execution_samples": execution,
        "snapshot_meta": snapshot_meta,
        "price_archive_meta": {
            kind: {bar: {inst: len(rows) for inst, rows in group.items()}
                   for bar, group in bars.items()}
            for kind, bars in price_data.items()
        },
    }


def run_adaptive_research(cache_dir: Path, out_dir: Path, snapshot_db: str | None = None):
    out_dir.mkdir(parents=True, exist_ok=True)
    candidates, data, insts = _load_market_data(cache_dir)
    inputs = _load_factor_inputs(insts, cache_dir, snapshot_db, data)
    policy = quant.load_policy()
    overlay = Overlay(policy, data)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "research_only": True,
        "live_engine_connected": False,
        "orders_submitted": 0,
        "price_and_basis_coverage": inputs["price_archive_meta"],
        "settled_funding_coverage": inputs["funding_coverage"],
        "forward_snapshot_coverage": inputs["snapshot_meta"],
        "variants": VARIANTS,
        "candidate_results": [],
        "methodology": {
            "fixed_before_run": True,
            "time_alignment": "only candles with close timestamp <= decision timestamp; funding events <= decision timestamp",
            "baseline": "same portfolio simulator, quant overlay, costs, next-open fills and risk caps; no new factors",
            "factor_application": "risk scales are clamped to [0,1]; missing data is reported and leaves that factor neutral; product, geometric-mean and arithmetic-mean aggregation are compared without changing baseline sizing",
            "recent_performance": "risk-normalized net R, 180-day window, at least 20 same-instrument trades or 30 pooled strategy trades, 80% confidence of negative expectancy before any reduction",
            "basis": "adverse mark/index basis is penalized only above a 5 bps floor or the instrument-side rolling 90th percentile from prior 90 days",
            "mtf_trend": "neutral and mixed timeframes remain neutral; scale-down only for completed multi-timeframe conflict",
            "funding": "OKX realizedRate only; predicted fundingRate excluded; no fallback rate is relabeled as observed",
            "basis": "same-timestamp completed mark/index close ratio; mark/index timestamps must match",
            "liquidity_proxy": "trailing completed OHLCV quote volume and range, distinguished from measured spread/depth",
            "actual_l2": "only time-stamped market_context book spread/depth snapshots; 15-minute maximum age",
            "actual_slippage": "only prior live fills with non-last-trade execution references; >=8 samples in trailing 90 days",
            "strategy_performance": "up to 20 prior closed trades over 90 days, using net PnL after simulated fees, slippage and funding",
            "correlation": "30 completed daily returns; same-side positions with correlation >=0.65; 1.5% allocation cluster stop-risk ceiling",
            "validation": "2022-2024 design; 2025 and 2026 chronological robustness slices; 2025-2026 was inspected by earlier research and is not a pristine blind holdout",
            "promotion": "this experiment cannot update or authorize the live strategy promotion policy",
        },
    }

    for candidate_name, strategies, weights in candidates:
        print(f"\nAdaptive candidate: {candidate_name}", flush=True)
        baseline_result = run_auto_core(
            strategies, data, allocation=1000.0, start_ts=FULL_START, end_ts=FULL_END,
            weights=weights, funding_history=inputs["funding"], overlay=overlay,
        )
        baseline_summary = _build_summary(baseline_result)
        base_full = baseline_summary["full_2022_2026"]
        candidate_row = {
            "name": candidate_name,
            "weights": weights,
            "baseline": baseline_summary,
            "baseline_factor_gate": {},
            "variants": {},
            "stress": {},
            "factor_evidence": {},
        }
        for variant, enabled in VARIANTS.items():
            if variant == "baseline":
                continue
            gate = make_factor_gate(enabled, inputs, VARIANT_AGGREGATION.get(variant, "product"))
            replay = run_auto_core(
                strategies, data, allocation=1000.0, start_ts=FULL_START, end_ts=FULL_END,
                weights=weights, funding_history=inputs["funding"], overlay=overlay,
                factor_gate=gate,
            )
            summary = _build_summary(replay)
            full = summary["full_2022_2026"]
            holdout = summary["holdout_2025_2026"]
            candidate_row["variants"][variant] = {
                "metrics": summary,
                "delta_vs_baseline": {
                    "full_return_pct": round(float(full.get("return_pct") or 0.0) - float(base_full.get("return_pct") or 0.0), 6),
                    "full_profit_factor": round(float(full.get("profit_factor") or 0.0) - float(base_full.get("profit_factor") or 0.0), 6),
                    "full_max_drawdown_pct": round(float(full.get("max_drawdown_pct") or 0.0) - float(base_full.get("max_drawdown_pct") or 0.0), 6),
                    "full_sharpe": round(float(full.get("sharpe") or 0.0) - float(base_full.get("sharpe") or 0.0), 6),
                    "holdout_return_pct": round(float(holdout.get("return_pct") or 0.0) -
                                                float(baseline_summary["holdout_2025_2026"].get("return_pct") or 0.0), 6),
                    "holdout_profit_factor": round(float(holdout.get("profit_factor") or 0.0) -
                                                   float(baseline_summary["holdout_2025_2026"].get("profit_factor") or 0.0), 6),
                },
                "factor_evidence": gate.report(),
            }
            if variant == "combined":
                candidate_row["factor_evidence"] = gate.report()
            print(json.dumps({
                "candidate": candidate_name,
                "variant": variant,
                "full": full,
                "holdout": holdout,
                "delta": candidate_row["variants"][variant]["delta_vs_baseline"],
                "coverage": gate.report(),
            }, allow_nan=False), flush=True)

        # Higher costs and severe participation stress are run only for the baseline
        # and the combined policy to keep the ablation reproducible and within the job budget.
        high_cost = run_auto_core(
            strategies, data, allocation=1000.0, start_ts=FULL_START, end_ts=FULL_END,
            weights=weights, stress=True, funding_history=inputs["funding"], overlay=overlay,
        )
        tight = run_auto_core(
            strategies, data, allocation=1000.0, start_ts=FULL_START, end_ts=FULL_END,
            weights=weights, stress=True, participation=LIQUIDITY_STRESS_PARTICIPATION,
            funding_history=inputs["funding"], overlay=overlay,
        )
        combined_gate = make_factor_gate(FACTOR_NAMES, inputs)
        combined_high = run_auto_core(
            strategies, data, allocation=1000.0, start_ts=FULL_START, end_ts=FULL_END,
            weights=weights, stress=True, funding_history=inputs["funding"], overlay=overlay,
            factor_gate=combined_gate,
        )
        combined_tight_gate = make_factor_gate(FACTOR_NAMES, inputs)
        combined_tight = run_auto_core(
            strategies, data, allocation=1000.0, start_ts=FULL_START, end_ts=FULL_END,
            weights=weights, stress=True, participation=LIQUIDITY_STRESS_PARTICIPATION,
            funding_history=inputs["funding"], overlay=overlay, factor_gate=combined_tight_gate,
        )
        candidate_row["stress"] = {
            "baseline_high_cost": _build_summary(high_cost),
            "combined_high_cost": _build_summary(combined_high),
            "baseline_low_liquidity": _build_summary(tight),
            "combined_low_liquidity": _build_summary(combined_tight),
            "combined_high_cost_factor_evidence": combined_gate.report(),
            "combined_low_liquidity_factor_evidence": combined_tight_gate.report(),
        }
        report["candidate_results"].append(candidate_row)
    _write_reports(report, out_dir)
    return report


def _write_reports(report: dict, out_dir: Path):
    (out_dir / "adaptive_factors.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    lines = [
        "# Adaptive multi-factor research (shadow only)",
        "",
        "No factor in this report is connected to live order entry, live position management or the promotion policy.",
        "All scales are risk-reducing only. Missing samples are counted as unavailable rather than imputed.",
        "",
        "## Evidence coverage",
        "",
        f"- Historical basis coverage is shown by instrument/timeframe in adaptive_factors.json.",
        f"- Forward public-book and measured live-fill snapshot metadata: {report['forward_snapshot_coverage']}.",
        f"- Settled funding rows by instrument: {report['settled_funding_coverage']}.",
        "- Actual execution slippage is not inferred from OHLCV candles. When fewer than eight qualifying prior live fills exist in the trailing 90 days, the factor remains unavailable.",
        "- The archive downloader accepts only an explicit realizedRate column. A predicted fundingRate field is never substituted.",
        "",
        "## Incremental effect by factor",
        "",
        "| portfolio | variant | full trades | full PF | full return % | full DD % | holdout PF | holdout return % | Δ full return | Δ holdout return | factor coverage |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for candidate in report["candidate_results"]:
        base = candidate["baseline"]["full_2022_2026"]
        for variant, row in candidate["variants"].items():
            full = row["metrics"]["full_2022_2026"]
            holdout = row["metrics"]["holdout_2025_2026"]
            lines.append(
                f"| {candidate['name']} | {variant} | {full.get('trades')} | {full.get('profit_factor')} | "
                f"{full.get('return_pct')} | {full.get('max_drawdown_pct')} | {holdout.get('profit_factor')} | "
                f"{holdout.get('return_pct')} | {row['delta_vs_baseline']['full_return_pct']} | "
                f"{row['delta_vs_baseline']['holdout_return_pct']} | {row.get('factor_evidence', {})} |"
            )
        lines.append(
            f"| {candidate['name']} | baseline | {base.get('trades')} | {base.get('profit_factor')} | "
            f"{base.get('return_pct')} | {base.get('max_drawdown_pct')} | "
            f"{candidate['baseline']['holdout_2025_2026'].get('profit_factor')} | "
            f"{candidate['baseline']['holdout_2025_2026'].get('return_pct')} | 0 | 0 | n/a |"
        )
    lines += [
        "",
        "## Stress checks",
        "",
        "High-cost and very-low-participation stresses are reported for the unmodified baseline and the product-aggregated complete factor set. The geometric/arithmetic mean variants are additional non-stressed ablations, not promotion candidates.",
        "",
        "## Interpretation guardrails",
        "",
        "- Positive historical deltas do not authorize activation; the factors require independent forward evidence and the project's existing strict gates.",
        "- A factor with low coverage is not considered validated even when its backtest delta is positive.",
        "- The 2025-2026 range is a chronological robustness period, not a pristine blind test because prior research already inspected it.",
        "- Copy trading and native OKX Grid remain excluded from synthetic historical reconstruction because there is no full point-in-time signal record for their lead/grid states.",
    ]
    (out_dir / "adaptive_factors.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", default="bt_cache")
    parser.add_argument("--out", default="results")
    parser.add_argument("--snapshot-db", default=None,
                        help="optional read-only SQLite store containing research_snapshots for forward L2/fill evidence")
    args = parser.parse_args()
    run_adaptive_research(Path(args.cache), Path(args.out), args.snapshot_db)


if __name__ == "__main__":
    main()
