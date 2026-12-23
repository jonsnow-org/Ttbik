"""Funding / basis extreme reversal: fade a crowded perp once price stops confirming the crowd. Research sleeve.

OKX serves only about three months of funding history, so this cannot be validated on OKX data alone; it stays out of the
live REGISTRY. backtest/research_quant.py measures it with another exchange's public funding history as a labelled proxy.
"""
from __future__ import annotations

import math

from .base import Signal, Strategy, atr

Z_IN, Z_OUT, STOP_K, MAX_BARS, RECENT, BASE = 2.0, 0.5, 2.0, 5, 3, 90


def funding_z(daily_funding: list[float], recent: int = RECENT, base: int = BASE) -> float | None:
    """z-score of the recent mean daily funding against the preceding `base` days."""
    if len(daily_funding) < base // 2 + recent:
        return None
    hist = daily_funding[-(base + recent):-recent]
    mean = sum(hist) / len(hist)
    sd = math.sqrt(sum((x - mean) ** 2 for x in hist) / max(1, len(hist) - 1))
    if sd <= 0:
        return None
    return (sum(daily_funding[-recent:]) / recent - mean) / sd


class FundingReversal(Strategy):
    id = "funding_reversal"
    bar = "1D"
    risk_per_trade = 0.0075
    max_leverage = 2.0
    max_positions = 3

    def __init__(self, funding: dict[str, dict[int, float]], instruments: tuple[str, ...]):
        self.funding, self.instruments = funding, instruments      # inst -> {UTC day start ms: summed funding}

    def _z(self, inst, ts):
        days = self.funding.get(inst) or {}
        series = [days[k] for k in sorted(k for k in days if k <= ts)[-(BASE + RECENT):]]
        return funding_z(series)

    def signal_from(self, inst, cs):
        if len(cs) < 20:
            return None
        z, a, last = self._z(inst, cs[-1].ts), atr(cs, 14), cs[-1]
        if z is None or a <= 0 or abs(z) < Z_IN:
            return None
        if z > 0 and last.c < cs[-2].c:        # crowded longs and the price has stopped rising
            return Signal(self.id, inst, "short", last.c, last.c + STOP_K * a, None, f"funding z {z:+.1f}, longs crowded", last.ts)
        if z < 0 and last.c > cs[-2].c:
            return Signal(self.id, inst, "long", last.c, last.c - STOP_K * a, None, f"funding z {z:+.1f}, shorts crowded", last.ts)
        return None

    def exit_for(self, side, entry_ts, entry, cs):
        if sum(1 for c in cs if c.ts > entry_ts) >= MAX_BARS:
            return True, f"time stop {MAX_BARS} bars"
        return False, ""
