"""Market-regime aware Auto portfolio. Decisions remain deterministic and explainable."""
from __future__ import annotations

import copy

import math
from dataclasses import dataclass, field

from marketdata import Candle
from strategies.base import adx, atr, ema, roc

ADX_TREND = 25.0
CASH_RESERVE = 0.20
BASE_WEIGHT = {"trend": 0.50, "copy": 0.30, "lottery": 0.08, "grid": 0.12, "momentum4h": 0.10, "patient": 0.10, "indicators": 0.10, "breakout4h": 0.10, "volume4h": 0.05,
               "momentum_x": 0.05, "trend_x": 0.05, "spotgrid": 0.15, "breakout_alt": 0.05, "deepdip": 0.10, "wgrid": 0.05, "breakout_fast": 0.05}   # 0.05 = under watch: half a share
MAX_SINGLE = 0.50
MIN_RISK_SCALE = 1.0       # the market regime does not trim trade size (owner chose full size, 2026-12-28; see RESEARCH.md)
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


PROBATION_WEIGHT = 0.05      # a sleeve on probation never gets more than this share of the user's amount


# Idle capital: methods with nothing to do lend their share to tested methods that have a signal (RESEARCH.md 2026-12-29).
# Methods under watch (4H momentum, alt breakout), copy and indicators are never enlarged.
IDLE_BOOST_METHODS = frozenset({"trend", "lottery", "breakout4h", "breakout_fast", "volume4h", "momentum_x", "trend_x"})
MAX_IDLE_BOOST = 2.0


def idle_boost(weights: dict, active: set) -> dict[str, float]:
    """New weights for this tick. `active` = methods with a fresh signal or an open position; spot sleeves and the grid
    always keep their reserved share. Never lowers a weight and never spends the cash reserve."""
    held = set(active) | {"patient", "spotgrid", "grid"}
    used = 0.0
    for sid in held:
        base = BASE_WEIGHT.get(sid, 0.0)
        used += float(weights.get(sid, 0.0) or 0.0) if sid in weights else (base if sid in active else 0.0)
    out = dict(weights)
    if used <= 0:
        return out
    factor = min(MAX_IDLE_BOOST, (1.0 - CASH_RESERVE) / used)
    if factor <= 1.0 + 1e-9:
        return out
    for sid in IDLE_BOOST_METHODS & set(active) & set(out):
        out[sid] = max(out[sid], min(MAX_SINGLE, out[sid] * factor))
    return out


def allocate(picks: list[str], caps: dict[str, float] | None = None) -> dict[str, float]:
    """Split between available sleeves, keeping at least 20% in cash. `caps` limits a sleeve below its base weight."""
    base = {p: min(BASE_WEIGHT[p], (caps or {}).get(p, BASE_WEIGHT[p])) for p in picks if p in BASE_WEIGHT}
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
    confidence_pct: float = 0.0


def btc_bias(btc: list[Candle]) -> int | None:
    """+1 above daily EMA100, -1 below; unknown without sufficient closed candles."""
    if len(btc) < BIAS_EMA + 1:
        return None
    closes = [c.c for c in btc[-300:]]
    return 1 if closes[-1] > ema(closes, BIAS_EMA) else -1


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
    scale = max(base_scale * confidence_scale, MIN_RISK_SCALE)
    return MarketState(name, strength, bias, above50, volatility, momentum, scale, confidence)


# Auto methods that carry no BTC filter of their own: they may short either way, but do not BUY while BTC is below its 100-day EMA.
LONG_GUARD = frozenset({"copy", "trend", "lottery", "indicators", "volume4h"})


def long_guard_blocks(sid: str, side: str, bias: int | None) -> bool:
    return sid in LONG_GUARD and side == "long" and bias is not None and bias < 0


def bias_allows(strategy, side: str, bias: int | None) -> bool:
    """Strategies with a BTC filter do not trade when the market regime is unknown."""
    if not getattr(strategy, "btc_filter", False):
        return True
    if bias is None:
        return False
    return (bias > 0) == (side == "long")


def choose(btc: list[Candle], trend_signals: int, lottery_signals: int,
           copy_signals: int = 0, grid_signals: int = 0,
           momentum4h_signals: int = 0, pro_promoted: bool = False, pro_probation: bool = False,
           indicator_signals: int = 0, breakout_signals: int = 0, volume_signals: int = 0,
           momentum_x_signals: int = 0, trend_x_signals: int = 0, breakout_alt_signals: int = 0,
           deepdip_signals: int = 0, wgrid_signals: int = 0, breakout_fast_signals: int = 0) -> Decision:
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
        # 4H momentum remains available in Auto whenever it emits a fresh signal.
        # The governor measures its evidence but does not silently switch the built method off.
        if momentum4h_signals > 0:
            picks.append("momentum4h")
        if breakout_signals > 0:
            picks.append("breakout4h")
        if breakout_fast_signals > 0:
            picks.append("breakout_fast")
        if breakout_alt_signals > 0:
            picks.append("breakout_alt")
        if volume_signals > 0:
            picks.append("volume4h")
        if momentum_x_signals > 0:
            picks.append("momentum_x")
        if trend_x_signals > 0:
            picks.append("trend_x")
        if indicator_signals > 0:
            picks.append("indicators")
        if deepdip_signals > 0:                          # crashes happen in every regime
            picks.append("deepdip")
        if wgrid_signals > 0:                            # weekend only, direction-neutral
            picks.append("wgrid")
        # The grid has already been prioritised above, and is only valid in a confirmed downtrend.

    # Every built-in method remains available to Auto. Strategy entry functions retain their own
    # regime/session rules: short grid needs a confirmed downtrend, weekend grid has its session,
    # and spot grid buys only while BTC is above its daily EMA100. Patient is allocated in every
    # known BTC regime, with a smaller sleeve outside a bullish/range state.
    auto_picks = [p for p in picks if p not in AUTO_HELD]
    patient_cap = None
    if state.name != "unknown":
        patient_cap = (0.10 if state.name in ("uptrend", "sideways") and state.btc_bias == 1 else 0.075)
        auto_picks.append("patient")
        auto_picks.append("spotgrid")
    weights = allocate(auto_picks, {"patient": patient_cap} if patient_cap is not None else None)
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
    names_ar = {"trend": "الاتجاه", "lottery": "اختراق الميم", "copy": "نسخ المتداولين", "grid": "شبكة بيع", "momentum4h": "زخم 4 ساعات", "breakout4h": "اختراق 4 ساعات", "breakout_fast": "اختراق سريع 4 ساعات", "volume4h": "اختراق الحجم", "breakout_alt": "اختراق العملات الأخرى", "momentum_x": "الزخم القوي", "trend_x": "الاتجاه المفلتر", "spotgrid": "الشبكة الفورية", "indicators": "المؤشرات اليومية", "patient": "صبور الفوري", "deepdip": "صيّاد الانهيار", "wgrid": "شبكة العطلة"}
    names_en = {"trend": "Trend", "lottery": "Meme breakout", "copy": "Copy traders", "grid": "Short grid", "momentum4h": "4H momentum", "breakout4h": "4H breakout", "breakout_fast": "Fast 4H breakout", "volume4h": "Volume breakout", "breakout_alt": "Alt-coin breakout", "momentum_x": "Strong momentum", "trend_x": "Filtered trend", "spotgrid": "Spot grid", "indicators": "Daily indicators", "patient": "Patient spot", "deepdip": "Crash catcher", "wgrid": "Weekend grid"}

    availability_ar, availability_en = [], []
    if patient_cap is not None and patient_cap < 0.10:
        availability_ar.append("صبور متاح بحصة 7.5% في هذا النظام")
        availability_en.append("Patient remains available at a 7.5% sleeve in this regime")
    if state.name != "unknown" and state.btc_bias != 1:
        availability_ar.append("الشبكة الفورية مفعّلة وتنتظر BTC فوق متوسط 100 يوم قبل الشراء")
        availability_en.append("Spot grid is enabled and waits for BTC above its 100-day average before buying")
    wait_ar = " " + "؛ ".join(availability_ar) + "." if availability_ar else ""
    wait_en = " " + "; ".join(availability_en) + "." if availability_en else ""
    if weights:
        cash = round((1 - sum(weights.values())) * 100)
        split_ar = " · ".join(f"{names_ar[p]} {round(weights[p] * 100)}%" for p in auto_picks) + f" · نقد {cash}%"
        split_en = " · ".join(f"{names_en[p]} {round(weights[p] * 100)}%" for p in auto_picks) + f" · cash {cash}%"
        why_ar = (f"حالة BTC: {state_ar}، ADX={a_txt}، زخم 20 يوماً="
                 f"{state.roc20_pct if state.roc20_pct is not None else 0:.1f}%. "
                 f"درجة توافق المؤشرات {state.confidence_pct:.0f}/100. "
                 f"الإشارات: اتجاه {trend_signals}، ميم {lottery_signals}، نسخ {copy_signals}، شبكة {grid_signals}، اختراق 4 ساعات {breakout_signals}، اختراق الحجم {volume_signals}، اختراق العملات الأخرى {breakout_alt_signals}، الزخم القوي {momentum_x_signals}، الاتجاه المفلتر {trend_x_signals}، زخم 4 ساعات {momentum4h_signals} (اعتماد آلي={bool(pro_promoted)}، تحت المراقبة={bool(pro_probation and not pro_promoted)}). "
                 f"{wait_ar.strip()} التوزيع: {split_ar}. معامل المخاطرة {state.risk_scale:.2f}.")
        why_en = (f"BTC regime: {state_en}, ADX={a_txt}, 20d momentum="
                 f"{state.roc20_pct if state.roc20_pct is not None else 0:.1f}%. "
                 f"Indicator confluence score {state.confidence_pct:.0f}/100. "
                 f"Signals: trend {trend_signals}, meme {lottery_signals}, copy {copy_signals}, grid {grid_signals}, "
                 f"4H breakout {breakout_signals}, volume breakout {volume_signals}, alt breakout {breakout_alt_signals}, strong momentum {momentum_x_signals}, filtered trend {trend_x_signals}, 4H momentum {momentum4h_signals} (promoted={bool(pro_promoted)}, probation={bool(pro_probation and not pro_promoted)}). "
                 f"{wait_en.strip()} Allocation: {split_en}. Risk scale {state.risk_scale:.2f}.")
    elif state.name == "unknown":
        why_ar = "لم تتوفر بيانات BTC اليومية الموثوقة؛ يمنع Auto فتح مراكز جديدة حتى تعود البيانات."
        why_en = "Reliable BTC daily context is unavailable; Auto blocks new entries until data recovers."
    else:
        why_ar = f"حالة السوق: {state_ar} (ADX={a_txt}). لا توجد إشارات مؤهلة الآن؛ يفحص البوت الإشارات باستمرار وينتظر نقداً.{wait_ar}"
        why_en = f"Market state: {state_en} (ADX={a_txt}). No eligible signal right now; the bot keeps scanning and holds cash.{wait_en}"

    return Decision(auto_picks, a, above, trend_signals, lottery_signals, copy_signals,
                    weights, why_ar, why_en, state.btc_bias, state.name,
                    state.risk_scale, state.atr_pct, state.confidence_pct)


def without_weekend_grid(decision: "Decision") -> "Decision":
    """Drop the weekend grid for an exchange that has no OKX grid bot."""
    if "wgrid" not in decision.strategies:
        return decision
    result = copy.copy(decision)
    result.strategies = [p for p in decision.strategies if p != "wgrid"]
    result.weights = {k: v for k, v in decision.weights.items() if k != "wgrid"}
    return result


def without_grid(decision: "Decision", mode_note: tuple[str, str] | None = None) -> "Decision":
    """Per-account view of an Auto decision without the grid sleeve, for accounts too small to meet OKX's grid minimum.

    The freed grid weight goes to the executable `copy` / `trend` sleeves (proportionally, never above MAX_SINGLE);
    whatever cannot be placed stays in cash. The shared market decision is not modified.
    """
    if "grid" not in decision.strategies:
        return decision
    picks = [p for p in decision.strategies if p != "grid"]
    weights = {p: float(decision.weights.get(p, 0.0)) for p in picks}
    if float(decision.weights.get("patient", 0.0)) > 0:
        weights["patient"] = float(decision.weights["patient"])
    freed = float(decision.weights.get("grid", 0.0))
    room = max(0.0, (1.0 - CASH_RESERVE) - sum(weights.values()))
    freed = min(freed, room)
    receivers = [p for p in ("copy", "trend") if p in weights] or [p for p in picks if p != "patient"]
    for _ in range(len(receivers) + 1):
        open_ = [p for p in receivers
                 if weights[p] < min(BASE_WEIGHT.get(p, MAX_SINGLE), MAX_SINGLE) - 1e-9]
        if freed <= 1e-9 or not open_:
            break
        total = sum(weights[p] for p in open_)
        given = 0.0
        for p in open_:
            portion = freed * (weights[p] / total) if total > 0 else freed / len(open_)
            add = min(portion, min(BASE_WEIGHT.get(p, MAX_SINGLE), MAX_SINGLE) - weights[p])
            weights[p] += add
            given += add
        freed -= given
        if given <= 1e-12:
            break
    weights = {p: math.floor(w * 10_000 + 1e-9) / 10_000 for p, w in weights.items()}
    names_ar = {"trend": "الاتجاه", "lottery": "اختراق الميم", "copy": "نسخ المتداولين", "momentum4h": "زخم 4 ساعات", "breakout4h": "اختراق 4 ساعات", "breakout_fast": "اختراق سريع 4 ساعات", "volume4h": "اختراق الحجم", "breakout_alt": "اختراق العملات الأخرى", "momentum_x": "الزخم القوي", "trend_x": "الاتجاه المفلتر", "spotgrid": "الشبكة الفورية", "indicators": "المؤشرات اليومية", "patient": "صبور الفوري", "deepdip": "صيّاد الانهيار", "wgrid": "شبكة العطلة"}
    names_en = {"trend": "Trend", "lottery": "Meme breakout", "copy": "Copy traders", "momentum4h": "4H momentum", "breakout4h": "4H breakout", "breakout_fast": "Fast 4H breakout", "volume4h": "Volume breakout", "breakout_alt": "Alt-coin breakout", "momentum_x": "Strong momentum", "trend_x": "Filtered trend", "spotgrid": "Spot grid", "indicators": "Daily indicators", "patient": "Patient spot", "deepdip": "Crash catcher", "wgrid": "Weekend grid"}
    cash = round((1 - sum(weights.values())) * 100)
    if picks:
        split_ar = " · ".join(f"{names_ar.get(p, p)} {round(weights[p] * 100)}%" for p in picks) + f" · نقد {cash}%"
        split_en = " · ".join(f"{names_en.get(p, p)} {round(weights[p] * 100)}%" for p in picks) + f" · cash {cash}%"
    else:
        split_ar, split_en = f"نقد {cash}%", f"cash {cash}%"
    note_ar = " (استُبعدت شبكة البيع: الحد الأدنى لهامشها لدى OKX أكبر مما يسمح به حجم الحساب، وأُعيد توزيع حصتها.)"
    note_en = " (Short grid excluded: its OKX minimum margin exceeds what this account size allows; its share was reallocated.)"
    if mode_note:
        note_ar, note_en = mode_note
    why_ar = decision.why_ar.split(" التوزيع: ")[0] + f" التوزيع: {split_ar}. معامل المخاطرة {decision.risk_scale:.2f}." + note_ar
    why_en = decision.why_en.split(" Allocation: ")[0] + f" Allocation: {split_en}. Risk scale {decision.risk_scale:.2f}." + note_en
    return Decision(picks, decision.adx, decision.btc_above_ema50, decision.trend_signals, decision.lottery_signals,
                    decision.copy_signals, weights, why_ar, why_en, decision.btc_bias, decision.market_state,
                    decision.risk_scale, decision.btc_atr_pct, decision.confidence_pct)



def without_patient(decision: "Decision", mode_note: tuple[str, str] | None = None) -> "Decision":
    """Remove the spot sleeve when its per-account budget cannot meet the exchange minimum."""
    if not float(decision.weights.get("patient", 0.0)):
        return decision
    picks = [p for p in decision.strategies if p != "patient"]
    weights = {p: float(decision.weights.get(p, 0.0)) for p in picks}
    freed = float(decision.weights.get("patient", 0.0))
    room = max(0.0, (1.0 - CASH_RESERVE) - sum(weights.values()))
    freed = min(freed, room)
    receivers = [p for p in ("copy", "trend") if p in weights]
    for _ in range(len(receivers) + 1):
        open_ = [p for p in receivers if weights[p] < min(BASE_WEIGHT.get(p, MAX_SINGLE), MAX_SINGLE) - 1e-9]
        if freed <= 1e-9 or not open_:
            break
        total = sum(BASE_WEIGHT.get(p, 1.0) for p in open_)
        given = 0.0
        for p in open_:
            portion = freed * (BASE_WEIGHT.get(p, 1.0) / total) if total > 0 else freed / len(open_)
            add = min(portion, min(BASE_WEIGHT.get(p, MAX_SINGLE), MAX_SINGLE) - weights[p])
            weights[p] += add
            given += add
        freed -= given
        if given <= 1e-12:
            break
    weights = {p: math.floor(w * 10_000 + 1e-9) / 10_000 for p, w in weights.items()}
    names_ar = {"trend": "الاتجاه", "lottery": "اختراق الميم", "copy": "نسخ المتداولين", "grid": "شبكة بيع", "momentum4h": "زخم 4 ساعات", "breakout4h": "اختراق 4 ساعات", "breakout_fast": "اختراق سريع 4 ساعات", "volume4h": "اختراق الحجم", "breakout_alt": "اختراق العملات الأخرى", "momentum_x": "الزخم القوي", "trend_x": "الاتجاه المفلتر", "spotgrid": "الشبكة الفورية", "indicators": "المؤشرات اليومية"}
    names_en = {"trend": "Trend", "lottery": "Meme breakout", "copy": "Copy traders", "grid": "Short grid", "momentum4h": "4H momentum", "breakout4h": "4H breakout", "breakout_fast": "Fast 4H breakout", "volume4h": "Volume breakout", "breakout_alt": "Alt-coin breakout", "momentum_x": "Strong momentum", "trend_x": "Filtered trend", "spotgrid": "Spot grid", "indicators": "Daily indicators"}
    cash = round((1 - sum(weights.values())) * 100)
    split_ar = " · ".join(f"{names_ar.get(p, p)} {round(weights[p] * 100)}%" for p in picks) + f" · نقد {cash}%"
    split_en = " · ".join(f"{names_en.get(p, p)} {round(weights[p] * 100)}%" for p in picks) + f" · cash {cash}%"
    why_ar = decision.why_ar.split(" التوزيع: ")[0] + f" التوزيع: {split_ar}. استُبعد صبور لأن حصة الحساب لا تبلغ الحد الأدنى للشراء."
    why_en = decision.why_en.split(" Allocation: ")[0] + f" Allocation: {split_en}. Patient was excluded because its account sleeve is below the minimum buy size."
    if mode_note:
        why_ar = decision.why_ar.split(" التوزيع: ")[0] + f" التوزيع: {split_ar}. {mode_note[0]}"
        why_en = decision.why_en.split(" Allocation: ")[0] + f" Allocation: {split_en}. {mode_note[1]}"
    return Decision(picks, decision.adx, decision.btc_above_ema50, decision.trend_signals, decision.lottery_signals,
                    decision.copy_signals, weights, why_ar, why_en, decision.btc_bias, decision.market_state,
                    decision.risk_scale, decision.btc_atr_pct, decision.confidence_pct)


EXPANSION_NAMES = {"trend_x_wide": ("الاتجاه المفلتر الموسّع", "Wide filtered trend"),
                   "momentum4h_wide": ("زخم 4 ساعات الموسّع", "Wide 4H momentum"),
                   "breakout1h": ("اختراق الساعة", "Hourly breakout")}


# All methods are kept active in Auto (owner decision Dec 31 2026: fix weak methods in place instead of excluding them).
AUTO_HELD: tuple[str, ...] = ()

EXPANSION_NOTE = (" طرق إضافية بمخاطرة 0.1% للصفقة: ", " Extra methods at 0.1% risk per trade: ")


def with_expansion(decision: "Decision", active: list[str]) -> "Decision":
    """Add the fixed-risk expansion sleeves after the original ones. They take no share of the split, so the copy and
    spot sleeves keep their size; their trades are sized by risk.AUTO_FIXED_RISK."""
    if not active or decision.market_state == "unknown" or decision.btc_bias is None:
        return decision
    result = copy.copy(decision)
    result.strategies = [*decision.strategies, *(s for s in active if s not in decision.strategies)]
    result.weights = dict(decision.weights)
    result.why_ar += EXPANSION_NOTE[0] + "، ".join(EXPANSION_NAMES[s][0] for s in active) + "."
    result.why_en += EXPANSION_NOTE[1] + ", ".join(EXPANSION_NAMES[s][1] for s in active) + "."
    return result
