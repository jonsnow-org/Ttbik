"""Copy sleeve (see copytrade.py). Signals come from public lead-trader positions, not from candles, so `signal_from` is unused."""
from __future__ import annotations

import copytrade

from .base import Strategy


class CopyLeaders(Strategy):
    id = "copy"
    instruments: tuple[str, ...] = ()          # no candle scan: the engine asks copytrade.signals()
    bar = "1H"
    bar_ms = 3_600_000
    fresh_ms = copytrade.FRESH_MS
    max_hold_ms = copytrade.MAX_HOLD_MS
    risk_per_trade = 0.015
    max_leverage = 3.0
    max_positions = 2

    def signal_from(self, inst, cs):
        return None

    def exit_check(self, side, cs):            # exits follow the lead trader (engine.manage_positions), not a candle rule
        return False, ""
