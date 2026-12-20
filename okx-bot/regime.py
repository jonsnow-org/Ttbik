"""Auto mode: decide which strategies may run right now from the market state, and explain why.

Rules are deliberately simple and conservative (no model, nothing fitted):
  * trend strategy  : allowed when BTC trend strength (ADX14, daily) >= 25 OR the trend strategy has a fresh signal.
  * lottery strategy: allowed only when it has a fresh signal AND BTC is above its daily EMA50 (meme rallies need a healthy market).
  * copy sleeve     : allowed when at least one vetted lead trader has a fresh, copyable position (see copytrade.py).
  * otherwise stay in cash. Doing nothing is a valid decision.

Auto mode is a small portfolio: the amount is split between the sleeves that are allowed, always keeping a cash reserve.
`allocate()` is a pure function of which sleeves are allowed, so the split is explainable and unit-tested.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from marketdata import Candle
from strategies.base import adx, ema

ADX_TREND = 25.0
CASH_RESERVE = 0.20                      # never deploy more than 80% of the amount, whatever the signals say
BASE_WEIGHT = {"trend": 0.50, "copy": 0.30, "lottery": 0.08, "grid": 0.12}   # favor stronger trend edge; cap weak meme breakout at 8%
MAX_SINGLE = 0.50                        # no sleeve gets more than half of the amount


def allocate(picks: list[str]) -> dict[str, float]:
    """Split the amount between the allowed sleeves (fractions of the user's amount, sum <= 1 - CASH_RESERVE)."""
    base = {p: BASE_WEIGHT[p] for p in picks if p in BASE_WEIGHT}
    total = sum(base.values())
    if total <= 0:
        return {}
    budget = 1.0 - CASH_RESERVE
    scale = min(1.0, budget / total) if total > budget else 1.0
    return {p: math.floor(min(w * scale, MAX_SINGLE) * 10_000) / 10_000 for p, w in base.items()}   # floor: never exceed the budget


@dataclass
class Decision:
    strategies: list
    adx: float | None
    btc_above_ema50: bool | None
    trend_signals: int
    lottery_signals: int
    copy_signals: int
    weights: dict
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


def choose(btc: list[Candle], trend_signals: int, lottery_signals: int, copy_signals: int = 0, grid_signals: int = 0) -> Decision:
    a = adx(btc, 14) if len(btc) >= 40 else None
    above = (btc[-1].c > ema([c.c for c in btc], 50)) if len(btc) >= 50 else None
    trending = a is not None and a >= ADX_TREND
    picks: list[str] = []
    if trending or trend_signals > 0:
        picks.append("trend")
    if lottery_signals > 0 and above:
        picks.append("lottery")
    if copy_signals > 0:
        picks.append("copy")
    if grid_signals > 0:
        picks.append("grid")
    weights = allocate(picks)

    a_txt = "?" if a is None else f"{a:.0f}"
    if picks:
        names_ar = {"trend": "الاتجاه", "lottery": "اختراق الميم", "copy": "نسخ المتداولين", "grid": "شبكة بيع"}
        names_en = {"trend": "Trend", "lottery": "Meme breakout", "copy": "Copy traders", "grid": "Short grid"}
        cash = round((1 - sum(weights.values())) * 100)
        split_ar = " · ".join(f"{names_ar[p]} {round(weights[p] * 100)}%" for p in picks) + f" · نقد {cash}%"
        split_en = " · ".join(f"{names_en[p]} {round(weights[p] * 100)}%" for p in picks) + f" · cash {cash}%"
        why_ar = f"قوة اتجاه BTC (ADX) = {a_txt}، إشارات الاتجاه: {trend_signals}، الميم: {lottery_signals}، النسخ: {copy_signals}. توزيع المبلغ: {split_ar}"
        why_en = f"BTC trend strength (ADX) = {a_txt}, trend signals: {trend_signals}, meme: {lottery_signals}, copy: {copy_signals}. Split: {split_en}"
    else:
        why_ar = f"السوق بلا اتجاه واضح (ADX = {a_txt}) ولا توجد إشارات صالحة. يبقى البوت نقداً، وهذا قرار صحيح."
        why_en = f"No clear trend (ADX = {a_txt}) and no valid signals. The bot stays in cash, which is a valid decision."
    return Decision(picks, a, above, trend_signals, lottery_signals, copy_signals, weights, why_ar, why_en)
