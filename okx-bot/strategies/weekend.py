"""Weekend grid: a neutral OKX contract grid on gold, commodity and stock perps while their home markets are shut.

Opened Friday 21:00 UTC and closed Sunday 21:00 UTC. The engine, not the generic position path, places and manages it.
Evidence and its limits (small edge, short history): RESEARCH.md 2026-12-29.
"""
from __future__ import annotations

import datetime as dt

import gridbot

from .base import Signal, Strategy

HOUR = 3_600_000
COINS = "XAU XAG NVDA TSLA MSTR QQQ GOOGL CRCL SPY AMD AAPL COIN NG XPT".split()
BARS = 288                    # 12 full days of hourly bars


class WeekendGrid(Strategy):
    id = "wgrid"
    instruments = tuple(f"{c}-USDT-SWAP" for c in COINS)
    bar = "1H"
    bar_ms = HOUR
    fresh_ms = 45 * 60_000
    max_hold_ms = gridbot.WEEKEND_MAX_MS
    risk_per_trade = 0.015
    max_leverage = float(gridbot.LEV)
    max_positions = 3
    whole_account = True      # a sleeve of a small account is below OKX's smallest grid
    catches_unwind = True     # direction-neutral: open-interest and flow direction do not matter

    def signal_from(self, inst, cs):
        if len(cs) < BARS:
            return None
        last = cs[-1]
        opens = dt.datetime.fromtimestamp((last.ts + HOUR) / 1000, dt.timezone.utc)
        if (opens.weekday(), opens.hour) != (4, 21):
            return None
        days = [cs[-BARS:][i:i + 24] for i in range(0, BARS, 24)]
        rng = sum((max(c.h for c in d) - min(c.l for c in d)) / d[-1].c for d in days) / len(days)
        w = min(max(gridbot.WEEKEND_WIDTH * rng, gridbot.WEEKEND_W_MIN), gridbot.WEEKEND_W_MAX)
        stop = gridbot.weekend_levels(last.c, w)[2]
        return Signal(self.id, inst, "long", last.c, stop, None, f"grid:{w:.5f}:{gridbot.WEEKEND_CELLS}", last.ts)

    def exit_check(self, side, cs):
        return False, ""
