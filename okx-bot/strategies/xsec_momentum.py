"""Cross-sectional relative momentum, long the strongest / short the weakest perps (market neutral). Research sleeve.

Pure ranking and sizing; backtest/research_quant.py replays it. It is NOT in the live REGISTRY: a paired long/short basket is
only offered once it passes the walk-forward rule.
"""
from __future__ import annotations

import math

from .base import atr

UNIVERSE = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "BNB-USDT-SWAP", "DOGE-USDT-SWAP",
            "LINK-USDT-SWAP", "ADA-USDT-SWAP", "AVAX-USDT-SWAP", "LTC-USDT-SWAP", "DOT-USDT-SWAP", "TRX-USDT-SWAP",
            "BCH-USDT-SWAP", "NEAR-USDT-SWAP", "ATOM-USDT-SWAP", "UNI-USDT-SWAP", "FIL-USDT-SWAP", "ETC-USDT-SWAP")
LOOKBACK, LEGS, REBALANCE_DAYS, STOP_K, CARRY_WEIGHT = 30, 2, 7, 3.0, 10.0
MIN_UNIVERSE = 8


def score(rows, funding_daily: float = 0.0, lookback: int = LOOKBACK) -> tuple[float, float] | None:
    """-> (volatility-adjusted momentum minus funding carry, daily volatility) from closed bars."""
    w = rows[-(lookback + 1):]
    if len(w) < lookback + 1:
        return None
    rets = [math.log(b.c / a.c) for a, b in zip(w, w[1:]) if a.c > 0 and b.c > 0]
    mean = sum(rets) / len(rets)
    vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1))
    if vol <= 0:
        return None
    return sum(rets) / (vol * math.sqrt(len(rets))) - CARRY_WEIGHT * funding_daily / vol, vol


def targets(universe: dict, funding_daily: dict | None = None, legs: int = LEGS) -> list[tuple[str, str, float, float]]:
    """-> [(inst, side, weight, stop)]; each side holds half of the gross book, inverse-volatility weighted."""
    scored = {}
    for inst, rows in universe.items():
        s = score(rows, (funding_daily or {}).get(inst, 0.0))
        if s:
            scored[inst] = s
    if len(scored) < max(MIN_UNIVERSE, 2 * legs):
        return []
    order = sorted(scored, key=lambda k: scored[k][0])
    out = []
    for side, names in (("long", order[-legs:]), ("short", order[:legs])):
        inv = {n: 1.0 / scored[n][1] for n in names}
        total = sum(inv.values())
        for n in names:
            last, a = universe[n][-1].c, atr(universe[n], 14)
            stop = last - STOP_K * a if side == "long" else last + STOP_K * a
            out.append((n, side, 0.5 * inv[n] / total, stop))
    return out
