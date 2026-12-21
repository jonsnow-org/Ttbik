"""Microstructure gates for live signals: funding crowding, liquidity and abrupt OI unwinds."""
from __future__ import annotations

import math

MAX_ABS_FUNDING_RATE = 0.0006       # per funding interval (not annualised)
MAX_SPREAD_PCT = 0.0020             # 20 bps top-of-book spread
MAX_OI_DROP_10M_PCT = -15.0
OI_SURGE_10M_PCT = 20.0


def evaluate_derivatives_signal(side: str, context: dict) -> tuple[bool, float, str]:
    """Return (allowed, risk multiplier, reason). Missing data fails closed."""
    try:
        funding = float(context["funding_rate"])
        spread = context.get("spread_pct")
        spread = None if spread is None else float(spread)
        oi_change = context.get("oi_change_10m_pct")
        oi_change = None if oi_change is None else float(oi_change)
    except (KeyError, TypeError, ValueError):
        return False, 0.0, "derivatives_context_invalid"

    if spread is None or spread < 0 or spread > MAX_SPREAD_PCT:
        return False, 0.0, "spread_too_wide"
    if oi_change is None or not math.isfinite(oi_change):
        return False, 0.0, "open_interest_history_warming"
    if side == "long" and funding >= MAX_ABS_FUNDING_RATE:
        return False, 0.0, "long_funding_crowded"
    if side == "short" and funding <= -MAX_ABS_FUNDING_RATE:
        return False, 0.0, "short_funding_crowded"
    if oi_change is not None and oi_change <= MAX_OI_DROP_10M_PCT:
        return False, 0.0, "open_interest_unwind"

    scale = 1.0
    if oi_change is not None and oi_change >= OI_SURGE_10M_PCT:
        scale = 0.70
    return True, scale, "ok"
