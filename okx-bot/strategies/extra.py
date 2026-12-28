"""Two more of the engineer's ideas, in their best tested form, offered as signal cards only (manual mode).

Neither passed the evidence rule strongly enough for the bot to trade it with money by itself (see RESEARCH.md)."""
from __future__ import annotations

from statistics import median

from .base import Signal, adx, atr, ema, rsi
from .breakout import ChannelBreakout4H
from .momentum import UNIVERSE


def _volume_times(cs) -> float:
    usual = median(x.vq for x in cs[-21:-1])
    return cs[-1].vq / usual if usual > 0 else 0.0


class StrongMomentum4H(ChannelBreakout4H):
    id = "momentum_x"
    instruments = UNIVERSE
    risk_per_trade = 0.005
    max_positions = 5
    STOP_K, TRAIL_K = 2.0, 8.0

    def signal_from(self, inst, cs):
        if len(cs) < 60:
            return None
        last, a = cs[-1], atr(cs, 14)
        now, ago = adx(cs, 14), adx(cs[:-3], 14)
        closes = [c.c for c in cs]
        if a <= 0 or now is None or ago is None or now < 30 or now <= ago or _volume_times(cs) < 2.0:
            return None
        strength = rsi(closes, 14)
        if strength < 65 or last.c <= ema(closes, 50):
            return None
        return Signal(self.id, inst, "long", last.c, last.c - self.STOP_K * a, None,
                      f"strong 4H momentum: ADX {now:.0f} rising, RSI {strength:.0f}", last.ts)


class FilteredTrend4H(ChannelBreakout4H):
    id = "trend_x"
    STOP_K, TRAIL_K = 1.5, 4.0

    def signal_from(self, inst, cs):
        if len(cs) < 220:
            return None
        last, prev, a = cs[-1], cs[-56:-1], atr(cs, 14)
        strength = adx(cs, 14)
        if a <= 0 or strength is None or strength < 20 or _volume_times(cs) < 1.2:
            return None
        base = ema([c.c for c in cs], 200)
        for side, broke, sign in (("long", last.c > max(x.h for x in prev) and last.c > base, 1),
                                  ("short", last.c < min(x.l for x in prev) and last.c < base, -1)):
            if broke:
                return Signal(self.id, inst, side, last.c, last.c - sign * self.STOP_K * a, None,
                              f"4H 55-bar break with EMA200, ADX {strength:.0f} and volume", last.ts)
        return None
