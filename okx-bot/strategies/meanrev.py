"""Short-term mean reversion (Connors-style RSI(2)) only in calm, range-bound markets, in the direction of the long-term trend.
Included to test it honestly: published and practitioner tests say classic oscillator rules rarely survive crypto fees."""
from __future__ import annotations

from .base import Signal, Strategy, adx, atr, ema, rsi, sma

UNIVERSE = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "BNB-USDT-SWAP")


class MeanReversion(Strategy):
    id = "meanrev"
    instruments = UNIVERSE
    bar = "1D"
    risk_per_trade = 0.0075
    max_leverage = 2.0
    max_positions = 3
    RSI_N, LOW, HIGH, TREND_N, ADX_MAX, STOP_K, EXIT_SMA, MAX_BARS = 2, 10.0, 90.0, 200, 25.0, 3.0, 5, 7

    def signal_from(self, inst, cs):
        if len(cs) < self.TREND_N + 2:
            return None
        closes = [c.c for c in cs]
        strength = adx(cs, 14)
        if strength is None or strength > self.ADX_MAX:
            return None
        r, trend, a, last = rsi(closes[-60:], self.RSI_N), ema(closes, self.TREND_N), atr(cs, 14), cs[-1]
        if last.c > trend and r < self.LOW:
            return Signal(self.id, inst, "long", last.c, last.c - self.STOP_K * a, None, f"RSI2 {r:.0f} dip in an uptrend, calm market", last.ts)
        if last.c < trend and r > self.HIGH:
            return Signal(self.id, inst, "short", last.c, last.c + self.STOP_K * a, None, f"RSI2 {r:.0f} spike in a downtrend, calm market", last.ts)
        return None

    def exit_for(self, side, entry_ts, entry, cs):
        held = sum(1 for c in cs if c.ts > entry_ts)
        m = sma([c.c for c in cs[-self.EXIT_SMA:]])
        if side == "long" and cs[-1].c > m:
            return True, f"back above SMA{self.EXIT_SMA}"
        if side == "short" and cs[-1].c < m:
            return True, f"back below SMA{self.EXIT_SMA}"
        if held >= self.MAX_BARS:
            return True, f"time stop {self.MAX_BARS} bars"
        return False, ""


class RegimeMeanReversion(Strategy):
    """Volatility-normalised stretch from the 20-bar mean, taken ONLY when the market regime model says range-bound and not
    stressed (regime_hmm). Unlike RSI(2) it never fires in a trending or crashing market. Research-only until it passes."""
    id = "meanrev_regime"
    instruments = UNIVERSE
    bar = "1D"
    risk_per_trade = 0.0075
    max_leverage = 2.0
    max_positions = 3
    N, Z_IN, STOP_K, MAX_BARS, MIN_CHOP, MAX_STRESS = 20, 2.0, 2.5, 7, 0.5, 0.2

    def regime_allows(self, view) -> bool:
        if not view:
            return False
        probs = view["probs"]
        return probs.get("range_chop", 0.0) >= self.MIN_CHOP and probs.get("stress_vol", 1.0) <= self.MAX_STRESS

    def zscore(self, cs) -> float:
        closes = [c.c for c in cs[-self.N:]]
        mean = sum(closes) / len(closes)
        sd = (sum((x - mean) ** 2 for x in closes) / (len(closes) - 1)) ** 0.5
        return (closes[-1] - mean) / sd if sd > 0 else 0.0

    def signal_from(self, inst, cs):
        if len(cs) < self.N + 2:
            return None
        z, a, last = self.zscore(cs), atr(cs, 14), cs[-1]
        if a <= 0 or abs(z) < self.Z_IN:
            return None
        side = "long" if z < 0 else "short"
        stop = last.c - self.STOP_K * a if side == "long" else last.c + self.STOP_K * a
        return Signal(self.id, inst, side, last.c, stop, None, f"{z:+.1f} sigma from the {self.N}-bar mean in a range market", last.ts)

    def exit_for(self, side, entry_ts, entry, cs):
        m = sma([c.c for c in cs[-self.N:]])
        if (side == "long" and cs[-1].c >= m) or (side == "short" and cs[-1].c <= m):
            return True, f"back at the {self.N}-bar mean"
        if sum(1 for c in cs if c.ts > entry_ts) >= self.MAX_BARS:
            return True, f"time stop {self.MAX_BARS} bars"
        return False, ""
