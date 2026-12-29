"""4-hour volume breakout, long only, across the ten liquid perps, with a wide ATR trailing stop.

Developed from the engineer's "volatility breakout" candidate (see RESEARCH.md). As written it did not pass; requiring a much
larger volume burst, buying only while BTC is in its daily uptrend and letting the trade run behind an 8xATR trail did."""
from __future__ import annotations

from statistics import median

from .base import Signal, atr
from .breakout import ChannelBreakout4H
from .momentum import UNIVERSE

# Extra coins for this method only, picked on 2023-24 results and checked on 2025-26 (RESEARCH.md 2026-12-29).
EXTRA = tuple(f"{c}-USDT-SWAP" for c in ("BCH", "HBAR", "PEPE", "SUI", "THETA", "WLD", "XLM"))


class VolumeBreakout4H(ChannelBreakout4H):
    id = "volume4h"
    instruments = UNIVERSE + EXTRA
    risk_per_trade = 0.005
    max_positions = 5
    ENTRY_N, VOL_X, ATR_UP, STOP_K, TRAIL_K = 20, 3.0, 1.1, 1.5, 8.0

    def signal_from(self, inst, cs):
        if len(cs) < 40:
            return None
        last, prev = cs[-1], cs[-1 - self.ENTRY_N:-1]
        a, before = atr(cs, self.ATR_N), atr(cs[:-5], self.ATR_N)
        usual = median(x.vq for x in prev)
        if a <= 0 or before <= 0 or usual <= 0 or a < self.ATR_UP * before or last.vq < self.VOL_X * usual:
            return None
        high = max(x.h for x in prev)
        if last.c <= high:
            return None
        return Signal(self.id, inst, "long", last.c, last.c - self.STOP_K * a, None,
                      f"close {last.c:g} above the {self.ENTRY_N}-bar (4H) high on {last.vq / usual:.1f}x volume", last.ts)
