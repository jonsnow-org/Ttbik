"""Daily Donchian trend following (55/20) on BTC/ETH/SOL: the only strategy that passed the fixed backtest rule
(profit factor >= 1.3 in 2 of 3 windows after fees; BTC and ETH). Low frequency: expect only a few trades per window.

Bear-market short entry: crypto falls faster than it rises, so while the coin itself is in a confirmed downtrend
(regime.classify_market) a short is also taken on a break of the 20-day low, the same channel length the exit uses.
There is no mirrored fast long: it was tested and made results worse. See RESEARCH.md."""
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
    BEAR_ENTRY_N = EXIT_N
    stale_days = 12      # close a trade still losing on the 12th daily close (owner's decision; see RESEARCH.md). 0 = off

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
        fast_low = min(x.l for x in cs[-1 - self.BEAR_ENTRY_N:-1])
        if last.c < fast_low and self._downtrend(cs):
            return Signal(self.id, inst, "short", last.c, last.c + self.STOP_K * a, None,
                          f"downtrend: close {last.c:g} below the {self.BEAR_ENTRY_N}-day low {fast_low:g}", last.ts)
        return None

    @staticmethod
    def _downtrend(cs) -> bool:
        """Confirmed downtrend of this coin: price < EMA50 < EMA100, ADX >= 20, negative 20-day momentum.
        False when there is not enough history to tell."""
        import regime                        # lazy: regime imports the strategies package
        return regime.classify_market(cs[-300:]).name == "downtrend"

    def exit_check(self, side, cs):
        if len(cs) < self.EXIT_N + 2:
            return False, ""
        last, prev = cs[-1], cs[-1 - self.EXIT_N:-1]
        if side == "long" and last.c < min(x.l for x in prev):
            return True, f"close below the {self.EXIT_N}-day low"
        if side == "short" and last.c > max(x.h for x in prev):
            return True, f"close above the {self.EXIT_N}-day high"
        return False, ""

    def exit_for(self, side, entry_ts, entry, cs):
        out, why = self.exit_check(side, cs)
        if out or not self.stale_days or not cs:
            return out, why
        day = 86_400_000
        age = cs[-1].ts // day - int(entry_ts) // day + 1          # daily closes since (and including) the entry day
        losing = cs[-1].c < entry if side == "long" else cs[-1].c > entry
        if age >= self.stale_days and losing:
            return True, f"still losing after {self.stale_days} days"
        return False, ""

    def trail_level(self, side, entry_ts, cs):
        if len(cs) < self.EXIT_N:
            return None
        window = cs[-self.EXIT_N:]
        return min(x.l for x in window) if side == "long" else max(x.h for x in window)
