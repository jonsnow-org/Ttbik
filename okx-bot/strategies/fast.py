"""FAST experimental breakout momentum on 15-minute bars (liquid majors + HYPE).

Rule (fixed before the test, one setting taken from the least-bad row of a 128-combination grid): close above the 48-bar high with
volume >= 3x its 20-bar average and above the EMA25 of the last 50 closes (mirror for shorts); stop 2 ATR(14), target 4 ATR; 6-hour time stop;
needs 15-minute ATR >= 0.12% of price so the move can exceed costs.

HONEST RESULT: on ~60 days of 15m/5m OKX data (6 instruments, 0.14% round-trip cost) NO combination reached profit factor 1.3 in 2 of 3
windows; the best had PF about 0.83-0.91 in every window, i.e. it loses after costs. It exists because the owner asked to test a fast
mode with real money. Real money is therefore restricted to ADMIN_IDS; every other user runs it as paper only.
"""
from __future__ import annotations

from .base import Signal, Strategy, atr, ema


class FastMomentum(Strategy):
    id = "fast"
    instruments = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "DOGE-USDT-SWAP", "HYPE-USDT-SWAP")
    bar = "15m"
    bar_ms = 900_000
    fresh_ms = 2 * 900_000
    max_hold_ms = 6 * 3_600_000
    admin_live_only = True
    protection_profile = "fast"
    risk_per_trade = 0.005
    max_leverage = 2.0
    max_positions = 1
    BRK_N, VOL_N, VOL_X, TREND_N, ATR_N, STOP_K, TP_K, MIN_ATR_PCT = 48, 20, 3.0, 50, 14, 2.0, 4.0, 0.12

    def signal_from(self, inst, cs):
        if len(cs) < max(self.BRK_N, self.TREND_N) + 22:
            return None
        last, prev = cs[-1], cs[-1 - self.BRK_N:-1]
        a = atr(cs, self.ATR_N)
        if a <= 0 or a / last.c * 100 < self.MIN_ATR_PCT:
            return None
        vavg = sum(x.vq for x in cs[-1 - self.VOL_N:-1]) / self.VOL_N
        if vavg <= 0 or last.vq < self.VOL_X * vavg:
            return None
        trend = ema([x.c for x in cs[-self.TREND_N - 1:]], self.TREND_N // 2)
        if last.c > max(x.h for x in prev) and last.c > trend:
            return Signal(self.id, inst, "long", last.c, last.c - self.STOP_K * a, last.c + self.TP_K * a,
                          f"15m close {last.c:g} above the {self.BRK_N}-bar high on {last.vq / vavg:.1f}x volume", last.ts)
        if last.c < min(x.l for x in prev) and last.c < trend:
            return Signal(self.id, inst, "short", last.c, last.c + self.STOP_K * a, last.c - self.TP_K * a,
                          f"15m close {last.c:g} below the {self.BRK_N}-bar low on {last.vq / vavg:.1f}x volume", last.ts)
        return None
