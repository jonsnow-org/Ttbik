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
    return sma(true_ranges(cs)[-n:])


def adx(cs: list[Candle], n: int = 14) -> float | None:
    """ADX with simple rolling sums (same convention as the research backtests)."""
    if len(cs) < n * 2 + 2:
        return None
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
    admin_live_only = False             # experimental: real money only for ADMIN_IDS, everyone else runs it as paper
    protection_profile = "slow"
    risk_per_trade = 0.015      # fraction of the user's allocation lost if the stop is hit
    max_leverage = 3.0
    max_positions = 3

    def signal_from(self, inst: str, cs: list[Candle]) -> Signal | None:   # pure
        raise NotImplementedError

    def exit_check(self, side: str, cs: list[Candle]) -> tuple[bool, str]:  # pure
        return False, ""
