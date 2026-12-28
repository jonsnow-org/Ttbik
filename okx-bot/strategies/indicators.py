"""Daily indicator consensus (EMA 9/21/50, MACD, RSI, one-day momentum) with a fixed 2xATR stop and a 3R target.

The same consensus on 1H candles (the general signal cards) LOST money in the study (profit factor 0.95 before and 0.89
after 2025-07, ~17,000 trades). On daily candles, acting only when the score first reaches 4, it was positive in every year
2023-2026 (profit factor 1.22-1.67; 1.35 before and 1.40 after 2025-07; long and short both positive; ~11 trades a month over
15 markets; ~37% winners; worst run of losses 19R). Caveats: chosen among 384 variants after seeing both periods, funding
fees not included, not replayed together with the other Auto sleeves. It therefore runs with a small size. See RESEARCH.md.
"""
from __future__ import annotations

import signals_feed

from .base import Signal, Strategy, atr

THRESHOLD = 4
STOP_K, REWARD = 2.0, 3.0
STOP_MIN, STOP_MAX = 0.03, 0.15


def score(cs) -> int:
    cl = [c.c for c in cs]
    e9, e21, e50 = (signals_feed._ema(cl, n)[-1] for n in (9, 21, 50))
    macd = [a - b for a, b in zip(signals_feed._ema(cl, 12), signals_feed._ema(cl, 26))]
    hist = macd[-1] - signals_feed._ema(macd, 9)[-1]
    rsi = signals_feed._rsi(cl)
    chg = (cl[-1] / cl[-2] - 1) * 100
    return (1 if e9 > e21 else -1) + (1 if cl[-1] > e50 else -1) + (1 if hist > 0 else -1) \
        + (1 if rsi >= 55 else -1 if rsi <= 45 else 0) + (1 if chg >= 1 else -1 if chg <= -1 else 0)


def _side(cs) -> int:
    s = score(cs)
    return 1 if s >= THRESHOLD else -1 if s <= -THRESHOLD else 0


class DailyIndicators(Strategy):
    id = "indicators"
    instruments = signals_feed.UNIVERSE
    bar = "1D"
    risk_per_trade = 0.0075
    max_leverage = 3.0
    max_positions = 3
    max_hold_ms = 40 * 86_400_000

    def signal_from(self, inst, cs):
        if len(cs) < 61:
            return None
        way = _side(cs)
        if not way or way == _side(cs[:-1]):          # only when the consensus has just appeared
            return None
        last = cs[-1].c
        dist = min(max(STOP_K * atr(cs, 14) / last, STOP_MIN), STOP_MAX)
        return Signal(self.id, inst, "long" if way > 0 else "short", last, last * (1 - way * dist),
                      last * (1 + way * REWARD * dist), "daily indicator consensus", cs[-1].ts)
