"""Crash catcher: buy only an extreme intraday drop, checked against the LIVE price every tick (RESEARCH.md 2026-12-29).

Level = EMA96 - 16 x ATR96 of closed 15-minute bars. Long only (shorting spikes lost in every year tested).
Stop 12 ATR under the entry on the exchange; leave when a closed bar is back above the average, or after 48 hours.
"""
from __future__ import annotations

from .base import Signal, Strategy

BAR_15M = 900_000
N, DEPTH, STOP_K, MIN_BARS = 96, 16.0, 12.0, 250
COINS = ("BTC ETH SOL XRP DOGE ADA AVAX LINK SUI PEPE BCH HBAR XLM WLD NEAR LTC "
         "TRX DOT UNI AAVE ETC FIL ARB OP APT SHIB INJ ATOM ICP ALGO SAND CRV LDO TIA SEI GRT").split()


def _ema(values: list[float]) -> float:
    a, out = 2 / (N + 1), values[0]
    for v in values:
        out += a * (v - out)
    return out


def levels(cs: list) -> tuple[float, float]:
    """(average, typical 15-minute range) from closed bars."""
    ranges = [max(c.h - c.l, abs(c.h - p.c), abs(c.l - p.c)) for p, c in zip(cs, cs[1:])]
    return _ema([c.c for c in cs]), _ema(ranges)


class DeepDip(Strategy):
    id = "deepdip"
    instruments = tuple(f"{c}-USDT-SWAP" for c in COINS)
    bar = "15m"
    bar_ms = BAR_15M
    fresh_ms = 600_000
    risk_per_trade = 0.005
    whole_account = True         # sized on the user's whole amount: on a 10% sleeve the trades would be worth cents
    max_leverage = 2.0
    max_positions = 4            # coins crash together, so this is the real limit on one bad day
    max_hold_ms = 48 * 3_600_000
    shorts = False
    live = True                  # gather_signals passes the current price to live_signal
    catches_unwind = True        # a crash IS falling open interest and one-sided selling: those two gates are skipped

    def signal_from(self, inst, cs):
        return None              # nothing to say from closed bars alone

    def live_signal(self, inst, cs, price: float):
        if len(cs) < MIN_BARS or not price or price <= 0:
            return None
        mean, rng = levels(cs)
        stop = price - STOP_K * rng
        if rng <= 0 or stop <= 0 or price > mean - DEPTH * rng:
            return None
        return Signal(strategy=self.id, inst=inst, side="long", entry=price, stop=stop, tp=None,
                      bar_ts=cs[-1].ts + BAR_15M, reason=f"crash {(1 - price / mean) * 100:.1f}% under the 1-day average")

    def exit_for(self, side, entry_ts, entry, cs):
        if len(cs) >= MIN_BARS and cs[-1].c > levels(cs)[0]:
            return True, "back to the average"
        return False, ""
