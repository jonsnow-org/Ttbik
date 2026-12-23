"""Market-regime aware Auto portfolio. Decisions remain deterministic and explainable."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from marketdata import Candle
from strategies.base import adx, atr, ema, roc

ADX_TREND = 25.0
CASH_RESERVE = 0.20
BASE_WEIGHT = {"trend": 0.50, "copy": 0.30, "lottery": 0.08, "grid": 0.12, "momentum4h": 0.10}
FUNDING_CAP = {"sideways": 0.50, "transition": 0.40, "uptrend": 0.30, "downtrend": 0.20, "high_volatility": 0.20}
MAX_SINGLE = 0.50
BIAS_EMA = 100
REGIME_EMA = 50
HIGH_VOL_ATR_PCT = 0.08


@dataclass
class MarketState:
    name: str
    adx: float | None
    btc_bias: int | None
    above_ema50: bool | None
    atr_pct: float | None
    roc20_pct: float | None
    risk_scale: float
    confidence_pct: float
    probs: dict | None = None          # P(state) from the hidden Markov model (regime_hmm), when requested
    changepoint: float | None = None   # P(run length <= 5 bars) from Bayesian online changepoint detection
    risk_multiplier: float = 1.0       # smooth, <= 1; applied to sizing only when quant_policy enables regime_scaling


def funding_weight(state_name: str, used: float) -> float:
    """Capital for the delta-neutral funding sleeve: only what directional sleeves leave inside the 80% budget,
    capped by regime (most in a sideways market, least in strong or violent ones)."""
    room = 1.0 - CASH_RESERVE - max(0.0, used)
    return math.floor(max(0.0, min(FUNDING_CAP.get(state_name, 0.0), room, MAX_SINGLE)) * 10_000 + 1e-6) / 10_000


def allocate(picks: list[str], state_name: str = "unknown") -> dict[str, float]:
    """Split between available sleeves, keeping at least 20% in cash. The funding sleeve never shrinks a directional
    one: it takes the idle remainder."""
    base = {p: BASE_WEIGHT[p] for p in picks if p in BASE_WEIGHT}
    total = sum(base.values())
    budget = 1.0 - CASH_RESERVE
    scale = min(1.0, budget / total) if total > budget else 1.0
    weights = {p: math.floor(min(w * scale, MAX_SINGLE) * 10_000) / 10_000 for p, w in base.items()} if total > 0 else {}
    if "funding_arb" in picks:
        idle = funding_weight(state_name, sum(weights.values()))
        if idle > 0:
            weights["funding_arb"] = idle
    return weights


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
    confidence_pct: float = 0.0
    state_probs: dict | None = None
    changepoint: float | None = None


def btc_bias(btc: list[Candle]) -> int | None:
    """+1 above daily EMA100, -1 below; unknown without sufficient closed candles."""
    if len(btc) < BIAS_EMA + 1:
        return None
    closes = [c.c for c in btc[-300:]]
    return 1 if closes[-1] > ema(closes, BIAS_EMA) else -1


def with_probabilities(state: MarketState, view: dict | None) -> MarketState:
    if view:
        state.probs, state.changepoint, state.risk_multiplier = view["probs"], view["p_cp"], view["risk_mult"]
    return state


def classify_market(btc: list[Candle]) -> MarketState:
    """Classify BTC daily market state; unknown data produces a no-new-entry state."""
    if len(btc) < BIAS_EMA + 1 or btc[-1].c <= 0:
        return MarketState("unknown", None, None, None, None, None, 0.0, 0.0)

    closes = [c.c for c in btc[-300:]]
    last = closes[-1]
    e50, e100 = ema(closes, 50), ema(closes, 100)
    strength = adx(btc[-300:], 14)
    volatility = atr(btc[-300:], 14) / last
    momentum = roc(btc[-300:], 20) * 100
    above50 = last > e50
    bias = 1 if last > e100 else -1

    if volatility >= HIGH_VOL_ATR_PCT:
        name, base_scale = "high_volatility", 0.35
    elif strength is not None and strength < 18 and abs(momentum) < 5:
        name, base_scale = "sideways", 0.50
    elif strength is not None and strength >= 20 and last > e50 > e100 and momentum > 0:
        name, base_scale = "uptrend", 1.0
    elif strength is not None and strength >= 20 and last < e50 < e100 and momentum < 0:
        name, base_scale = "downtrend", 1.0
    else:
        name, base_scale = "transition", 0.65

    # Transparent weighted evidence score: trend strength, momentum and EMA alignment.
    adx_score = 0.0 if strength is None else min(1.0, max(0.0, (strength - 15.0) / 30.0))
    momentum_score = min(1.0, abs(momentum) / 20.0)
    ema_separation = abs(e50 - e100) / last
    ema_score = min(1.0, ema_separation / 0.04)
    vol_penalty = 1.0 - 0.35 * min(1.0, volatility / HIGH_VOL_ATR_PCT)
    confidence = max(0.0, min(100.0,
        (0.40 * adx_score + 0.35 * momentum_score + 0.25 * ema_score) * vol_penalty * 100.0))
    confidence_scale = 0.40 + 0.60 * confidence / 100.0
    scale = base_scale * confidence_scale
    return MarketState(name, strength, bias, above50, volatility, momentum, scale, confidence)


def bias_allows(strategy, side: str, bias: int | None) -> bool:
    """Strategies with a BTC filter do not trade when the market regime is unknown."""
    if not getattr(strategy, "btc_filter", False):
        return True
    if bias is None:
        return False
    return (bias > 0) == (side == "long")


def choose(btc: list[Candle], trend_signals: int, lottery_signals: int,
           copy_signals: int = 0, grid_signals: int = 0,
           momentum4h_signals: int = 0, pro_promoted: bool = False,
           funding_yield: float | None = None, funding_min: float = 0.05) -> Decision:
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
        # The 4H challenger enters Auto only after the independent research governor approves it.
        if pro_promoted and momentum4h_signals > 0:
            picks.append("momentum4h")
        # The grid has already been prioritised above, and is only valid in a confirmed downtrend.
        # Delta-neutral funding carry takes idle capital when the best annualised funding clears the threshold.
        if funding_yield is not None and funding_yield >= funding_min:
            picks.append("funding_arb")

    weights = allocate(picks, state.name)
    picks = [p for p in picks if p in weights]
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
    names_ar = {"trend": "الاتجاه", "lottery": "اختراق الميم", "copy": "نسخ المتداولين", "grid": "شبكة بيع", "momentum4h": "زخم 4 ساعات المعتمد", "funding_arb": "تحوّط التمويل (ورقي)"}
    names_en = {"trend": "Trend", "lottery": "Meme breakout", "copy": "Copy traders", "grid": "Short grid", "momentum4h": "Promoted 4H momentum", "funding_arb": "Funding carry (paper)"}

    if picks:
        cash = round((1 - sum(weights.values())) * 100)
        split_ar = " · ".join(f"{names_ar[p]} {round(weights[p] * 100)}%" for p in picks) + f" · نقد {cash}%"
        split_en = " · ".join(f"{names_en[p]} {round(weights[p] * 100)}%" for p in picks) + f" · cash {cash}%"
        why_ar = (f"حالة BTC: {state_ar}، ADX={a_txt}، زخم 20 يوماً="
                 f"{state.roc20_pct if state.roc20_pct is not None else 0:.1f}%. "
                 f"درجة توافق المؤشرات {state.confidence_pct:.0f}/100. "
                 f"الإشارات: اتجاه {trend_signals}، ميم {lottery_signals}، نسخ {copy_signals}، شبكة {grid_signals}، زخم 4 ساعات {momentum4h_signals} (اعتماد آلي={bool(pro_promoted)}). "
                 f"التوزيع: {split_ar}. معامل المخاطرة {state.risk_scale:.2f}.")
        why_en = (f"BTC regime: {state_en}, ADX={a_txt}, 20d momentum="
                 f"{state.roc20_pct if state.roc20_pct is not None else 0:.1f}%. "
                 f"Indicator confluence score {state.confidence_pct:.0f}/100. "
                 f"Signals: trend {trend_signals}, meme {lottery_signals}, copy {copy_signals}, grid {grid_signals}, "
                 f"4H momentum {momentum4h_signals} (promoted={bool(pro_promoted)}). "
                 f"Allocation: {split_en}. Risk scale {state.risk_scale:.2f}.")
    elif state.name == "unknown":
        why_ar = "لم تتوفر بيانات BTC اليومية الموثوقة؛ يمنع Auto فتح مراكز جديدة حتى تعود البيانات."
        why_en = "Reliable BTC daily context is unavailable; Auto blocks new entries until data recovers."
    else:
        why_ar = f"حالة السوق: {state_ar} (ADX={a_txt}). لا توجد إشارات مؤهلة؛ يبقى البوت نقداً."
        why_en = f"Market state: {state_en} (ADX={a_txt}). No eligible signals; the bot stays in cash."

    return Decision(picks, a, above, trend_signals, lottery_signals, copy_signals,
                    weights, why_ar, why_en, state.btc_bias, state.name,
                    state.risk_scale, state.atr_pct, state.confidence_pct)
