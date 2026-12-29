"""Evidence-gated, autonomous promotion/demotion for research-only strategies.

This governor never changes a user's mode, login, allocation or consent. It only decides
whether an already-selected Auto portfolio may include the 4H momentum sleeve.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

POLICY_PATH = Path(__file__).with_name("strategy_promotion_policy.json")
STATE_KEY = "strategy_promotion:momentum4h"
SNAPSHOT_INTERVAL_MS = 5 * 60_000
POLICY_MAX_AGE_MS = 36 * 60 * 60_000
DECISION_MAX_AGE_MS = 15 * 60_000
FORWARD_WINDOW = 100
RECENT_WINDOW = 50


def _profit_factor(trades: list[dict]) -> float | None:
    wins = sum(max(0.0, float(t.get("net_pnl") or 0.0)) for t in trades)
    losses = -sum(min(0.0, float(t.get("net_pnl") or 0.0)) for t in trades)
    return wins / losses if losses > 0 else (None if wins <= 0 else math.inf)


def _window_metrics(trades: list[dict], starting_equity: float) -> dict:
    net = [float(t.get("net_pnl") or 0.0) for t in trades]
    equity = float(starting_equity)
    peak = equity
    # A non-positive/invalid starting balance must fail the drawdown gate closed.
    max_dd = 0.0 if math.isfinite(equity) and equity > 0 else 100.0
    for pnl in net:
        equity += pnl
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak * 100.0)
        else:
            max_dd = 100.0
    pf = _profit_factor(trades)
    return {
        "trades": len(trades),
        "net_pnl_usdt": round(sum(net), 6),
        "profit_factor": round(pf, 6) if pf is not None and math.isfinite(pf) else ("inf" if pf == math.inf else None),
        "max_drawdown_pct": round(max_dd, 6),
    }


def load_policy(now_ms: int) -> tuple[dict, bool, str]:
    try:
        policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        if not isinstance(policy, dict) or int(policy.get("schema_version") or 0) != 1:
            return {}, False, "invalid_policy_schema"
        if policy.get("strategy_id") != "momentum4h":
            return policy, False, "policy_strategy_mismatch"
        generated = int(policy.get("generated_ts_ms") or 0)
        if generated <= 0 or generated > int(now_ms) + 5 * 60_000:
            return policy, False, "policy_timestamp_invalid"
        if int(now_ms) - generated > POLICY_MAX_AGE_MS:
            return policy, False, "historical_policy_stale"
        if not policy.get("historical_eligible"):
            return policy, False, "historical_gate_not_passed"
        return policy, True, "historical_gate_passed"
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return {}, False, "historical_policy_unavailable"


def make_decision(policy: dict, policy_valid: bool, policy_reason: str,
                  book: dict, now_ms: int, previous: dict | None = None) -> dict:
    """Use historical and independent forward-paper evidence, with conservative demotion hysteresis."""
    allocation = float(book.get("allocation") or 1000.0)
    closed = sorted(
        [t for t in (book.get("closed") or []) if isinstance(t, dict)],
        key=lambda t: int(t.get("exit_ts") or 0),
    )
    stats = book.get("stats") or {}
    lifetime_count = int(stats.get("closed_trade_count") or 0)
    lifetime_net = float(stats.get("realized_net_pnl_usdt") or 0.0)
    forward_trades = closed[-FORWARD_WINDOW:]
    recent_trades = closed[-RECENT_WINDOW:]
    # Reconstruct the real equity at the start of each rolling window. Paper allocation
    # is fixed, so lifetime P&L minus the window P&L gives the pre-window balance.
    forward_start_equity = allocation + lifetime_net - sum(float(t.get("net_pnl") or 0.0) for t in forward_trades)
    recent_start_equity = allocation + lifetime_net - sum(float(t.get("net_pnl") or 0.0) for t in recent_trades)
    forward = _window_metrics(forward_trades, forward_start_equity)
    recent = _window_metrics(recent_trades, recent_start_equity)
    life_gp = float(stats.get("gross_profit_usdt") or 0.0)
    life_gl = float(stats.get("gross_loss_usdt") or 0.0)
    lifetime_pf = life_gp / life_gl if life_gl > 0 else (math.inf if life_gp > 0 else None)
    lifetime_dd = float(stats.get("realized_equity_max_drawdown_pct") or 0.0)
    marked_dd = float(book.get("max_equity_drawdown_pct") or lifetime_dd)
    if not math.isfinite(marked_dd) or marked_dd < 0:
        marked_dd = 100.0

    forward_pf = forward["profit_factor"]
    recent_pf = recent["profit_factor"]
    forward_pass = (
        forward["trades"] >= FORWARD_WINDOW
        and isinstance(forward_pf, (int, float)) and forward_pf >= 1.30
        and forward["net_pnl_usdt"] > 0
        and forward["max_drawdown_pct"] <= 10.0
        and recent["trades"] >= RECENT_WINDOW
        and isinstance(recent_pf, (int, float)) and recent_pf >= 1.10
        and recent["net_pnl_usdt"] > 0
        and lifetime_count >= FORWARD_WINDOW
        and lifetime_net > 0
        and lifetime_pf is not None and lifetime_pf >= 1.15
        and lifetime_dd <= 12.0
        and marked_dd <= 12.0
    )
    blockers = []
    if not policy_valid:
        blockers.append(policy_reason)
    if forward["trades"] < FORWARD_WINDOW:
        blockers.append("forward_sample_below_100_closed_trades")
    if not isinstance(forward_pf, (int, float)) or forward_pf < 1.30:
        blockers.append("forward_100_profit_factor_below_1_30")
    if forward["net_pnl_usdt"] <= 0:
        blockers.append("forward_100_net_pnl_not_positive")
    if forward["max_drawdown_pct"] > 10.0:
        blockers.append("forward_100_drawdown_above_10_pct")
    if recent["trades"] < RECENT_WINDOW:
        blockers.append("recent_sample_below_50_closed_trades")
    if not isinstance(recent_pf, (int, float)) or recent_pf < 1.10:
        blockers.append("recent_50_profit_factor_below_1_10")
    if recent["net_pnl_usdt"] <= 0:
        blockers.append("recent_50_net_pnl_not_positive")
    if lifetime_count < FORWARD_WINDOW:
        blockers.append("lifetime_sample_below_100_closed_trades")
    if lifetime_net <= 0:
        blockers.append("lifetime_net_pnl_not_positive")
    if lifetime_pf is None or lifetime_pf < 1.15:
        blockers.append("lifetime_profit_factor_below_1_15")
    if lifetime_dd > 12.0:
        blockers.append("lifetime_realized_drawdown_above_12_pct")
    if marked_dd > 12.0:
        blockers.append("lifetime_marked_equity_drawdown_above_12_pct")

    was_active = bool((previous or {}).get("active"))
    # Once promoted, retain only while recent evidence remains minimally healthy.
    # This avoids churn around activation thresholds but still removes a deteriorating sleeve.
    revoke_reasons = []
    if not policy_valid:
        revoke_reasons.append(policy_reason)
    if lifetime_pf is None or lifetime_pf < 1.05:
        revoke_reasons.append("lifetime_profit_factor_below_1_05")
    if max(lifetime_dd, marked_dd) > 15.0:
        revoke_reasons.append("lifetime_or_marked_drawdown_above_15_pct")
    if recent["trades"] >= RECENT_WINDOW and (
        not isinstance(recent_pf, (int, float)) or recent_pf < 1.0 or recent["net_pnl_usdt"] <= 0
    ):
        revoke_reasons.append("recent_50_performance_deteriorated")

    active = (was_active and not revoke_reasons) or (not was_active and policy_valid and forward_pass)
    if active:
        reason = "maintained_by_healthy_forward_evidence" if was_active else "automatically_promoted_after_all_gates"
    elif was_active:
        reason = "automatically_demoted_after_evidence_deterioration"
    else:
        reason = "awaiting_historical_and_forward_evidence"
    return {
        "strategy_id": "momentum4h",
        "active": bool(active),
        "reason": reason,
        "reason_details": revoke_reasons if was_active and revoke_reasons else blockers,
        "updated_ms": int(now_ms),
        "historical_eligible": bool(policy_valid),
        "historical_policy_generated_ms": int(policy.get("generated_ts_ms") or 0),
        "historical_policy_commit": str(policy.get("source_commit") or ""),
        "forward_100": forward,
        "recent_50": recent,
        "lifetime": {
            "closed_trades": lifetime_count,
            "net_pnl_usdt": round(lifetime_net, 6),
            "profit_factor": round(lifetime_pf, 6) if lifetime_pf is not None and math.isfinite(lifetime_pf) else ("inf" if lifetime_pf == math.inf else None),
            "realized_max_drawdown_pct": round(lifetime_dd, 6),
            "marked_equity_max_drawdown_pct": round(marked_dd, 6),
            "history_scope": str(stats.get("history_basis") or "unknown"),
        },
    }


def evaluate(store, book: dict, now_ms: int) -> dict:
    previous = {}
    try:
        previous = json.loads(store.meta_get(STATE_KEY) or "{}")
        if not isinstance(previous, dict):
            previous = {}
    except (TypeError, ValueError, json.JSONDecodeError):
        previous = {}
    policy, valid, reason = load_policy(now_ms)
    decision = make_decision(policy, valid, reason, book, now_ms, previous)
    try:
        store.record_research_snapshot(
            int(now_ms), "strategy_governor_decision", "momentum4h",
            str(int(now_ms) // SNAPSHOT_INTERVAL_MS), decision,
        )
        decision["snapshot_persisted"] = True
    except Exception:
        # If the audit record cannot be persisted, never activate a research candidate.
        decision["active"] = False
        decision["reason"] = "evidence_audit_persistence_failed"
        decision["reason_details"] = ["evidence_audit_persistence_failed"]
        decision["snapshot_persisted"] = False
    store.meta_set(STATE_KEY, json.dumps(decision, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    return decision


def is_active(store, now_ms: int) -> bool:
    """Fresh, persisted approval only; missing/stale state always excludes the candidate."""
    try:
        state = json.loads(store.meta_get(STATE_KEY) or "{}")
        if not isinstance(state, dict) or not state.get("active"):
            return False
        age = int(now_ms) - int(state.get("updated_ms") or 0)
        if age < 0 or age > DECISION_MAX_AGE_MS:
            return False
        _, policy_valid, _ = load_policy(now_ms)
        return bool(policy_valid and state.get("historical_eligible"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return False


# ---- probation: a tiny live share for a candidate that misses exactly one historical gate -------------------------
PROBATION_BLOCKERS = {"2025_2026_holdout_profit_factor_at_least_1_30"}
PROBATION_MIN_TRADES = 20            # forward evidence needed before the live results can veto it


def probation_active(store, now_ms: int) -> bool:
    """True when the 4H momentum sleeve may trade a small, capped share while it collects live evidence.

    This covers a candidate that passes every historical gate and still waits for its forward trades: passing more
    must never leave it with less than the candidate that misses the holdout gate.

    Conditions (all required, fail closed): the research policy is fresh and valid in structure; its ONLY failed gate is the
    2025-26 holdout profit factor (every other historical check passed and the holdout return is positive); the governor state is
    fresh; and the live book has not turned bad (with 20+ closed trades, lifetime profit factor >= 1.0 and net P&L > 0).
    """
    try:
        policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        if int(policy.get("schema_version") or 0) != 1 or policy.get("strategy_id") != "momentum4h":
            return False
        generated = int(policy.get("generated_ts_ms") or 0)
        if generated <= 0 or generated > int(now_ms) + 5 * 60_000 or int(now_ms) - generated > POLICY_MAX_AGE_MS:
            return False
        blockers = set(policy.get("blockers") or [])
        if blockers and blockers != PROBATION_BLOCKERS:
            return False                                     # any other failed gate keeps it out
        checks = policy.get("checks") or {}
        holdout = checks.get("holdout_2025_2026") or {}
        if float(holdout.get("return_pct") or 0) <= 0 or float(holdout.get("profit_factor") or 0) < 1.15:
            return False
        state = json.loads(store.meta_get(STATE_KEY) or "{}")
        if not isinstance(state, dict):
            return False
        age = int(now_ms) - int(state.get("updated_ms") or 0)
        if age < 0 or age > DECISION_MAX_AGE_MS:
            return False

        # Probation is still a live-entry permission. Require the exact current policy
        # to have been evaluated and its audit snapshot to have been durably persisted.
        # Without these checks, a failed audit write could block full promotion but
        # accidentally leave the 5% probation sleeve open.
        if state.get("strategy_id") != "momentum4h":
            return False
        if state.get("snapshot_persisted") is not True:
            return False
        if state.get("historical_eligible") is not (not blockers):
            return False
        if int(state.get("historical_policy_generated_ms") or 0) != generated:
            return False
        if str(state.get("historical_policy_commit") or "") != str(policy.get("source_commit") or ""):
            return False

        life = state.get("lifetime") or {}
        if int(life.get("closed_trades") or 0) >= PROBATION_MIN_TRADES:
            pf = life.get("profit_factor")
            if pf == "inf":
                pf = math.inf
            if not isinstance(pf, (int, float)) or pf < 1.0 or float(life.get("net_pnl_usdt") or 0) <= 0:
                return False
        return True
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return False

def report(store, now_ms: int) -> dict:
    """Read-only strategy-gate report for the owner dashboard; never changes trading state."""
    now_ms = int(now_ms)
    policy, policy_valid, policy_reason = load_policy(now_ms)
    try:
        state = json.loads(store.meta_get(STATE_KEY) or "{}")
        if not isinstance(state, dict):
            state = {}
    except (TypeError, ValueError, json.JSONDecodeError):
        state = {}

    updated = int(state.get("updated_ms") or 0)
    age = now_ms - updated if updated else None
    decision_fresh = age is not None and 0 <= age <= DECISION_MAX_AGE_MS
    active = bool(state.get("active")) and decision_fresh and policy_valid
    probation = (not active) and probation_active(store, now_ms)
    checks = policy.get("checks") if isinstance(policy.get("checks"), dict) else {}
    holdout = checks.get("holdout_2025_2026") if isinstance(checks.get("holdout_2025_2026"), dict) else {}
    blockers = policy.get("blockers") if isinstance(policy.get("blockers"), list) else []
    if not blockers and not policy_valid and policy_reason:
        blockers = [policy_reason]

    status = "promoted" if active else "probation" if probation else "disabled"
    decision_reason = str(state.get("reason") or "")
    if not decision_fresh:
        decision_reason = "decision_missing_or_stale"

    return {
        "strategy_id": "momentum4h",
        "status": status,
        "historical_eligible": bool(policy.get("historical_eligible")) and policy_valid,
        "policy_valid": bool(policy_valid),
        "policy_reason": str(policy_reason),
        "policy_generated_ts_ms": int(policy.get("generated_ts_ms") or 0),
        "policy_age_ms": now_ms - int(policy.get("generated_ts_ms") or 0) if policy.get("generated_ts_ms") else None,
        "historical_blockers": [str(x) for x in blockers[:8]],
        "holdout_2025_2026": {
            "trades": int(holdout.get("trades") or 0),
            "profit_factor": holdout.get("profit_factor"),
            "return_pct": holdout.get("return_pct"),
        },
        "decision_fresh": bool(decision_fresh),
        "decision_age_ms": age,
        "decision_reason": decision_reason,
        "decision_reason_details": [str(x) for x in (state.get("reason_details") or [])[:12]],
        "forward_100": state.get("forward_100") if isinstance(state.get("forward_100"), dict) else {},
        "recent_50": state.get("recent_50") if isinstance(state.get("recent_50"), dict) else {},
        "lifetime": state.get("lifetime") if isinstance(state.get("lifetime"), dict) else {},
        "probation_active": bool(probation),
    }


# owner decision Dec 30 2026: residual momentum trades live in Auto outside this governor.
# It is the only exception; this module's rules for every other method are unchanged.
OWNER_EXEMPT = {"resmom": "owner decision Dec 30 2026"}


def owner_exempt(strategy_id: str) -> bool:
    return strategy_id in OWNER_EXEMPT
