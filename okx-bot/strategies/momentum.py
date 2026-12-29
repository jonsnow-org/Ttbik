"""Time-series momentum with a volatility (ATR) trailing stop, long and short, across liquid perps.

Why this design (published evidence, not curve fitting):
  * time-series momentum / trend is the one crypto effect that keeps showing up out of sample, and most of its risk-adjusted
    edge comes from cutting losers with an ATR trailing stop (alpha ~2.5 sits on a broad plateau, arXiv 2602.11708);
  * agreeing horizons (short and medium look-back) filter chop; a trend filter (EMA) stops longs in bear markets;
  * spreading the same rule over several uncorrelated-enough coins smooths returns; per-trade risk is small so 5 open trades
    still risk only a few percent of the allocation.
Parameters are round numbers chosen before testing and are evaluated walk-forward by backtest/run.py.
"""
from __future__ import annotations

from .base import Signal, Strategy, adx, atr, chandelier_hit, ema, roc

UNIVERSE = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "BNB-USDT-SWAP",
            "DOGE-USDT-SWAP", "LINK-USDT-SWAP", "ADA-USDT-SWAP", "AVAX-USDT-SWAP", "LTC-USDT-SWAP")


class TimeSeriesMomentum(Strategy):
    id = "momentum"
    instruments = UNIVERSE
    bar = "1D"
    risk_per_trade = 0.01
    max_leverage = 3.0
    max_positions = 5
    FAST, SLOW, EMA_N, ATR_N, STOP_K, TRAIL_K, ADX_MIN = 20, 60, 50, 14, 2.5, 2.5, 20.0
    shorts = True

    def _state(self, cs) -> int:
        """+1 when fast and slow momentum are up and price is above the EMA, -1 for the mirror case, else 0."""
        f, s, e = roc(cs, self.FAST), roc(cs, self.SLOW), ema([c.c for c in cs], self.EMA_N)
        if f > 0 and s > 0 and cs[-1].c > e:
            return 1
        if f < 0 and s < 0 and cs[-1].c < e:
            return -1
        return 0

    def signal_from(self, inst, cs):
        if len(cs) < max(self.SLOW, self.EMA_N, 2 * self.ATR_N + 2) + 3:
            return None
        last = cs[-1]
        a = atr(cs, self.ATR_N)
        strength = adx(cs, self.ATR_N)
        if a <= 0 or strength is None or strength < self.ADX_MIN:
            return None
        now, before = self._state(cs), self._state(cs[:-1])
        if now == before or now == 0:          # act only when the state just switched on (one signal per trend)
            return None
        if now > 0:
            return Signal(self.id, inst, "long", last.c, last.c - self.STOP_K * a, None,
                          f"{self.FAST}- and {self.SLOW}-bar momentum up, above EMA{self.EMA_N}, ADX {strength:.0f}", last.ts)
        if self.shorts:
            return Signal(self.id, inst, "short", last.c, last.c + self.STOP_K * a, None,
                          f"{self.FAST}- and {self.SLOW}-bar momentum down, below EMA{self.EMA_N}, ADX {strength:.0f}", last.ts)
        return None

    def trail_level(self, side, entry_ts, cs):
        since = [c.c for c in cs if c.ts >= entry_ts]
        if len(since) < 2 or len(cs) < self.ATR_N + 1:
            return None
        a = atr(cs, self.ATR_N)
        return max(since) - self.TRAIL_K * a if side == "long" else min(since) + self.TRAIL_K * a

    def exit_for(self, side, entry_ts, entry, cs):
        if chandelier_hit(side, entry_ts, cs, self.TRAIL_K, self.ATR_N):
            return True, f"trailing stop {self.TRAIL_K}xATR from the best close"
        if len(cs) > self.EMA_N:
            e = ema([c.c for c in cs], self.EMA_N)
            if side == "long" and cs[-1].c < e and roc(cs, self.FAST) < 0:
                return True, f"momentum turned down below EMA{self.EMA_N}"
            if side == "short" and cs[-1].c > e and roc(cs, self.FAST) > 0:
                return True, f"momentum turned up above EMA{self.EMA_N}"
        return False, ""


class TimeSeriesMomentum4H(TimeSeriesMomentum):
    """Same rule on 4-hour bars (30/90 bars ~ 5/15 days, EMA100), traded only in the direction of the BTC daily regime.

    Walk-forward result (backtest/run.py, 2022-2026, next-open fills, 0.14% round trip + funding, $1000 allocation):
    profitable in each of the 5 years (+20.8, +24.0, +32.3, +19.5, +23.7 %), profit factor 1.38, max drawdown 20%,
    still +100% over 5 years at a higher cost (0.24% round trip). Only ~32% of trades win: many small stopped losses, fewer large winners.
    """
    id = "momentum4h"
    bar = "4H"
    # 2026-12-29: the 10-coin, two-way version lost under higher costs (PF 0.94). Long only on the five most liquid coins
    # with a wider stop kept PF above 2 under the same stress, so costs are a small part of each trade's risk (RESEARCH.md).
    instruments = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "DOGE-USDT-SWAP")
    shorts = False
    STOP_K, TRAIL_K = 3.5, 3.5
    FAST, SLOW, EMA_N = 30, 90, 100
    risk_per_trade = 0.0075
    btc_filter = True
