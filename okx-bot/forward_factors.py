"""Forward-only risk-factor challengers for the independent paper portfolios.

All factors are monotonic risk reductions. Missing/stale evidence is neutral and explicitly
reported; this module has no exchange order client and cannot alter a live position.
"""
from __future__ import annotations

import math
import statistics
from statistics import NormalDist

import portfolio_opt

DAY_MS = 86_400_000
FOUR_HOURS_MS = 14_400_000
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
FACTOR_BOOKS = {
    "factor_mtf": ("mtf_trend",),
    "factor_basis": ("basis",),
    "factor_funding": ("settled_funding",),
    "factor_liquidity": ("liquidity_proxy",),
    "factor_l2": ("l2_depth",),
    "factor_slippage": ("actual_slippage",),
    "factor_recent": ("recent_performance",),
    "factor_correlation": ("correlation_exposure",),
    "factor_product": FACTOR_NAMES,
    "factor_geometric": FACTOR_NAMES,
    "factor_arithmetic": FACTOR_NAMES,
}
AGGREGATION = {
    "factor_product": "product",
    "factor_geometric": "geometric_mean",
    "factor_arithmetic": "arithmetic_mean",
}
BAR_MS = {"1D": DAY_MS, "4H": FOUR_HOURS_MS, "1H": 3_600_000}


def _finite(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _completed(rows, bar: str, decision_ts: int):
    duration = BAR_MS.get(bar)
    if duration is None:
        return []
    return [row for row in (rows or []) if int(row.ts) + duration <= int(decision_ts)]


def _ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    alpha = 2.0 / (period + 1.0)
    result = float(values[0])
    for value in values[1:]:
        result = alpha * float(value) + (1.0 - alpha) * result
    return result


def _trend_direction(rows, bar: str, decision_ts: int) -> int | None:
    completed = _completed(rows, bar, decision_ts)[-160:]
    closes = [float(row.c) for row in completed if _finite(row.c) is not None and float(row.c) > 0]
    if len(closes) < 61:
        return None
    average = _ema(closes[-100:], 50)
    if average is None:
        return None
    roc20 = closes[-1] / closes[-21] - 1.0
    roc60 = closes[-1] / closes[-61] - 1.0
    if closes[-1] > average and roc20 > 0 and roc60 > 0:
        return 1
    if closes[-1] < average and roc20 < 0 and roc60 < 0:
        return -1
    return 0


def mtf_trend_scale(inst: str, side: str, decision_ts: int, daily, four_hour) -> float | None:
    daily_dir = _trend_direction(daily, "1D", decision_ts)
    four_dir = _trend_direction(four_hour, "4H", decision_ts)
    if daily_dir is None or four_dir is None:
        return None
    desired = 1 if side == "long" else -1
    daily_opposes = daily_dir == -desired
    four_opposes = four_dir == -desired
    if daily_opposes and four_opposes:
        return 0.60
    if daily_opposes or four_opposes:
        return 0.82
    return 1.0


def basis_scale(inst: str, side: str, decision_ts: int, current_basis,
                snapshots: list[dict], *, bar: str = "1D",
                current_ts: int | None = None) -> float | None:
    basis = _finite(current_basis)
    stamp = int(current_ts or decision_ts)
    if basis is None or stamp <= 0 or stamp > int(decision_ts) or int(decision_ts) - stamp > SNAPSHOT_MAX_AGE_MS:
        return None
    sign = 1.0 if side == "long" else -1.0
    adverse = sign * basis * 10_000.0
    if adverse <= 0:
        return 1.0
    duration = BAR_MS.get(bar, DAY_MS)
    cutoff = int(decision_ts) - 90 * DAY_MS
    prior = []
    for row in snapshots:
        if str(row.get("inst") or "") != inst or not cutoff <= int(row.get("ts") or 0) < int(decision_ts):
            continue
        value = _finite((row.get("payload") or {}).get("basis_pct"))
        if value is not None and sign * value > 0:
            prior.append(sign * value * 10_000.0)
    prior.sort()
    threshold = 5.0
    if len(prior) >= 20:
        threshold = max(5.0, prior[min(len(prior) - 1, math.ceil(0.90 * len(prior)) - 1)])
    excess = adverse - threshold
    if excess <= 0:
        return 1.0
    return max(0.65, 1.0 - 0.35 * min(1.0, excess / max(threshold, 5.0)))


def settled_funding_scale(inst: str, side: str, decision_ts: int, snapshots: list[dict]) -> float | None:
    cutoff = int(decision_ts) - 30 * DAY_MS
    events = {}
    for row in snapshots:
        if str(row.get("inst") or "") != inst or int(row.get("ts") or 0) > int(decision_ts):
            continue
        payload = row.get("payload") or {}
        # realized_rate is the only accepted field; never substitute a predicted fundingRate.
        event_ts = payload.get("funding_time")
        rate = _finite(payload.get("realized_rate"))
        try:
            event_ts = int(event_ts)
        except (TypeError, ValueError):
            continue
        if rate is not None and cutoff <= event_ts <= int(decision_ts):
            events[event_ts] = rate
    latest = sorted(events.items())[-3:]
    if len(latest) < 2:
        return None
    mean_rate = sum(rate for _, rate in latest) / len(latest)
    adverse_bps = (1.0 if side == "long" else -1.0) * mean_rate * 10_000.0
    if adverse_bps <= 0:
        return 1.0
    return max(0.50, 1.0 - 0.40 * min(1.0, adverse_bps / 5.0))


def liquidity_proxy_scale(strategy, history, decision_ts: int, allocation: float, share: float) -> float | None:
    rows = _completed(history, getattr(strategy, "bar", "1D"), decision_ts)[-20:]
    if len(rows) < 10:
        return None
    volumes = [float(row.vq) for row in rows if _finite(row.vq) is not None and float(row.vq) > 0]
    if len(volumes) < 10:
        return None
    leverage = max(1.0, min(3.0, float(getattr(strategy, "max_leverage", 1.0))))
    target = max(0.0, float(allocation) * max(0.0, float(share)) * leverage)
    average_volume = sum(volumes) / len(volumes)
    if target <= 0 or average_volume <= 0:
        return None
    participation = target / average_volume
    volume_scale = min(1.0, math.sqrt(0.01 / max(participation, 1e-12)))
    ranges = [(float(row.h) - float(row.l)) / float(row.c) * 10_000.0
              for row in rows if float(row.c) > 0]
    if not ranges:
        return None
    average_range = sum(ranges) / len(ranges)
    range_scale = 1.0 if average_range <= 250.0 else max(0.65, 250.0 / average_range)
    return max(0.35, min(1.0, volume_scale * range_scale))


def l2_depth_scale(context: dict, decision_ts: int, allocation: float, share: float, strategy) -> float | None:
    if not isinstance(context, dict):
        return None
    stamp = _finite(context.get("book_timestamp"))
    spread = _finite(context.get("spread_pct"))
    bid = _finite(context.get("bid_depth_10bps_usdt"))
    ask = _finite(context.get("ask_depth_10bps_usdt"))
    if stamp is None or spread is None or bid is None or ask is None:
        return None
    stamp = int(stamp)
    if stamp <= 0 or stamp > int(decision_ts) or int(decision_ts) - stamp > SNAPSHOT_MAX_AGE_MS:
        return None
    if spread < 0 or min(bid, ask) <= 0:
        return None
    target = max(0.0, float(allocation) * max(0.0, float(share))
                * max(1.0, min(3.0, float(getattr(strategy, "max_leverage", 1.0)))))
    if target <= 0:
        return None
    spread_bps = spread * 10_000.0
    spread_scale = 1.0 if spread_bps <= 8.0 else max(0.45, 1.0 - (spread_bps - 8.0) / 40.0)
    depth_ratio = min(bid, ask) / max(2.0 * target, 1.0)
    depth_scale = min(1.0, math.sqrt(max(0.0, depth_ratio)))
    return max(0.35, min(1.0, spread_scale * depth_scale))


def actual_slippage_scale(strategy_id: str, inst: str, decision_ts: int,
                          snapshots: list[dict], minimum_samples: int = 8) -> float | None:
    cutoff = int(decision_ts) - 90 * DAY_MS
    values = []
    for row in snapshots:
        if str(row.get("inst") or "") != inst or not cutoff <= int(row.get("ts") or 0) <= int(decision_ts):
            continue
        if str(row.get("snapshot_key") or "").rsplit(":", 1)[-1] != strategy_id:
            continue
        payload = row.get("payload") or {}
        if payload.get("reference_source") != "top_of_book":
            continue
        slip = _finite(payload.get("slippage_bps"))
        if slip is not None:
            values.append(slip)
    if len(values) < minimum_samples:
        return None
    values.sort()
    p90 = values[min(len(values) - 1, math.ceil(0.90 * len(values)) - 1)]
    if p90 <= 3.0:
        return 1.0
    return max(0.40, 1.0 - 0.02 * min(30.0, p90 - 3.0))


def recent_performance_scale(strategy_id: str, inst: str, decision_ts: int,
                             closed_trades: list[dict]) -> float | None:
    cutoff = int(decision_ts) - 180 * DAY_MS
    eligible = [
        trade for trade in closed_trades
        if trade.get("strategy") == strategy_id
        and cutoff <= int(trade.get("exit_ts") or 0) < int(decision_ts)
    ]
    eligible.sort(key=lambda trade: int(trade.get("exit_ts") or 0))
    local = [trade for trade in eligible if trade.get("inst") == inst]
    if len(local) >= 20:
        chosen = local[-40:]
    elif len(eligible) >= 30:
        chosen = eligible[-40:]
    else:
        return None
    net_r = []
    for trade in chosen:
        entry = _finite(trade.get("entry"))
        stop = _finite(trade.get("stop"))
        notional = _finite(trade.get("notional"))
        pnl = _finite(trade.get("net_pnl"))
        if entry is None or stop is None or notional is None or pnl is None or entry <= 0:
            continue
        initial_risk = notional * abs(entry - stop) / entry
        if initial_risk <= 0:
            continue
        net_r.append(max(-3.0, min(5.0, pnl / initial_risk)))
    if len(net_r) < 20:
        return None
    mean_r = statistics.mean(net_r)
    std_r = statistics.stdev(net_r) if len(net_r) > 1 else 0.0
    probability_negative = (1.0 if mean_r < 0 else 0.0) if std_r <= 1e-9 else NormalDist().cdf(-mean_r / (std_r / math.sqrt(len(net_r))))
    if probability_negative <= 0.80:
        return 1.0
    confidence = min(1.0, max(0.0, (probability_negative - 0.80) / 0.20))
    return max(0.70, 1.0 - 0.30 * confidence)


def correlation_exposure_scale(strategy, signal, decision_ts: int, open_positions: list[dict],
                               daily_by_inst: dict[str, list], allocation: float, share: float) -> float | None:
    if not open_positions:
        return 1.0
    candidate_rows = daily_by_inst.get(signal.inst) or []
    candidate_returns = portfolio_opt.returns_by_ts(_completed(candidate_rows, "1D", decision_ts)[-121:])
    if len(candidate_returns) < 20:
        return None
    instruments = {signal.inst}
    open_risks = []
    for position in open_positions:
        inst = str(position.get("inst") or "")
        instruments.add(inst)
        entry = _finite(position.get("entry"))
        stop = _finite(position.get("stop"))
        notional = _finite(position.get("notional"))
        if entry is None or stop is None or notional is None or entry <= 0:
            return 0.0   # unknown stop risk is never treated as zero
        stop_risk = notional * abs(entry - stop) / entry
        if stop_risk > 0:
            open_risks.append((inst, str(position.get("side") or ""), stop_risk))
    series = {
        inst: portfolio_opt.returns_by_ts(_completed(daily_by_inst.get(inst) or [], "1D", decision_ts)[-121:])
        for inst in instruments
    }
    covariance = portfolio_opt.ewma_cov({inst: values for inst, values in series.items() if len(values) >= 20})
    candidate_risk = max(0.0, float(allocation) * max(0.0, float(share))
                         * max(0.0, float(getattr(strategy, "risk_per_trade", 0.0))))
    if candidate_risk <= 0:
        return 0.0
    return portfolio_opt.cluster_scale(signal.inst, signal.side, candidate_risk, open_risks, covariance, allocation)


def decision_time(context: dict | None, now_ms: int) -> int:
    """The moment of the decision: the order book is fetched just after ``now_ms`` was taken, so its stamp is the later one.

    Without this every freshly fetched book looked like future data and the basis and depth factors were always missing.
    """
    stamp = _finite((context or {}).get("book_timestamp"))
    if stamp is not None and 0 < stamp - int(now_ms) <= 5 * 60_000:
        return int(stamp)
    return int(now_ms)


def calculate_scales(*, strategy, signal, decision_ts: int, history: list, daily: list, four_hour: list,
                     context: dict, market_snapshots: list[dict], funding_snapshots: list[dict],
                     execution_snapshots: list[dict], baseline_closed: list[dict],
                     open_positions: list[dict], daily_by_inst: dict[str, list],
                     allocation: float, share: float) -> dict[str, float | None]:
    return {
        "mtf_trend": mtf_trend_scale(signal.inst, signal.side, decision_ts, daily, four_hour),
        "basis": basis_scale(signal.inst, signal.side, decision_ts, (context or {}).get("basis_pct"),
                             market_snapshots, bar=getattr(strategy, "bar", "1D"),
                             current_ts=(context or {}).get("book_timestamp")),
        "settled_funding": settled_funding_scale(signal.inst, signal.side, decision_ts, funding_snapshots),
        "liquidity_proxy": liquidity_proxy_scale(strategy, history, decision_ts, allocation, share),
        "l2_depth": l2_depth_scale(context or {}, decision_ts, allocation, share, strategy),
        "actual_slippage": actual_slippage_scale(strategy.id, signal.inst, decision_ts, execution_snapshots),
        "recent_performance": recent_performance_scale(strategy.id, signal.inst, decision_ts, baseline_closed),
        "correlation_exposure": correlation_exposure_scale(strategy, signal, decision_ts, open_positions,
                                                           daily_by_inst, allocation, share),
    }


def aggregate(scales: dict[str, float | None], names: tuple[str, ...], method: str = "product") -> float:
    if method not in {"product", "geometric_mean", "arithmetic_mean"}:
        raise ValueError(f"unsupported factor aggregation: {method}")
    available = []
    for name in names:
        value = _finite(scales.get(name))
        if value is not None:
            available.append(max(0.0, min(1.0, value)))
    if not available:
        return 1.0
    if method == "product":
        result = math.prod(available)
    elif method == "geometric_mean":
        result = math.prod(available) ** (1.0 / len(available))
    else:
        result = sum(available) / len(available)
    return max(0.0, min(1.0, result))


def record_evidence(book: dict, names: tuple[str, ...], values: dict[str, float | None]) -> None:
    evidence = book.setdefault("factor_evidence", {
        "evaluations": 0, "available": {}, "missing": {}, "reduced": {}, "scale_sum": {},
    })
    evidence["evaluations"] = int(evidence.get("evaluations") or 0) + 1
    for name in names:
        value = _finite(values.get(name))
        bucket = "available" if value is not None else "missing"
        counts = evidence.setdefault(bucket, {})
        counts[name] = int(counts.get(name) or 0) + 1
        if value is not None:
            total = evidence.setdefault("scale_sum", {})
            total[name] = float(total.get(name) or 0.0) + value
            if value < 0.999999:
                reduced = evidence.setdefault("reduced", {})
                reduced[name] = int(reduced.get(name) or 0) + 1
