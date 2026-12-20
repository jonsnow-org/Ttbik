"""Pure risk rules. Every order the engine ever sends must pass through these checks.

Defaults are deliberately conservative. They are constants here so they are reviewed in code, not
changed from chat.
"""
from __future__ import annotations

RISK_PER_TRADE_PCT = 0.015     # max loss per trade, as a fraction of the user's allocated amount
DAILY_LOSS_CAP_PCT = 0.05      # stop trading for the day after losing this fraction of the allocation
KILL_DRAWDOWN_PCT = 0.15       # close everything and pause after this drawdown from peak
MAX_LEVERAGE = 3
MAX_OPEN_POSITIONS = 3
from strategies import ALL_INSTRUMENTS  # noqa: E402  (strategies never import risk: no cycle)

from signals_feed import UNIVERSE as _FEED_UNIVERSE  # noqa: E402

ALLOWED_INSTRUMENTS = frozenset(ALL_INSTRUMENTS) | frozenset(_FEED_UNIVERSE)
MAX_GRID_LOSS_PCT = 0.03      # a short-grid sleeve may lose at most this share of the user's whole amount if its stop is hit
MAX_TRADE_LOSS_PCT = 0.05      # a minimum-size contract may exceed RISK_PER_TRADE_PCT, but never lose more than this share of the allocation


def validate_amount(amount: float, *, min_amount: float, max_amount: float, available: float | None = None) -> tuple[bool, str]:
    """Return (ok, reason_key). reason_key is a short code the UI translates."""
    if amount != amount or amount in (float("inf"), float("-inf")):
        return False, "amount_invalid"
    if amount < min_amount:
        return False, "amount_too_small"
    if amount > max_amount:
        return False, "amount_too_large"
    if available is not None and amount > available:
        return False, "amount_exceeds_balance"
    return True, "ok"


def position_notional(allocation: float, entry: float, stop: float, leverage: float = MAX_LEVERAGE) -> float:
    """Notional (quote currency) such that hitting `stop` loses at most RISK_PER_TRADE_PCT of the allocation.

    Capped by leverage * allocation. Returns 0 when inputs are not usable.
    """
    if allocation <= 0 or entry <= 0 or stop <= 0 or entry == stop:
        return 0.0
    leverage = min(max(leverage, 1.0), MAX_LEVERAGE)
    stop_distance_pct = abs(entry - stop) / entry
    by_risk = allocation * RISK_PER_TRADE_PCT / stop_distance_pct
    return min(by_risk, allocation * leverage)


def daily_loss_exceeded(day_start_equity: float, equity: float, allocation: float) -> bool:
    return (day_start_equity - equity) >= allocation * DAILY_LOSS_CAP_PCT


def kill_switch(peak_equity: float, equity: float) -> bool:
    if peak_equity <= 0:
        return False
    return (peak_equity - equity) / peak_equity >= KILL_DRAWDOWN_PCT


def order_allowed(instrument: str, leverage: float, open_positions: int, has_stop_loss: bool) -> tuple[bool, str]:
    """Gate for every order. A stop loss attached on the exchange side is mandatory."""
    if instrument not in ALLOWED_INSTRUMENTS:
        return False, "instrument_not_allowed"
    if leverage > MAX_LEVERAGE:
        return False, "leverage_too_high"
    if open_positions >= MAX_OPEN_POSITIONS:
        return False, "too_many_positions"
    if not has_stop_loss:
        return False, "stop_loss_required"
    return True, "ok"


def size_trade(allocation: float, entry: float, stop: float, risk_fraction: float, leverage: float,
               min_notional: float, open_notional: float = 0.0) -> tuple[float, str]:
    """Notional to trade, or (0, reason). `risk_fraction` is the strategy's risk (<= RISK_PER_TRADE_PCT).

    * normal case: size so a stop-out loses `risk_fraction` of the allocation, capped by leverage and by free exposure;
    * if that is below the exchange minimum contract, use the minimum only if its stop-out loss <= MAX_TRADE_LOSS_PCT.
    """
    leverage = min(max(leverage, 1.0), MAX_LEVERAGE)
    if allocation <= 0 or entry <= 0 or stop <= 0 or entry == stop:
        return 0.0, "bad_inputs"
    dist = abs(entry - stop) / entry
    cap = max(allocation * leverage - open_notional, 0.0)
    if cap <= 0:
        return 0.0, "no_exposure_left"
    want = min(allocation * min(risk_fraction, RISK_PER_TRADE_PCT) / dist, cap)
    if want >= min_notional:
        return want, "ok"
    if min_notional > cap:
        return 0.0, "min_contract_too_big"
    if min_notional * dist <= allocation * MAX_TRADE_LOSS_PCT:
        return min_notional, "min_contract"
    return 0.0, "min_contract_too_risky"
