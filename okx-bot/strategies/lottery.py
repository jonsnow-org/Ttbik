"""Breakout 'lottery' on liquid meme perps: a new 20-day closing high on 2x average volume, long, 8% stop, exit below EMA10.
Honest profile (3y OKX data, 19 meme perps): only ~30% of trades win, the median trade loses ~8%, the profit comes from a few huge winners,
it lost money in 2026, and the coin list is survivor-biased. Tiny risk per trade by design."""
from __future__ import annotations

from .base import Signal, Strategy, ema, sma


class BreakoutLottery(Strategy):
    id = "lottery"
    instruments = ("PEPE-USDT-SWAP", "DOGE-USDT-SWAP", "WIF-USDT-SWAP", "BONK-USDT-SWAP", "FLOKI-USDT-SWAP", "TRUMP-USDT-SWAP",
                   "PENGU-USDT-SWAP", "PUMP-USDT-SWAP", "FARTCOIN-USDT-SWAP", "POPCAT-USDT-SWAP", "SHIB-USDT-SWAP")
    bar = "1D"
    risk_per_trade = 0.005
    max_leverage = 2.0
    max_positions = 3
    HIGH_N, VOL_N, VOL_X, STOP_PCT, EMA_N = 20, 20, 2.0, 0.08, 10

    def signal_from(self, inst, cs):
        if len(cs) < self.HIGH_N + 2:
            return None
        last = cs[-1]
        if last.c < max(x.c for x in cs[-self.HIGH_N:]):
            return None
        if last.vq < self.VOL_X * sma([x.vq for x in cs[-self.VOL_N:]]) or last.vq <= 0:
            return None
        return Signal(self.id, inst, "long", last.c, last.c * (1 - self.STOP_PCT), None,
                      "20-day closing high on 2x average volume", last.ts)

    def exit_check(self, side, cs):
        if len(cs) < 30:
            return False, ""
        if cs[-1].c < ema([x.c for x in cs], self.EMA_N):
            return True, "close below EMA10"
        return False, ""
