"""More chances for Auto, each at a small fixed risk (0.1% of the account). Evidence: RESEARCH.md 2026-12-30.

* trend_x_wide, momentum4h_wide: the unchanged 4-hour rules on 20 more coins, as their own sleeves so the original
  coins keep their own slots and priority.
* breakout1h: a close beyond the 120-hour (5-day) range on the hourly chart, in the direction of EMA200 and of the BTC
  daily regime. Initial stop 4 ATR; the stop then trails 4 ATR behind the best close and rests on the exchange.
"""
from __future__ import annotations

from statistics import median

from .base import Signal, Strategy, adx, ema, true_ranges
from .extra import FilteredTrend4H
from .momentum import UNIVERSE, TimeSeriesMomentum4H

WIDE_COINS = "BCH DOT ETC FIL TRX UNI NEAR ATOM AAVE SUI OP ARB APT INJ HBAR XLM PEPE CRV LDO ALGO".split()
WIDE_UNIVERSE = tuple(f"{c}-USDT-SWAP" for c in WIDE_COINS)
HOUR = 3_600_000


class _CachedScan:
    """A closed bar never changes, so the engine scans these sleeves once per bar (engine._scan_cached)."""
    scan_once_per_bar = True
    risk_per_trade = 0.001


class WideFilteredTrend4H(_CachedScan, FilteredTrend4H):
    id = "trend_x_wide"
    instruments = WIDE_UNIVERSE
    max_positions = 6


class WideMomentum4H(_CachedScan, TimeSeriesMomentum4H):
    id = "momentum4h_wide"
    instruments = WIDE_UNIVERSE
    max_positions = 4
    ADX_MIN, EMA_N, STOP_K, TRAIL_K = 25.0, 200, 4.0, 5.0


def wilder_atr(cs, n: int = 14) -> list[float]:
    out, a = [], None
    for r in true_ranges(cs):
        a = r if a is None else a + (r - a) / n
        out.append(a)
    return out


class HourlyBreakout(_CachedScan, Strategy):
    id = "breakout1h"
    instruments = UNIVERSE
    bar = "1H"
    bar_ms = HOUR
    fresh_ms = 45 * 60_000
    max_leverage = 3.0
    max_positions = 5
    btc_filter = True
    exchange_trail = True        # the trailing level itself is the resting stop, as in the test
    ENTRY_N, EMA_N, ATR_N, STOP_K, TRAIL_K, ADX_MIN, VOL_X = 120, 200, 14, 4.0, 6.0, 22.0, 1.3

    def signal_from(self, inst, cs):
        if len(cs) < self.EMA_N + 20:
            return None
        last, prev = cs[-1], cs[-1 - self.ENTRY_N:-1]
        if last.c > max(c.h for c in prev):
            side, sign = "long", 1
        elif last.c < min(c.l for c in prev):
            side, sign = "short", -1
        else:
            return None
        if (last.c - ema([c.c for c in cs], self.EMA_N)) * sign <= 0:
            return None
        strength = adx(cs, self.ATR_N)
        usual = median(c.vq for c in cs[-21:-1]) if len(cs) >= 21 else 0.0
        if strength is None or strength < self.ADX_MIN or usual <= 0 or last.vq < self.VOL_X * usual:
            return None
        a = wilder_atr(cs, self.ATR_N)[-1]
        stop = last.c - sign * self.STOP_K * a
        if a <= 0 or stop <= 0:
            return None
        return Signal(self.id, inst, side, last.c, stop, None, "1H 120-bar breakout", last.ts)

    def trail_level(self, side, entry_ts, cs, entry=None):
        """Ratcheting stop: best close since entry minus 4 ATR, never loosened."""
        if len(cs) < self.ATR_N + 1:
            return None
        sign = 1 if side == "long" else -1
        best, level = entry, None
        for c, a in zip(cs, wilder_atr(cs, self.ATR_N)):
            if c.ts + HOUR <= entry_ts:              # the bar in which the entry happened counts
                continue
            best = c.c if best is None else (max(best, c.c) if sign > 0 else min(best, c.c))
            new = best - sign * self.TRAIL_K * a
            level = new if level is None else (max(level, new) if sign > 0 else min(level, new))
        return level

    def exit_for(self, side, entry_ts, entry, cs):
        level = self.trail_level(side, entry_ts, cs, entry)
        if level is not None and (cs[-1].c - level) * (1 if side == "long" else -1) <= 0:
            return True, f"trailing stop {self.TRAIL_K:g}xATR from the best close"
        return False, ""
