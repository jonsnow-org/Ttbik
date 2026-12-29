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

import portfolio_opt
from strategies.base import atr

log = logging.getLogger("quant")
POLICY_PATH = Path(__file__).with_name("quant_policy.json")

OFF = {"vol_target": False, "correlation_limits": False, "trail_atr_buffer": None, "trail_strategies": ()}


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


def entry_scale(policy: dict, *, inst: str, side: str, bar: str, history: list, daily: dict, open_risks: list,
                allocation: float, budget: float, base_risk_pct: float) -> tuple[float, str, dict]:
    """-> (multiplier in [0, 1] on the stop-risk budget, reason when 0, diagnostics).
    `daily` maps inst -> daily candles up to now (for correlation); `open_risks` = [(inst, side, stop_risk_usdt)]."""
    scale, info = 1.0, {}
    if policy.get("vol_target"):
        v = portfolio_opt.vol_target_scale(history, bars_per_day={"4H": 6.0, "1H": 24.0, "15m": 96.0}.get(bar, 1.0))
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
        info["cluster_room"] = portfolio_opt.cluster_room(inst, side, open_risks, cov, allocation)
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
