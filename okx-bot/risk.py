"""Pure portfolio risk rules. Every new exposure is sized against both trade and portfolio budgets."""
from __future__ import annotations

import math

RISK_PER_TRADE_PCT = 0.015
DAILY_LOSS_CAP_PCT = 0.05
KILL_DRAWDOWN_PCT = 0.15
MAX_LEVERAGE = 3
MAX_OPEN_POSITIONS = 12     # a count guard only: money at risk is bounded by MAX_PORTFOLIO_RISK_PCT whatever the count
# Two loss controls, both better on 2023-2024 AND 2025-2026 across all signal methods together (RESEARCH.md)
SIGNAL_METHODS = ("trend", "lottery", "momentum4h", "breakout4h", "breakout_alt", "breakout_fast", "volume4h", "momentum_x", "trend_x",
                  "trend_x_wide", "momentum4h_wide", "breakout1h")
# Wider Auto book (RESEARCH.md 2026-12-30). Only counts change; every money-at-risk cap below is untouched.
EXPANSION_METHODS = ("momentum4h_wide", "breakout1h", "trend_x_wide")   # Auto only, in this order, after the original methods
AUTO_MAX_OPEN_POSITIONS = 16
# Fixed stop risk per Auto trade as a share of the whole account, instead of sleeve share x method risk.
# Performance-weighted fixed stop risk per Auto trade (RESEARCH.md 2026-12-31):
# shifts budget toward proven multi-window winners while throttling high-frequency breakout1h;
# shared portfolio risk cap (3%), daily loss cap (5%), kill switch (15%) and leverage (3x) remain unchanged.
# The separate Auto deployment factor is applied below to non-resmom perpetual methods.
AUTO_FIXED_RISK = {
    "trend": 0.007,
    "lottery": 0.0015,
    "momentum4h": 0.0022,
    "breakout4h": 0.002,
    "breakout_alt": 0.0022,
    "volume4h": 0.002,
    "momentum_x": 0.0015,
    "trend_x": 0.0015,
    "indicators": 0.0015,
    "trend_x_wide": 0.0015,
    "momentum4h_wide": 0.0012,
    "breakout1h": 0.0015,
    "breakout_fast": 0.0015,
}
AUTO_FIXED_MIN_CONTRACT_RISK = 0.0075   # the smallest exchange order may risk up to this share of the account
MAX_SAME_SIDE_POSITIONS = 10  # Auto: crypto moves together, so more longs (or shorts) at once is one bigger bet
BREAKEVEN_AT_R = 1.0          # after a finished bar reached entry + 1x the initial risk, the stop moves to entry plus costs


def breakeven_level(strategy_id: str, side: str, entry: float, stop: float, opened_ts: int, cs: list) -> float | None:
    """The break-even stop, or None while no finished bar opened after the entry has gained the initial risk."""
    risked = abs(entry - stop)
    if strategy_id not in SIGNAL_METHODS or risked <= 0:
        return None
    later = [c for c in cs if c.ts >= opened_ts - 900_000]        # entries are placed just after a bar opens
    if not later:
        return None
    if side == "long":
        return entry * (1 + ESTIMATED_ROUND_TRIP_COST) if max(c.h for c in later) >= entry + BREAKEVEN_AT_R * risked else None
    return entry * (1 - ESTIMATED_ROUND_TRIP_COST) if min(c.l for c in later) <= entry - BREAKEVEN_AT_R * risked else None


PRO_MAX_OPEN_POSITIONS = 5  # 4H momentum holds at most this many of its OWN positions (RESEARCH.md 2026-12-29)

# Risk sizing includes a conservative round-trip fee/slippage allowance.
ESTIMATED_ROUND_TRIP_COST = 0.0014
MAX_PORTFOLIO_RISK_PCT = 0.03
MAX_GROSS_EXPOSURE_MULTIPLE = 3.0
COPY_MIN_CONTRACT_ACCOUNT_RISK_PCT = 0.0075  # small Auto accounts: a copy min-contract may risk up to 0.75% of the whole account
# Small Auto accounts: a sleeve of 5-10% of the amount can never afford the exchange's smallest order from its own budget,
# so that one smallest order may risk up to this share of the WHOLE account (all other caps still apply).
MIN_CONTRACT_ACCOUNT_RISK_PCT = {"copy": COPY_MIN_CONTRACT_ACCOUNT_RISK_PCT, "momentum4h": 0.005, "indicators": 0.005, "breakout4h": 0.0075, "volume4h": 0.005, "momentum_x": 0.005, "trend_x": 0.005, "breakout_alt": 0.005, "breakout_fast": 0.005, "deepdip": 0.005, "trend": 0.0075, "lottery": 0.005}
MAX_GRID_LOSS_PCT = 0.03  # legacy hard ceiling; the live grid engine now uses a stricter sleeve/portfolio budget

from strategies import ALL_INSTRUMENTS  # noqa: E402
from signals_feed import UNIVERSE as _FEED_UNIVERSE  # noqa: E402

ALLOWED_INSTRUMENTS = frozenset(ALL_INSTRUMENTS) | frozenset(_FEED_UNIVERSE)


def validate_amount(amount: float, *, min_amount: float, max_amount: float, available: float | None = None) -> tuple[bool, str]:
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
    """Legacy stop-only sizing helper; live entry sizing uses size_trade() including costs."""
    if allocation <= 0 or entry <= 0 or stop <= 0 or entry == stop:
        return 0.0
    leverage = min(max(leverage, 1.0), MAX_LEVERAGE)
    stop_distance_pct = abs(entry - stop) / entry
    by_risk = allocation * RISK_PER_TRADE_PCT / stop_distance_pct
    return min(by_risk, allocation * leverage)


def trade_risk_amount(notional: float, entry: float, stop: float,
                      cost_fraction: float = ESTIMATED_ROUND_TRIP_COST) -> float:
    """Estimated loss at the stop, including a conservative round-trip cost reserve."""
    if not all(math.isfinite(v) for v in (notional, entry, stop, cost_fraction)):
        return float("inf")
    if notional <= 0 or entry <= 0 or stop <= 0 or entry == stop:
        return float("inf")
    distance = abs(entry - stop) / entry
    return notional * (distance + max(0.0, cost_fraction))


def portfolio_risk_used(positions: list[dict],
                        cost_fraction: float = ESTIMATED_ROUND_TRIP_COST) -> float:
    """Sum of stop-loss risk across every locally managed open position."""
    total = 0.0
    for p in positions:
        try:
            notional = float(p.get("notional") or 0.0)
            entry = float(p.get("entry") or 0.0)
            stop = float(p.get("stop") or 0.0)
            if not all(math.isfinite(v) for v in (notional, entry, stop)) or notional <= 0 or entry <= 0 or stop <= 0 or entry == stop:
                return float("inf")
            total += trade_risk_amount(notional, entry, stop, cost_fraction)
        except (TypeError, ValueError):
            # Unknown position risk is not treated as zero.
            return float("inf")
    return total


def remaining_portfolio_risk(allocation: float, positions: list[dict],
                             max_fraction: float = MAX_PORTFOLIO_RISK_PCT,
                             cost_fraction: float = ESTIMATED_ROUND_TRIP_COST) -> float:
    """Remaining risk budget in quote currency; fail closed for malformed open positions."""
    if allocation <= 0:
        return 0.0
    used = portfolio_risk_used(positions, cost_fraction)
    if not math.isfinite(used):
        return 0.0
    return max(0.0, allocation * max_fraction - used)


def gross_exposure_used(positions: list[dict]) -> float:
    try:
        return sum(abs(float(p.get("notional") or 0.0)) for p in positions)
    except (TypeError, ValueError):
        return float("inf")


def daily_loss_exceeded(day_start_equity: float, equity: float, allocation: float) -> bool:
    return (day_start_equity - equity) >= allocation * DAILY_LOSS_CAP_PCT


def kill_switch(peak_equity: float, equity: float) -> bool:
    if peak_equity <= 0:
        return False
    return (peak_equity - equity) / peak_equity >= KILL_DRAWDOWN_PCT


# Where the profit lock starts and how far behind it stays, in R (initial risk), per strategy. None = no lock.
# Measured with `python -m backtest.exit_capital` (2022-2026, intrabar): the old single (1R, 1R) rule halved the
# daily-trend return. momentum4h had a later (2R, 2R) lock for a while: it raised the portfolio return, but replayed inside
# the official acceptance test it left only 3 of 5 years at profit factor 1.30 (4 without it), so it has none.
# copy/grid were not measured and keep the old rule.
LOCK_RULES = {"deepdip": None, "trend": None, "lottery": None, "momentum4h": None, "indicators": None, "breakout4h": None, "volume4h": None, "momentum_x": None, "trend_x": None, "breakout_alt": None,
              "trend_x_wide": None, "momentum4h_wide": None, "breakout1h": None,
              "resmom": None,   # resmom: fixed stop until the weekly rebalance, as tested
              "unlock": None}   # unlock: fixed stop until its window ends, as tested
DEFAULT_LOCK = (1.0, 1.0)
# Shorts of the tested signal methods lock profit late: break-even plus costs at +2R, then 2.5R behind (RESEARCH.md
# 2026-12-31). Longs keep running to their own exit: locking them cut 2023-24 badly.
SHORT_LOCK = (2.0, 2.5)
for _sid in ("trend", "lottery", "momentum4h", "breakout4h", "breakout_alt", "breakout_fast", "volume4h", "momentum_x", "trend_x",
             "indicators", "trend_x_wide", "momentum4h_wide", "breakout1h"):
    LOCK_RULES[_sid] = {"short": SHORT_LOCK}


# Risk level = multiplier on a strategy's risk per trade. The portfolio stop-risk, exposure, daily-loss and kill-switch
# caps are NOT multiplied, so every level stays inside them.
RISK_LEVELS = (1.0, 1.5, 2.0)          # what a user can choose for a single method
AUTO_RAISE = 1.5                       # the most the Auto modes may raise it by themselves
AUTO_CLEAR_CONFIDENCE = 60.0
AUTO_MAX_DRAWDOWN = 0.03
AUTO_NEEDS_TRADES = 20                 # the account's latest closed trades must be net positive before any raise
AUTO_RAISED_STRATEGIES = ("trend", "lottery")     # the only sleeves the raise was measured on


def auto_level(market_state: str, confidence: float, drawdown: float) -> float:
    """The Auto modes' own level: raised only in a clear BTC trend while the account is near its best. Fixed beforehand."""
    clear = market_state in ("uptrend", "downtrend") and float(confidence or 0.0) >= AUTO_CLEAR_CONFIDENCE
    return AUTO_RAISE if clear and drawdown < AUTO_MAX_DRAWDOWN else 1.0


def auto_level_for_account(market_state: str, confidence: float, allocation: float, pnls: list[float]) -> float:
    """``auto_level`` with the evidence requirement, from closed-trade P&L in time order."""
    recent = pnls[-AUTO_NEEDS_TRADES:]
    if len(recent) < AUTO_NEEDS_TRADES or sum(float(p or 0.0) for p in recent) <= 0:
        return 1.0
    return auto_level(market_state, confidence, drawdown_from_pnls(allocation, pnls))


def drawdown_from_pnls(allocation: float, pnls: list[float]) -> float:
    """Fraction below the best realised balance, from closed-trade P&L in time order."""
    balance = peak = float(allocation)
    for pnl in pnls:
        balance += float(pnl or 0.0)
        peak = max(peak, balance)
    return max(0.0, (peak - balance) / peak) if peak > 0 else 1.0


def side_rule(rule, side: str) -> tuple | None:
    """A rule is one (start, gap) pair for both sides, a per-side dict, or None."""
    return rule.get(side) if isinstance(rule, dict) else rule


# A signal that arrives after the price has already run far from its daily average is "chasing": half size (RESEARCH.md
# 2027-01-01). The trade is still taken, so the number of trades does not change.
STRETCH_EMA = 50
STRETCH_LIMIT = 0.075
STRETCH_SCALE = 0.5
STRETCH_METHODS = (*SIGNAL_METHODS, "indicators")


def stretch_scale(side: str, daily_closes: list[float]) -> float:
    """Size multiplier from completed daily closes. Too little history leaves the size unchanged."""
    if len(daily_closes) <= STRETCH_EMA:
        return 1.0
    alpha, avg = 2 / (STRETCH_EMA + 1), daily_closes[0]
    for close in daily_closes[1:]:
        avg += alpha * (close - avg)
    gap = daily_closes[-1] / avg - 1 if avg > 0 else 0.0
    return STRETCH_SCALE if (gap if side == "long" else -gap) > STRETCH_LIMIT else 1.0


def lock_rule(strategy_id: str, side: str = "long") -> tuple | None:
    return side_rule(LOCK_RULES.get(strategy_id, DEFAULT_LOCK), side)


def profit_lock_level(side: str, entry: float, initial_stop: float, mark_price: float,
                      current_stop: float, cost_fraction: float = ESTIMATED_ROUND_TRIP_COST,
                      start_r: float = 1.0, gap_r: float = 1.0) -> float | None:
    """Return a monotonic, cost-aware stop at +1R / +1.5R / +2R.

    At +1R protect break-even plus estimated costs; at +1.5R lock 0.5R; at +2R lock
    1R. The stop must remain behind the live market and may only tighten the current
    stop. This protects realized gains; it does not predict a take-profit price.
    """
    values = (entry, initial_stop, mark_price, current_stop, cost_fraction)
    if side not in ("long", "short") or not all(math.isfinite(float(v)) for v in values):
        return None
    if entry <= 0 or initial_stop <= 0 or mark_price <= 0 or current_stop <= 0 or entry == initial_stop:
        return None
    direction = 1.0 if side == "long" else -1.0
    initial_risk = abs(entry - initial_stop)
    if initial_risk <= 0:
        return None
    realized_r = direction * (mark_price - entry) / initial_risk
    if realized_r < start_r:
        return None
    # Trail in half-R steps, keeping roughly one R of unrealized profit behind.
    locked_r = max(0.0, math.floor((realized_r - gap_r) * 2.0 + 1e-12) / 2.0)
    cost_pad = entry * (max(0.0, cost_fraction) + 0.0005)
    candidate = entry + direction * (locked_r * initial_risk + cost_pad)
    if not math.isfinite(candidate) or candidate <= 0:
        return None
    if side == "long":
        if candidate <= current_stop or candidate >= mark_price * 0.998:
            return None
    else:
        if candidate >= current_stop or candidate <= mark_price * 1.002:
            return None
    return candidate


def open_count(positions: list, strategy_id: str | None, auto: bool = False) -> int:
    """How many open positions count against this strategy's limit: its own for 4H momentum, all of them otherwise."""
    positions = [p for p in positions if p.get("strategy") != RESMOM_ID]      # that sleeve has its own slots
    if strategy_id != "momentum4h":
        return len(positions)
    if len(positions) >= (AUTO_MAX_OPEN_POSITIONS if auto else MAX_OPEN_POSITIONS):
        return PRO_MAX_OPEN_POSITIONS                   # the account-wide count guard applies to it too
    return sum(1 for p in positions if p.get("strategy") == strategy_id)


def max_open_for(strategy_id: str | None, auto: bool = False) -> int:
    if strategy_id == "momentum4h":
        return PRO_MAX_OPEN_POSITIONS
    return AUTO_MAX_OPEN_POSITIONS if auto else MAX_OPEN_POSITIONS


def order_allowed(instrument: str, leverage: float, open_positions: int, has_stop_loss: bool,
                  strategy_id: str | None = None, auto: bool = False) -> tuple[bool, str]:
    if instrument not in ALLOWED_INSTRUMENTS:
        return False, "instrument_not_allowed"
    if not math.isfinite(leverage) or leverage < 1 or leverage > MAX_LEVERAGE:
        return False, "leverage_too_high"
    if open_positions < 0 or open_positions >= max_open_for(strategy_id, auto):
        return False, "too_many_positions"
    if not has_stop_loss:
        return False, "stop_loss_required"
    return True, "ok"


def size_trade(allocation: float, entry: float, stop: float, risk_fraction: float, leverage: float,
               min_notional: float, open_notional: float = 0.0, *,
               max_total_notional: float | None = None,
               cost_fraction: float = ESTIMATED_ROUND_TRIP_COST,
               min_contract_budget: float = 0.0,
               min_contract_ceiling: float | None = None,
               min_contract_exposure: float | None = None) -> tuple[float, str]:
    """Return notional whose stop loss PLUS estimated round-trip costs fit the trade budget.

    A minimum exchange contract is accepted only when it fits the strategy's original
    risk budget. The previous 3%-of-allocation exception could multiply a 0.5% strategy
    risk by six; that exception is intentionally removed.

    `risk_fraction` is the budget after the confidence / liquidity / volatility scales. On a small account those
    scales can push it below what the smallest contract risks, so `min_contract_budget` (USDT) carries the unscaled
    strategy budget, already limited by the caller to the remaining portfolio and cluster risk. It only decides
    whether the smallest contract may be bought; it never enlarges a larger order.
    """
    if not all(math.isfinite(v) for v in (allocation, entry, stop, risk_fraction, leverage, min_notional, open_notional)):
        return 0.0, "bad_inputs"
    if allocation <= 0 or entry <= 0 or stop <= 0 or entry == stop or min_notional < 0 or open_notional < 0:
        return 0.0, "bad_inputs"

    leverage = min(max(leverage, 1.0), MAX_LEVERAGE)
    risk_fraction = min(max(risk_fraction, 0.0), RISK_PER_TRADE_PCT)
    if risk_fraction <= 0:
        return 0.0, "risk_budget_exhausted"

    exposure_cap = max(allocation * leverage - open_notional, 0.0)
    if max_total_notional is not None:
        exposure_cap = min(exposure_cap, max(0.0, max_total_notional))
    # A small sleeve's exposure cap can sit below one exchange contract; `min_contract_exposure` (the account-wide room
    # left, set by the caller) lets that single smallest order through. Its loss at the stop is still checked below.
    min_fits = min_contract_exposure is not None and min_notional <= min_contract_exposure
    if exposure_cap <= 0 and not min_fits:
        return 0.0, "no_exposure_left"

    distance = abs(entry - stop) / entry
    risk_per_notional = distance + max(0.0, cost_fraction)
    if risk_per_notional <= 0:
        return 0.0, "bad_inputs"

    risk_budget = allocation * risk_fraction
    wanted = min(risk_budget / risk_per_notional, exposure_cap)
    if wanted >= min_notional:
        return wanted, "ok"
    if min_notional > exposure_cap and not min_fits:
        return 0.0, "min_contract_too_big"
    # `min_contract_ceiling` (USDT, optional) lets the caller raise the hard ceiling above the sleeve's own 1.5%
    # (small-account copy floor); the caller still limits it by the account, portfolio and cluster risk caps.
    hard = allocation * RISK_PER_TRADE_PCT if min_contract_ceiling is None else max(0.0, min_contract_ceiling)
    ceiling = max(risk_budget, min(min_contract_budget, hard))
    if min_notional * risk_per_notional <= ceiling:
        return min_notional, "min_contract"
    return 0.0, "min_contract_too_risky"


# ---------------------------------------------------------------- residual momentum sleeve (resmom.py)
# owner decision Dec 30 2026: this one method trades live in Auto without the promotion / forward-paper gate
# (it reaches PF 1.30 in 2 of 5 years, not 4; see strategy_governor.OWNER_EXEMPT).
RESMOM_ID = "resmom"
RESMOM_RISK = 0.0015                 # stop risk per position, share of the whole account
RESMOM_CAP = 0.012                   # stop risk of all its positions together
RESMOM_MIN_CONTRACT_RISK = 0.005     # the smallest exchange order may risk up to this
RESMOM_MAX_POSITIONS = 8
RESMOM_MIN_ROOM = 0.01               # USDT
# The dedicated resmom sleeve is filled first; other Auto perps run at 80% of their calibrated risk budget.
# Account-specific trade learning can still reduce individual methods; shared portfolio caps remain authoritative.
EXISTING_AUTO_RISK_SCALE = 0.8


def existing_auto_scale(strategy_id: str, auto: bool) -> float:
    return EXISTING_AUTO_RISK_SCALE if auto and strategy_id not in (RESMOM_ID, "manual", "grid", "wgrid") else 1.0


def unlock_order_allowed(leverage: float, positions: list[dict], limit: int) -> tuple[bool, str]:
    """The token-unlock short picks its coins from its own calendar: its own slots, no leverage."""
    if leverage != 1:
        return False, "leverage_too_high"
    if sum(p.get("strategy") == "unlock" for p in positions) >= limit:
        return False, "too_many_positions"
    return True, "ok"


def resmom_room(allocation: float, positions: list[dict]) -> float:
    """Stop risk the sleeve may still add: inside its own cap and the account's."""
    held = [p for p in positions if p.get("strategy") == RESMOM_ID]
    room = min(allocation * RESMOM_CAP - portfolio_risk_used(held), remaining_portfolio_risk(allocation, positions))
    return room if room > RESMOM_MIN_ROOM else 0.0


def resmom_order_allowed(listed: bool, leverage: float, positions: list[dict], side: str) -> tuple[bool, str]:
    """The sleeve has its own eight slots; money at risk stays inside the shared caps."""
    held = [p for p in positions if p.get("strategy") == RESMOM_ID]
    if not listed:
        return False, "instrument_not_allowed"
    if not math.isfinite(leverage) or leverage < 1 or leverage > MAX_LEVERAGE:
        return False, "leverage_too_high"
    if len(held) >= RESMOM_MAX_POSITIONS or sum(p.get("side") == side for p in held) >= RESMOM_MAX_POSITIONS // 2:
        return False, "too_many_positions"
    return True, "ok"
