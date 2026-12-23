"""Portfolio construction: EWMA covariance, correlation-cluster limits, volatility targeting, fractional Kelly, Hedge weights.

Every function here can only SHRINK a position relative to the hard rules in risk.py (or re-split an unchanged budget
between sleeves); none of them can raise per-trade risk, total stop risk or leverage above those rules.
"""
from __future__ import annotations

import math

EWMA_LAMBDA = 0.94
CLUSTER_RISK_PCT = 0.0225      # stop risk of one highly correlated, same-direction cluster (below the 3% total cap)
TARGET_DAILY_VOL = 0.045       # instrument daily volatility above which size shrinks proportionally
KELLY_FRACTION = 0.25
HEDGE_ETA = 1.5
HEDGE_MIN_TRADES = 20
HEDGE_WINDOW = 50


def returns_by_ts(candles) -> dict[int, float]:
    return {b.ts: math.log(b.c / a.c) for a, b in zip(candles, candles[1:]) if a.c > 0 and b.c > 0}


def ewma_cov(series: dict[str, dict[int, float]], lam: float = EWMA_LAMBDA, window: int = 120):
    """Zero-mean EWMA covariance on the timestamps all instruments share. -> {(a, b): cov}; {} with < 20 shared bars."""
    names = list(series)
    if not names:
        return {}
    shared = set(series[names[0]])
    for n in names[1:]:
        shared &= set(series[n])
    ts = sorted(shared)[-window:]
    if len(ts) < 20:
        return {}
    weights = [lam ** (len(ts) - 1 - i) for i in range(len(ts))]
    total = sum(weights)
    cols = {n: [series[n][t] for t in ts] for n in names}
    cov = {}
    for i, a in enumerate(names):
        for b in names[i:]:
            v = sum(w * x * y for w, x, y in zip(weights, cols[a], cols[b])) / total
            cov[(a, b)] = cov[(b, a)] = v
    return cov


def correlation(cov: dict, a: str, b: str) -> float | None:
    va, vb, c = cov.get((a, a)), cov.get((b, b)), cov.get((a, b))
    if not va or not vb or c is None or va <= 0 or vb <= 0:
        return None
    return max(-1.0, min(1.0, c / math.sqrt(va * vb)))


def cluster_scale(inst: str, side: str, new_risk: float, open_risks: list, cov: dict, allocation: float,
                  cap_pct: float = CLUSTER_RISK_PCT) -> float:
    """`open_risks` = [(inst, side, stop_risk_usdt)]. Shrinks the new trade so correlated same-direction risk stays <= cap.
    Unknown correlation is treated as 1 (crypto perps: assume they move together)."""
    if new_risk <= 0 or allocation <= 0:
        return 0.0
    sign = 1 if side == "long" else -1
    stacked = 0.0
    for other, other_side, risk_amount in open_risks:
        rho = 1.0 if other == inst else correlation(cov, inst, other)
        rho = 1.0 if rho is None else rho
        stacked += max(0.0, rho * sign * (1 if other_side == "long" else -1)) * max(0.0, risk_amount)
    room = allocation * cap_pct - stacked
    return max(0.0, min(1.0, room / new_risk))


def vol_target_scale(candles, target: float = TARGET_DAILY_VOL, lam: float = EWMA_LAMBDA, bars_per_day: float = 1.0) -> float:
    """min(1, target / EWMA daily volatility). 1.0 when there is not enough data (hard risk limits still apply)."""
    rets = [r for _, r in sorted(returns_by_ts(candles).items())][-120:]
    if len(rets) < 20:
        return 1.0
    var = rets[0] ** 2
    for r in rets[1:]:
        var = lam * var + (1 - lam) * r * r
    vol = math.sqrt(var * bars_per_day)
    return min(1.0, target / vol) if vol > 0 else 1.0


def kelly_fraction(p_win: float, payoff: float) -> float:
    """Full-Kelly fraction of capital to lose-at-stop for a bet winning `payoff` R with probability p (0 when edge <= 0)."""
    if not (0.0 < p_win < 1.0) or payoff <= 0:
        return 0.0
    return max(0.0, p_win - (1.0 - p_win) / payoff)


def kelly_scale(p_win: float, payoff: float, base_risk_pct: float, fraction: float = KELLY_FRACTION) -> float:
    """Multiplier in [0, 1] on the strategy's own risk: min(1, fraction*Kelly / base)."""
    if base_risk_pct <= 0:
        return 0.0
    return min(1.0, fraction * kelly_fraction(p_win, payoff) / base_risk_pct)


def hedge_weights(base: dict[str, float], returns: dict[str, list[float]], eta: float = HEDGE_ETA,
                  min_trades: int = HEDGE_MIN_TRADES, window: int = HEDGE_WINDOW, max_single: float = 0.50) -> dict[str, float]:
    """Exponentially weighted (Hedge) re-split of the sleeve budget on rolling risk-adjusted realised returns.

    `returns[sid]` are chronological per-trade R multiples (already out of sample: they are realised results). Sleeves with
    fewer than `min_trades` stay neutral. Drift damping: when the recent half disagrees in sign with the older half the
    sleeve's score is halved. The total budget never grows and each multiplier stays within [0.5, 1.25]."""
    if not base:
        return {}
    factor = {}
    for sid in base:
        rows = list(returns.get(sid) or [])[-window:]
        if len(rows) < min_trades:
            factor[sid] = 1.0
            continue
        mean = sum(rows) / len(rows)
        sd = math.sqrt(sum((r - mean) ** 2 for r in rows) / (len(rows) - 1))
        score = mean / sd if sd > 0 else 0.0
        half = len(rows) // 2
        if sum(rows[:half]) * sum(rows[half:]) < 0:
            score *= 0.5
        factor[sid] = max(0.5, min(1.25, math.exp(eta * score)))
    total = sum(base.values())
    raw = {s: base[s] * factor[s] for s in base}
    norm = min(1.0, total / sum(raw.values())) if sum(raw.values()) > 0 else 0.0
    return {s: min(max_single, math.floor(v * norm * 10_000) / 10_000) for s, v in raw.items()}
