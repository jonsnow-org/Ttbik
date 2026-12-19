"""Auto mode: decide which strategies may run right now from the market state, and explain why.

Rules are deliberately simple and conservative (no model, nothing fitted):
  * trend strategy  : allowed when BTC trend strength (ADX14, daily) >= 25 OR the trend strategy has a fresh signal.
  * lottery strategy: allowed only when it has a fresh signal AND BTC is above its daily EMA50 (meme rallies need a healthy market).
  * otherwise stay in cash. Doing nothing is a valid decision.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from marketdata import Candle
from strategies.base import adx, ema

ADX_TREND = 25.0


@dataclass
class Decision:
    strategies: list
    adx: float | None
    btc_above_ema50: bool | None
    trend_signals: int
    lottery_signals: int
    why_ar: str
    why_en: str
    btc_bias: int | None = field(default=None)


BIAS_EMA = 100


def btc_bias(btc: list[Candle]) -> int | None:
    """+1 when the last closed BTC daily close is above its 100-day EMA, -1 below, None without enough history.
    Same function in the live engine and in the backtest (pass the last <=300 closed daily candles)."""
    if len(btc) < BIAS_EMA + 1:
        return None
    closes = [c.c for c in btc[-300:]]
    return 1 if closes[-1] > ema(closes, BIAS_EMA) else -1


def bias_allows(strategy, side: str, bias: int | None) -> bool:
    """Filtered strategies open nothing while the BTC regime is unknown (e.g. market data failed)."""
    if not getattr(strategy, "btc_filter", False):
        return True
    if bias is None:
        return False
    return (bias > 0) == (side == "long")


def choose(btc: list[Candle], trend_signals: int, lottery_signals: int) -> Decision:
    a = adx(btc, 14) if len(btc) >= 40 else None
    above = (btc[-1].c > ema([c.c for c in btc], 50)) if len(btc) >= 50 else None
    trending = a is not None and a >= ADX_TREND
    picks: list[str] = []
    if trending or trend_signals > 0:
        picks.append("trend")
    if lottery_signals > 0 and above:
        picks.append("lottery")

    a_txt = "?" if a is None else f"{a:.0f}"
    if picks:
        names_ar = {"trend": "الاتجاه (Donchian)", "lottery": "اختراق الميم (يانصيب)"}
        names_en = {"trend": "Trend (Donchian)", "lottery": "Meme breakout (lottery)"}
        why_ar = f"قوة اتجاه BTC (ADX) = {a_txt}، إشارات الاتجاه: {trend_signals}، إشارات الميم: {lottery_signals}. فُعّلت: " + "، ".join(names_ar[p] for p in picks)
        why_en = f"BTC trend strength (ADX) = {a_txt}, trend signals: {trend_signals}, meme signals: {lottery_signals}. Enabled: " + ", ".join(names_en[p] for p in picks)
    else:
        why_ar = f"السوق بلا اتجاه واضح (ADX = {a_txt}) ولا توجد إشارات صالحة. يبقى البوت نقداً، وهذا قرار صحيح."
        why_en = f"No clear trend (ADX = {a_txt}) and no valid signals. The bot stays in cash, which is a valid decision."
    return Decision(picks, a, above, trend_signals, lottery_signals, why_ar, why_en)
