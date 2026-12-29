"""Entry protections, modelled on Freqtrade's StoplossGuard / MaxDrawdown / CooldownPeriod / LowProfitPairs plus a trade-frequency cap
(the main lesson of the LLM trading contests: over-trading lets fees eat the edge). Pure functions over the user's closed positions,
so they are cheap to test. They only ever BLOCK new entries; they never touch open positions."""
from __future__ import annotations

HOUR = 3_600_000

STOP_WINDOW_H, STOP_LIMIT, STOP_PAUSE_H = 12, 2, 12       # 2 stop-outs within 12h pause all entries for 12h
DD_WINDOW_H, DD_LIMIT_PCT, DD_PAUSE_H = 48, 0.08, 24      # realized drawdown > 8% of the amount within 48h pauses 24h
COOLDOWN_H = 24                                           # no re-entry on the same instrument within 24h of its last close
WIN_COOLDOWN_H = 2                                        # ... but only 2h when that last close was profitable (a win is not a warning sign)
FLAT_LOSS_PCT = 0.0025                                    # a close that lost no more than about its fees (not a stop) is flat, not a warning
LOWPROFIT_DAYS, LOWPROFIT_MIN_TRADES, LOWPROFIT_LOCK_H = 7, 3, 48    # instrument with >= 3 trades and net loss in 7 days: locked 48h
MAX_TRADES_PER_DAY = 6                                    # entries (opened in the last 24h) per user


def _is_stop(p: dict) -> bool:
    reason = (p.get("reason_close") or "").lower()
    return "stop" in reason or ("exchange" in reason and (p.get("pnl") or 0) < 0 and "take" not in reason)


def _is_flat(p: dict) -> bool:
    notional = float(p.get("notional") or 0.0)
    return notional > 0 and not _is_stop(p) and float(p.get("pnl") or 0.0) >= -FLAT_LOSS_PCT * notional


SLOW = {
    "stop_window_h": STOP_WINDOW_H, "stop_limit": STOP_LIMIT, "stop_pause_h": STOP_PAUSE_H,
    "dd_window_h": DD_WINDOW_H, "dd_limit_pct": DD_LIMIT_PCT, "dd_pause_h": DD_PAUSE_H,
    "cooldown_h": COOLDOWN_H, "max_per_day": MAX_TRADES_PER_DAY, "lowprofit": True,
}
FAST = {
    "stop_window_h": 8, "stop_limit": 2, "stop_pause_h": 16,
    "dd_window_h": 48, "dd_limit_pct": 0.06, "dd_pause_h": 24,
    "cooldown_h": 36, "max_per_day": 4, "lowprofit": True,
}
AUTO_MAX_TRADES_PER_DAY = 8                               # Auto modes, with the wider universe (RESEARCH.md 2026-12-30)
PROFILES = {"slow": SLOW, "fast": FAST, "auto": {**SLOW, "max_per_day": AUTO_MAX_TRADES_PER_DAY}}


def check(closed: list[dict], opened_last_24h: int, inst: str, allocation: float, now_ms: int, profile: str = "slow") -> tuple[bool, str]:
    """Return (allowed, reason_key). `closed` are the user's closed positions (any order)."""
    cfg = PROFILES.get(profile, SLOW)
    STOP_WINDOW_H, STOP_LIMIT, STOP_PAUSE_H, COOLDOWN_H, MAX_TRADES_PER_DAY = (
        cfg["stop_window_h"], cfg["stop_limit"], cfg["stop_pause_h"],
        cfg["cooldown_h"], cfg["max_per_day"],
    )
    DD_WINDOW_H, DD_LIMIT_PCT, DD_PAUSE_H = (
        cfg["dd_window_h"], cfg["dd_limit_pct"], cfg["dd_pause_h"],
    )
    stops = sorted(p["exit_ts"] for p in closed if p.get("exit_ts") and _is_stop(p))
    if stops and now_ms - stops[-1] < STOP_PAUSE_H * HOUR:        # the guard fires when the latest stop-out is the 2nd within the window
        if sum(1 for s in stops if stops[-1] - s <= STOP_WINDOW_H * HOUR) >= STOP_LIMIT:
            return False, "prot_stoploss"

    recent = sorted((p for p in closed if p.get("exit_ts") and now_ms - p["exit_ts"] <= DD_WINDOW_H * HOUR), key=lambda p: p["exit_ts"])
    if recent and allocation > 0:
        equity = peak = worst = 0.0
        for p in recent:
            equity += p.get("pnl") or 0.0
            peak = max(peak, equity)
            worst = max(worst, peak - equity)
        if worst / allocation > DD_LIMIT_PCT and now_ms - recent[-1]["exit_ts"] < DD_PAUSE_H * HOUR:
            return False, "prot_drawdown"

    same = [p for p in closed if p["inst"] == inst and p.get("exit_ts")]
    if same:
        last = max(same, key=lambda p: p["exit_ts"])
        cooldown_h = COOLDOWN_H
        if (last.get("pnl") or 0) > 0 or _is_flat(last):    # a winning or break-even close keeps only a short cooldown
            cooldown_h = min(COOLDOWN_H, WIN_COOLDOWN_H)
        if now_ms - last["exit_ts"] < cooldown_h * HOUR:
            return False, "prot_cooldown"

    week = [p for p in same if now_ms - p["exit_ts"] <= LOWPROFIT_DAYS * 24 * HOUR]
    if cfg["lowprofit"] and len(week) >= LOWPROFIT_MIN_TRADES and sum(p.get("pnl") or 0 for p in week) < 0 and now_ms - max(p["exit_ts"] for p in week) < LOWPROFIT_LOCK_H * HOUR:
        return False, "prot_lowprofit"

    if opened_last_24h >= MAX_TRADES_PER_DAY:
        return False, "prot_frequency"
    return True, "ok"
