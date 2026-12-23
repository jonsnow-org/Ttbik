"""Microstructure gates for live signals: funding crowding, liquidity and abrupt OI unwinds."""
from __future__ import annotations

import math

import ws_feed

MAX_ABS_FUNDING_RATE = 0.0006       # per funding interval (not annualised)
MAX_SPREAD_PCT = 0.0020             # 20 bps top-of-book spread
MAX_OI_DROP_10M_PCT = -15.0
OI_SURGE_10M_PCT = 20.0
MIN_NEAR_BOOK_DEPTH_USDT = 2500.0
FULL_NEAR_BOOK_DEPTH_USDT = 10000.0


ADVERSE_BLOCK = -0.5            # composite edge at or below this (with 3+ independent readings) blocks the entry
EDGE_WEIGHTS = {"book": 1.0, "ofi": 1.0, "taker": 1.5, "basis": 1.0, "crowd": 1.0, "funding": 1.0}
FLOW_KEYS = ("book", "ofi", "taker")


def _reading(context: dict, key: str) -> float | None:
    try:
        value = float(context[key])
    except (KeyError, TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _clip(x: float) -> float:
    return max(-1.0, min(1.0, x))


def microstructure_edge(side: str, context: dict) -> tuple[float, dict]:
    """Composite score in [-1, 1] for trading `side` now: flow confirmation (positive) against crowding (negative).
    Each available reading contributes; missing ones are left out (never invented)."""
    d = 1.0 if side == "long" else -1.0
    parts = {}
    v = _reading(context, "book_imbalance_10bps")
    if v is not None:
        parts["book"] = _clip(d * v)
    v = _reading(context, "order_flow_imbalance")
    if v is not None:
        parts["ofi"] = _clip(d * v)
    v = _reading(context, "taker_buy_ratio")
    if v is not None:
        parts["taker"] = _clip(d * (v - 0.5) * 4.0)                  # 75% buyer-initiated = full score
    v = _reading(context, "basis_pct")
    if v is not None:
        parts["basis"] = min(0.0, _clip(-d * v / 0.002))             # only a premium paid in our direction counts against
    v = _reading(context, "long_short_ratio")
    if v is not None and v > 0:
        parts["crowd"] = min(0.0, _clip(-d * math.log(v) / math.log(3.0) + 0.25))   # crowd already positioned like us
    v = _reading(context, "funding_rate")
    if v is not None:
        parts["funding"] = min(0.0, _clip(-d * v / MAX_ABS_FUNDING_RATE + 0.25))
    weight = sum(EDGE_WEIGHTS[k] for k in parts)
    return (sum(EDGE_WEIGHTS[k] * x for k, x in parts.items()) / weight if weight else 0.0), parts


def live_taker(live: dict | None) -> float | None:
    """Five-minute taker buy ratio from the websocket, once it has seen enough trades to mean something."""
    if not live or live.get("history_s", 0) < ws_feed.MIN_FLOW_HISTORY_S or live.get("trades_5m", 0) < ws_feed.MIN_FLOW_TRADES:
        return None
    return live.get("taker_buy_ratio_5m")


def live_ofi(live: dict | None) -> float | None:
    if not live or live.get("history_s", 0) < ws_feed.MIN_FLOW_HISTORY_S:
        return None
    return live.get("ofi_1m")


def apply_live(context: dict, live: dict | None) -> dict:
    """Overlay fresh websocket readings on a REST context. Near-touch depth stays from the 20-level REST book;
    without a fresh feed the context is returned unchanged."""
    if not live:
        return context
    out = {**context, "spread_pct": live["spread_bps"] / 10_000, "book_imbalance_10bps": live["obi"],
           "microprice": live["microprice"], "live_feed": True}
    taker, flow = live_taker(live), live_ofi(live)
    if taker is not None:
        out["taker_buy_ratio"] = taker
    if flow is not None:
        out["order_flow_imbalance"] = flow
    for key in ("cvd_1m", "cvd_5m", "cvd_15m"):
        out[key] = live.get(key)
    return out


def evaluate_derivatives_signal(side: str, context: dict) -> tuple[bool, float, str]:
    """Return (allowed, risk multiplier, reason). Missing data fails closed."""
    try:
        funding = float(context["funding_rate"])
        spread = context.get("spread_pct")
        spread = None if spread is None else float(spread)
        oi_change = context.get("oi_change_10m_pct")
        oi_change = None if oi_change is None else float(oi_change)
        depth_key = "ask_depth_10bps_usdt" if side == "long" else "bid_depth_10bps_usdt"
        side_depth = float(context[depth_key])
    except (KeyError, TypeError, ValueError):
        return False, 0.0, "derivatives_context_invalid"

    if not math.isfinite(funding):
        return False, 0.0, "derivatives_context_invalid"
    if spread is None or not math.isfinite(spread) or spread < 0 or spread > MAX_SPREAD_PCT:
        return False, 0.0, "spread_too_wide"
    if side not in {"long", "short"} or not math.isfinite(side_depth) or side_depth < 0:
        return False, 0.0, "orderbook_depth_invalid"
    if side_depth < MIN_NEAR_BOOK_DEPTH_USDT:
        return False, 0.0, "orderbook_depth_too_thin"
    if oi_change is None or not math.isfinite(oi_change):
        return False, 0.0, "open_interest_history_warming"
    if side == "long" and funding >= MAX_ABS_FUNDING_RATE:
        return False, 0.0, "long_funding_crowded"
    if side == "short" and funding <= -MAX_ABS_FUNDING_RATE:
        return False, 0.0, "short_funding_crowded"
    if oi_change is not None and oi_change <= MAX_OI_DROP_10M_PCT:
        return False, 0.0, "open_interest_unwind"

    edge, parts = microstructure_edge(side, context)
    if edge <= ADVERSE_BLOCK and len(parts) >= 3 and any(parts.get(k, 0.0) < 0 for k in FLOW_KEYS):
        return False, 0.0, "adverse_order_flow"

    scale = min(1.0, math.sqrt(side_depth / FULL_NEAR_BOOK_DEPTH_USDT))
    if edge < 0:                      # evidence against the trade only ever shrinks it (never below half)
        scale *= max(0.5, 1.0 + edge)
    if oi_change is not None and oi_change >= OI_SURGE_10M_PCT:
        scale = min(scale, 0.70)
    return True, scale, "ok"
