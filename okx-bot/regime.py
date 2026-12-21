"""Market-regime aware Auto portfolio. Decisions remain deterministic and explainable."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from marketdata import Candle
from strategies.base import adx, atr, ema, roc

ADX_TREND = 25.0
CASH_RESERVE = 0.20
BASE_WEIGHT = {"trend": 0.50, "copy": 0.30, "lottery": 0.08, "grid": 0.12}
MAX_SINGLE = 0.50
BIAS_EMA = 100
REGIME_EMA = 50
HIGH_VOL_ATR_PCT = 0.045


@dataclass
class MarketState:
    name: str
    adx: float | None
    btc_bias: int | None
    above_ema50: bool | None
    atr_pct: float | None
    roc20_pct: float | None
    risk_scale: float


def allocate(picks: list[str]) -> dict[str, float]:
    """Split between available sleeves, keeping at least 20% in cash."""
    base = {p: BASE_WEIGHT[p] for p in picks if p in BASE_WEIGHT}
    total = sum(base.values())
    if total <= 0:
        return {}
    budget = 1.0 - CASH_RESERVE
    scale = min(1.0, budget / total) if total > budget else 1.0
    return {p: math.floor(min(w * scale, MAX_SINGLE) * 10_000) / 10_000 for p, w in base.items()}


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
    market_state: str = "unknown"
    risk_scale: float = 0.0
    btc_atr_pct: float | None = None


def btc_bias(btc: list[Candle]) -> int | None:
    """+1 above daily EMA100, -1 below; unknown without sufficient closed candles."""
    if len(btc) < BIAS_EMA + 1:
        return None
    closes = [c.c for c in btc[-300:]]
    return 1 if closes[-1] > ema(closes, BIAS_EMA) else -1


def classify_market(btc: list[Candle]) -> MarketState:
    """Classify BTC daily market state; unknown data produces a no-new-entry state."""
    if len(btc) < BIAS_EMA + 1 or btc[-1].c <= 0:
        return MarketState("unknown", None, None, None, None, None, 0.0)

    closes = [c.c for c in btc[-300:]]
    last = closes[-1]
    e50, e100 = ema(closes, 50), ema(closes, 100)
    strength = adx(btc[-300:], 14)
    volatility = atr(btc[-300:], 14) / last
    momentum = roc(btc[-300:], 20) * 100
    above50 = last > e50
    bias = 1 if last > e100 else -1

    if volatility >= HIGH_VOL_ATR_PCT:
        name, scale = "high_volatility", 0.35
    elif strength is not None and strength < 18 and abs(momentum) < 5:
        name, scale = "sideways", 0.50
    elif strength is not None and strength >= 20 and last > e50 > e100 and momentum > 0:
        name, scale = "uptrend", 1.0
    elif strength is not None and strength >= 20 and last < e50 < e100 and momentum < 0:
        name, scale = "downtrend", 1.0
    else:
        name, scale = "transition", 0.65

    return MarketState(name, strength, bias, above50, volatility, momentum, scale)


def bias_allows(strategy, side: str, bias: int | None) -> bool:
    """Strategies with a BTC filter do not trade when the market regime is unknown."""
    if not getattr(strategy, "btc_filter", False):
        return True
    if bias is None:
        return False
    return (bias > 0) == (side == "long")


def choose(btc: list[Candle], trend_signals: int, lottery_signals: int,
           copy_signals: int = 0, grid_signals: int = 0) -> Decision:
    state = classify_market(btc)
    a, above = state.adx, state.above_ema50
    picks: list[str] = []

    # Never open new trades from Auto on missing BTC context.
    if state.name != "unknown":
        trending = a is not None and a >= ADX_TREND
        # In confirmed bear markets, place the specialised short-grid sleeve first.
        # A same-instrument Trend position remains mutually exclusive with Grid.
        if grid_signals > 0 and state.name == "downtrend":
            picks.append("grid")
        if trending or trend_signals > 0:
            picks.append("trend")
        # Breakout sleeve is kept out of high-volatility and bearish states.
        if lottery_signals > 0 and above and state.name in ("uptrend", "transition"):
            picks.append("lottery")
        if copy_signals > 0:
            picks.append("copy")
        # The grid has already been prioritised above, and is only valid in a confirmed downtrend.

    weights = allocate(picks)
    a_txt = "?" if a is None else f"{a:.0f}"
    state_ar = {
        "unknown": "بيانات السوق غير كافية",
        "uptrend": "اتجاه صاعد",
        "downtrend": "اتجاه هابط",
        "sideways": "سوق عرضي",
        "high_volatility": "تقلب مرتفع",
        "transition": "مرحلة انتقالية",
    }.get(state.name, state.name)
    state_en = state.name.replace("_", " ")
    names_ar = {"trend": "الاتجاه", "lottery": "اختراق الميم", "copy": "نسخ المتداولين", "grid": "شبكة بيع"}
    names_en = {"trend": "Trend", "lottery": "Meme breakout", "copy": "Copy traders", "grid": "Short grid"}

    if picks:
        cash = round((1 - sum(weights.values())) * 100)
        split_ar = " · ".join(f"{names_ar[p]} {round(weights[p] * 100)}%" for p in picks) + f" · نقد {cash}%"
        split_en = " · ".join(f"{names_en[p]} {round(weights[p] * 100)}%" for p in picks) + f" · cash {cash}%"
        why_ar = (f"حالة BTC: {state_ar}، ADX={a_txt}، زخم 20 يوماً="
                 f"{state.roc20_pct if state.roc20_pct is not None else 0:.1f}%. "
                 f"الإشارات: اتجاه {trend_signals}، ميم {lottery_signals}، نسخ {copy_signals}، شبكة {grid_signals}. "
                 f"التوزيع: {split_ar}. معامل خفض المخاطر {state.risk_scale:.2f}.")
        why_en = (f"BTC regime: {state_en}, ADX={a_txt}, 20d momentum="
                 f"{state.roc20_pct if state.roc20_pct is not None else 0:.1f}%. "
                 f"Signals: trend {trend_signals}, meme {lottery_signals}, copy {copy_signals}, grid {grid_signals}. "
                 f"Allocation: {split_en}. Risk scale {state.risk_scale:.2f}.")
    elif state.name == "unknown":
        why_ar = "لم تتوفر بيانات BTC اليومية الموثوقة؛ يمنع Auto فتح مراكز جديدة حتى تعود البيانات."
        why_en = "Reliable BTC daily context is unavailable; Auto blocks new entries until data recovers."
    else:
        why_ar = f"حالة السوق: {state_ar} (ADX={a_txt}). لا توجد إشارات مؤهلة؛ يبقى البوت نقداً."
        why_en = f"Market state: {state_en} (ADX={a_txt}). No eligible signals; the bot stays in cash."

    return Decision(picks, a, above, trend_signals, lottery_signals, copy_signals,
                    weights, why_ar, why_en, state.btc_bias, state.name,
                    state.risk_scale, state.atr_pct)
