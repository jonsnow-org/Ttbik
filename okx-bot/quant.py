"""The quantitative overlay shared by the live engine and the backtest, so both size a trade the same way.

Which parts act is decided by evidence, not by code: `quant_policy.json` (written from the backtest results) switches each
part on or off. Every part can only shrink or skip a trade, or tighten a stop - the hard limits in risk.py stay in charge.
A missing or malformed policy file switches everything off.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path

import meta_model
import portfolio_opt
import regime_hmm
from strategies.base import atr

log = logging.getLogger("quant")
POLICY_PATH = Path(__file__).with_name("quant_policy.json")
WEIGHTS_PATH = Path(__file__).with_name("meta_model_weights.json")

OFF = {"regime_scaling": False, "vol_target": False, "correlation_limits": False, "meta_filter": False,
       "meta_sizing": False, "hedge_weights": False, "trail_atr_buffer": None, "trail_strategies": (),
       "maker_entries": False, "funding_arb": False, "funding_arb_live": False}

BREADTH_UNIVERSE = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "BNB-USDT-SWAP",
                    "DOGE-USDT-SWAP", "LINK-USDT-SWAP", "ADA-USDT-SWAP", "AVAX-USDT-SWAP", "LTC-USDT-SWAP")


def load_policy(path: Path = POLICY_PATH) -> dict:
    policy = dict(OFF)
    try:
        raw = json.loads(Path(path).read_text())
        for key in OFF:
            if key == "trail_strategies":
                v = raw.get(key)
                if isinstance(v, list):
                    policy[key] = tuple(x for x in v if isinstance(x, str))
            elif key == "trail_atr_buffer":
                v = raw.get(key)
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 5:
                    policy[key] = float(v)
            else:
                policy[key] = raw.get(key) is True
    except (OSError, ValueError, AttributeError):
        pass
    return policy


def momentum_ranks(universe: dict, end_ts: int, lookback: int = 30) -> dict[str, float]:
    """Cross-sectional percentile (0..1) of volatility-adjusted momentum using bars with ts <= end_ts only."""
    scores = {}
    for inst, rows in universe.items():
        hi = len(rows)
        while hi and rows[hi - 1].ts > end_ts:
            hi -= 1
        w = rows[max(0, hi - lookback - 1):hi]
        if len(w) < lookback + 1 or w[0].c <= 0:
            continue
        rets = [math.log(b.c / a.c) for a, b in zip(w, w[1:]) if a.c > 0 and b.c > 0]
        mean = sum(rets) / len(rets)
        sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1))
        scores[inst] = mean / sd if sd > 0 else 0.0
    order = sorted(scores, key=scores.get)
    return {inst: (i / (len(order) - 1) if len(order) > 1 else 0.5) for i, inst in enumerate(order)}


def market_view(btc_daily: list, universe_daily: dict) -> dict | None:
    """HMM + changepoint view of BTC with universe breadth; None when history is too short."""
    if len(btc_daily) < regime_hmm.MIN_BARS:
        return None
    window = btc_daily[-(regime_hmm.FIT_WINDOW + 60):]
    first = window[0].ts - 120 * 86_400_000
    trimmed = {k: [c for c in v if first <= c.ts <= window[-1].ts] for k, v in (universe_daily or {}).items()}
    breadth = regime_hmm.breadth_series(window, trimmed) if trimmed else None
    return regime_hmm.assess(window, breadth)


def entry_scale(policy: dict, *, inst: str, side: str, bar: str, history: list, view: dict | None, xs_rank: float | None,
                daily: dict, open_risks: list, allocation: float, budget: float, base_risk_pct: float,
                model: dict | None = None) -> tuple[float, str, dict]:
    """-> (multiplier in [0, 1] on the stop-risk budget, reason when 0, diagnostics).
    `daily` maps inst -> daily candles up to now (for correlation); `open_risks` = [(inst, side, stop_risk_usdt)]."""
    scale, info = 1.0, {}
    if view:
        info.update({"regime_probs": view["probs"], "p_cp": view["p_cp"], "regime_mult": view["risk_mult"]})
        if policy.get("regime_scaling"):
            scale *= view["risk_mult"]
    if model is not None:
        x = meta_model.features(history, side, view, xs_rank, bar)
        if x is not None:
            p, er = meta_model.predict(model, x)
            info.update({"p_win": p, "expected_r": er})
            if policy.get("meta_filter") and er <= 0:
                return 0.0, "negative_expectancy", info
            if policy.get("meta_sizing"):
                k = portfolio_opt.kelly_scale(p, meta_model.payoff_ratio(model), base_risk_pct)
                info["kelly_scale"] = k
                if k <= 0:
                    return 0.0, "kelly_no_edge", info
                scale *= k
    if policy.get("vol_target"):
        v = portfolio_opt.vol_target_scale(history, bars_per_day=6.0 if bar == "4H" else 1.0)
        info["vol_scale"] = v
        scale *= v
    if policy.get("correlation_limits") and open_risks:
        series = {}
        for name in {inst, *(r[0] for r in open_risks)}:
            rows = daily.get(name) or []
            if len(rows) >= 21:
                series[name] = portfolio_opt.returns_by_ts(rows[-121:])
        cov = portfolio_opt.ewma_cov(series)
        c = portfolio_opt.cluster_scale(inst, side, budget * scale, open_risks, cov, allocation)
        info["cluster_scale"] = c
        if c <= 0:
            return 0.0, "correlated_exposure", info
        scale *= c
    return max(0.0, min(1.0, scale)), "", info


def trail_buffer(policy: dict, strategy_id: str) -> float | None:
    """The ATR buffer for this strategy's exchange-side trailing stop, or None when its ratchet is not switched on."""
    return policy.get("trail_atr_buffer") if strategy_id in policy.get("trail_strategies", ()) else None


def exchange_stop_level(strategy, side: str, entry_ts: int, history: list, current_stop: float,
                        buffer_atr: float | None) -> float | None:
    """A tighter protective stop for an open position, or None. The level is the strategy's own trailing exit moved
    `buffer_atr` ATRs further away, so normal exits stay the close-based rule and this is the outage backstop."""
    if buffer_atr is None or strategy is None or not hasattr(strategy, "trail_level") or len(history) < 15:
        return None
    level = strategy.trail_level(side, entry_ts, history)
    if level is None:
        return None
    a = atr(history, 14)
    level = level - buffer_atr * a if side == "long" else level + buffer_atr * a
    last = history[-1].c
    if not math.isfinite(level) or level <= 0:
        return None
    if side == "long":
        return level if current_stop < level < last * 0.998 else None
    return level if current_stop > level > last * 1.002 else None
