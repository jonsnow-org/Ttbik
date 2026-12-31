"""4-hour channel breakout on BTC/ETH/SOL with a wide ATR trailing stop, long and short.

Developed from the engineer's "trend ensemble" candidate (see RESEARCH.md). Its own exit, a fixed 1.5R target, did not pass
the bot's evidence rule; letting the trade run behind a 6xATR trailing stop did. New trades follow the BTC daily direction."""
from __future__ import annotations

from .momentum import UNIVERSE
from .base import Signal, Strategy, atr, ema


class ChannelBreakout4H(Strategy):
    id = "breakout4h"
    instruments = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP")
    bar = "4H"
    bar_ms = 4 * 3_600_000
    fresh_ms = 3 * 3_600_000
    risk_per_trade = 0.0075
    max_leverage = 3.0
    max_positions = 3
    btc_filter = True
    ENTRY_N, EMA_N, ATR_N, STOP_K, TRAIL_K = 55, 200, 14, 3.0, 6.0

    def signal_from(self, inst, cs):
        if len(cs) < max(self.ENTRY_N, self.EMA_N) + 15:
            return None
        last, prev = cs[-1], cs[-1 - self.ENTRY_N:-1]
        a = atr(cs, self.ATR_N)
        if a <= 0:
            return None
        e = ema([c.c for c in cs], self.EMA_N)
        hh, ll = max(x.h for x in prev), min(x.l for x in prev)
        if last.c > hh and last.c > e:
            return Signal(self.id, inst, "long", last.c, last.c - self.STOP_K * a, None,
                          f"close {last.c:g} above the {self.ENTRY_N}-bar (4H) high {hh:g}", last.ts)
        if last.c < ll and last.c < e:
            return Signal(self.id, inst, "short", last.c, last.c + self.STOP_K * a, None,
                          f"close {last.c:g} below the {self.ENTRY_N}-bar (4H) low {ll:g}", last.ts)
        return None

    def trail_level(self, side, entry_ts, cs):
        since = [c.c for c in cs if c.ts >= entry_ts]
        if not since or len(cs) < self.ATR_N + 1:
            return None
        a = atr(cs, self.ATR_N)
        return max(since) - self.TRAIL_K * a if side == "long" else min(since) + self.TRAIL_K * a

    def exit_for(self, side, entry_ts, entry, cs):
        level = self.trail_level(side, entry_ts, cs)
        if level is None:
            return False, ""
        if (side == "long" and cs[-1].c < level) or (side == "short" and cs[-1].c > level):
            return True, f"trailing stop {self.TRAIL_K:g}xATR from the best close"
        return False, ""


class AltBreakout4H(ChannelBreakout4H):
    """The same rule on the other liquid coins, as its own half-size sleeve so BTC/ETH/SOL results are not diluted."""
    id = "breakout_alt"
    instruments = tuple(i for i in UNIVERSE if i not in ChannelBreakout4H.instruments)
    risk_per_trade = 0.005
    EMA_N, STOP_K, TRAIL_K = 50, 2.0, 6.0
