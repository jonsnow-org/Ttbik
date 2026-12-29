"""Short-grid sleeve signal (see gridbot.py). The engine, not the generic position path, places and manages the OKX grid bot."""
from __future__ import annotations

import gridbot

from .base import Signal, Strategy


class ShortGrid(Strategy):
    id = "grid"
    instruments = ("SOL-USDT-SWAP", "DOGE-USDT-SWAP", "ETH-USDT-SWAP", "BTC-USDT-SWAP")   # cheapest minimums first
    whole_account = True      # sized from the whole balance: from its 12% sleeve the grid never reached the minimum
    bar = "1D"
    max_hold_ms = gridbot.MAX_DAYS * 86_400_000
    risk_per_trade = 0.015
    max_leverage = float(gridbot.LEV)
    max_positions = 1

    def signal_from(self, inst, cs):
        p = gridbot.grid_params(cs)
        if not p:
            return None
        last = cs[-1].c
        lo, hi, stop = gridbot.levels(last, p["w"])
        return Signal(self.id, inst, "short", last, stop, None, f"grid:{p['w']:.5f}:{p['n']}", cs[-1].ts)

    def exit_check(self, side, cs):
        return False, ""
