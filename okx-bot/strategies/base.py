"""Strategy interface + small indicator helpers (pure functions, easy to test)."""
from __future__ import annotations

from dataclasses import dataclass

from marketdata import Candle


@dataclass
class Signal:
    strategy: str
    inst: str
    side: str            # 'long' | 'short'
    entry: float
    stop: float
    tp: float | None
    reason: str
    bar_ts: int          # the confirmed candle that produced it (used to avoid re-entering the same bar)
    risk_scale: float = 1.0


def sma(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def ema(xs: list[float], n: int) -> float:
    k = 2 / (n + 1)
    e = xs[0]
    for x in xs[1:]:
        e = x * k + e * (1 - k)
    return e


def true_ranges(cs: list[Candle]) -> list[float]:
    out = []
    for i, c in enumerate(cs):
        pc = cs[i - 1].c if i else c.c
        out.append(max(c.h - c.l, abs(c.h - pc), abs(c.l - pc)))
    return out


def atr(cs: list[Candle], n: int) -> float:
    """ATR over the last n ranges; one preceding candle supplies the first prior close."""
    if n <= 0:
        raise ValueError("ATR period must be positive")
    window = cs[-(n + 1):]
    return sma(true_ranges(window)[-n:])


def adx(cs: list[Candle], n: int = 14) -> float | None:
    """ADX using the same final n DX values as the original full-history calculation.

    Each of those DX values needs n directional-movement observations plus the prior
    candle, so retaining the last 2*n+1 candles is mathematically sufficient. This
    avoids repeatedly rescanning the entire 300-bar live history for every signal.
    """
    if n <= 0:
        raise ValueError("ADX period must be positive")
    if len(cs) < n * 2 + 2:
        return None
    cs = cs[-(n * 2 + 1):]
    tr = true_ranges(cs)
    pdm, mdm = [0.0], [0.0]
    for i in range(1, len(cs)):
        up, dn = cs[i].h - cs[i - 1].h, cs[i - 1].l - cs[i].l
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
    dx = []
    for i in range(n, len(cs)):
        s_tr = sum(tr[i - n + 1:i + 1])
        if s_tr == 0:
            dx.append(0.0)
            continue
        pdi = 100 * sum(pdm[i - n + 1:i + 1]) / s_tr
        mdi = 100 * sum(mdm[i - n + 1:i + 1]) / s_tr
        dx.append(100 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) else 0.0)
    return sma(dx[-n:])


class Strategy:
    id = ""
    instruments: tuple[str, ...] = ()
    bar = "1D"
    bar_ms = 86_400_000                 # length of one bar
    fresh_ms = 18 * 3_600_000           # a signal is acted on only this long after its bar closed
    max_hold_ms: int | None = None      # optional time stop
    protection_profile = "slow"
    risk_per_trade = 0.015      # fraction of the user's allocation lost if the stop is hit
    max_leverage = 3.0
    max_positions = 3
    btc_filter = False          # True: new longs only while BTC is above its 100-day EMA, new shorts only while below (regime.btc_bias)

    def signal_from(self, inst: str, cs: list[Candle]) -> Signal | None:   # pure
        raise NotImplementedError

    def exit_check(self, side: str, cs: list[Candle]) -> tuple[bool, str]:  # pure
        return False, ""

    def exit_for(self, side: str, entry_ts: int, entry: float, cs: list[Candle]) -> tuple[bool, str]:  # pure
        """Exit rule that may depend on the position (e.g. a trailing stop since entry). Default: the position-free rule."""
        return self.exit_check(side, cs)

    def trail_level(self, side: str, entry_ts: int, cs: list[Candle]) -> float | None:  # pure
        """Price where this strategy's trailing exit currently sits (for the exchange-side stop), or None."""
        return None


def chandelier_hit(side: str, entry_ts: int, cs: list[Candle], k: float, n: int = 14) -> bool:
    """True when the last close is more than k*ATR(n) away from the best close since entry (a trailing stop that only ratchets)."""
    since = [c for c in cs if c.ts >= entry_ts]
    if len(since) < 2 or len(cs) < n + 1:
        return False
    a = atr(cs, n)
    if side == "long":
        return cs[-1].c < max(c.c for c in since) - k * a
    return cs[-1].c > min(c.c for c in since) + k * a


def roc(cs: list[Candle], n: int) -> float:
    return cs[-1].c / cs[-1 - n].c - 1.0


def rsi(xs: list[float], n: int) -> float:
    """Wilder RSI."""
    gains, losses = 0.0, 0.0
    for i in range(1, n + 1):
        d = xs[i] - xs[i - 1]
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(xs)):
        d = xs[i] - xs[i - 1]
        ag = (ag * (n - 1) + max(d, 0.0)) / n
        al = (al * (n - 1) + max(-d, 0.0)) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)
