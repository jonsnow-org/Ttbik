"""Daily Donchian trend following (55/20) on BTC/ETH/SOL: the only strategy that passed the fixed backtest rule
(profit factor >= 1.3 in 2 of 3 windows after fees; BTC and ETH). Low frequency: expect only a few trades per window."""
from __future__ import annotations

from .base import Signal, Strategy, atr


class TrendDonchian(Strategy):
    id = "trend"
    instruments = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP")
    bar = "1D"
    risk_per_trade = 0.015
    max_leverage = 3.0
    max_positions = 3
    ENTRY_N, EXIT_N, ATR_N, STOP_K = 55, 20, 20, 2.0

    def signal_from(self, inst, cs):
        if len(cs) < self.ENTRY_N + 2:
            return None
        last, prev = cs[-1], cs[-1 - self.ENTRY_N:-1]
        hh, ll = max(x.h for x in prev), min(x.l for x in prev)
        a = atr(cs, self.ATR_N)
        if a <= 0:
            return None
        if last.c > hh:
            return Signal(self.id, inst, "long", last.c, last.c - self.STOP_K * a, None,
                          f"close {last.c:g} above the {self.ENTRY_N}-day high {hh:g}", last.ts)
        if last.c < ll:
            return Signal(self.id, inst, "short", last.c, last.c + self.STOP_K * a, None,
                          f"close {last.c:g} below the {self.ENTRY_N}-day low {ll:g}", last.ts)
        return None

    def exit_check(self, side, cs):
        if len(cs) < self.EXIT_N + 2:
            return False, ""
        last, prev = cs[-1], cs[-1 - self.EXIT_N:-1]
        if side == "long" and last.c < min(x.l for x in prev):
            return True, f"close below the {self.EXIT_N}-day low"
        if side == "short" and last.c > max(x.h for x in prev):
            return True, f"close above the {self.EXIT_N}-day high"
        return False, ""

    def trail_level(self, side, entry_ts, cs):
        if len(cs) < self.EXIT_N:
            return None
        window = cs[-self.EXIT_N:]
        return min(x.l for x in window) if side == "long" else max(x.h for x in window)
