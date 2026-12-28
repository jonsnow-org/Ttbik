"""Conservative per-user, per-ledger learning from realized trade outcomes.

The controller only consumes closed trades. It can cut a strategy's future risk budget
or Auto sleeve after persistent deterioration. It never raises per-trade risk, never
promotes a strategy, and never mixes paper results with live results or users.
"""
from __future__ import annotations

import copy
import math

WINDOW_MS = 90 * 86_400_000
MAX_TRADES = 160
MIN_SAMPLES = 12
REWARD_SAMPLES = 20
MAX_AUTO_WEIGHT = 0.80


def _finite(value, default=None):
    try:
        number = float(value)
        return number if math.isfinite(number) else default
    except (TypeError, ValueError):
        return default


def _collect(store, uid: int, ledger: str, now_ms: int) -> dict[str, list[dict]]:
    if ledger not in ("paper", "live"):
        raise ValueError("invalid ledger")
    since = int(now_ms) - WINDOW_MS
    grouped: dict[str, list[dict]] = {}
    try:
        rows = store.closed_positions(int(uid), limit=MAX_TRADES, mode=ledger)
    except Exception:
        rows = []
    for row in rows:
        strategy = str(row.get("strategy") or "")
        close_reason = str(row.get("reason_close") or "").lower()
        # A close synthesized because OKX settlement history was missing is an estimate,
        # not a realized outcome. It must not train strategy risk or Auto allocation.
        if "settlement not found" in close_reason or "estimated" in close_reason:
            continue
        ts = int(row.get("exit_ts") or 0)
        pnl = _finite(row.get("pnl"))
        notional = _finite(row.get("notional"))
        if not strategy or ts < since or ts > int(now_ms) + 60_000 or pnl is None or notional is None or notional <= 0:
            continue
        grouped.setdefault(strategy, []).append({
            "ts": ts, "pnl": pnl, "notional": notional,
            "return_pct": pnl / notional * 100.0,
        })

    # Patient records spot-lot closes in its separate per-user/per-ledger JSON journal.
    try:
        from patient import load as load_patient
        state = load_patient(store, int(uid), ledger)
        for row in state.get("closed", []):
            ts = int(row.get("sell_ts") or 0)
            pnl = _finite(row.get("profit"))
            notional = _finite(row.get("cost"))
            if ts < since or ts > int(now_ms) + 60_000 or pnl is None or notional is None or notional <= 0:
                continue
            grouped.setdefault("patient", []).append({
                "ts": ts, "pnl": pnl, "notional": notional,
                "return_pct": pnl / notional * 100.0,
            })
    except Exception:
        pass

    for strategy in grouped:
        grouped[strategy].sort(key=lambda item: item["ts"])
        grouped[strategy] = grouped[strategy][-MAX_TRADES:]
    return grouped


def _metrics(rows: list[dict]) -> dict:
    ordered = sorted(rows, key=lambda item: item["ts"])
    wins = [row for row in ordered if row["pnl"] > 0]
    losses = [row for row in ordered if row["pnl"] < 0]
    gross_profit = sum(row["pnl"] for row in wins)
    gross_loss = sum(abs(row["pnl"]) for row in losses)
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else (math.inf if gross_profit > 0 else 0.0)
    returns = [row["return_pct"] for row in ordered]
    loss_streak = 0
    for row in reversed(ordered):
        if row["pnl"] < 0:
            loss_streak += 1
        else:
            break
    return {
        "samples": len(ordered),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": len(wins) / len(ordered) * 100.0 if ordered else 0.0,
        "gross_profit_usdt": gross_profit,
        "gross_loss_usdt": gross_loss,
        "net_pnl_usdt": sum(row["pnl"] for row in ordered),
        "profit_factor": profit_factor,
        "avg_return_pct": sum(returns) / len(returns) if returns else 0.0,
        "loss_streak": loss_streak,
        "first_trade_ts": ordered[0]["ts"] if ordered else None,
        "last_trade_ts": ordered[-1]["ts"] if ordered else None,
    }


def _risk_scale_from_rows(rows: list[dict]) -> float:
    if len(rows) < MIN_SAMPLES:
        return 1.0
    metrics = _metrics(rows[-min(20, len(rows)):])
    pf = float(metrics["profit_factor"])
    avg = float(metrics["avg_return_pct"])
    streak = int(metrics["loss_streak"])
    if streak >= 5 and avg < 0:
        return 0.70
    if pf < 0.70 and avg < 0:
        return 0.60
    if pf < 0.95 and avg < 0:
        return 0.80
    return 1.0


def strategy_risk_scale(store, uid: int, ledger: str, strategy: str, now_ms: int) -> float:
    """Return a [0.60, 1.0] risk multiplier from this user's own recent settled outcomes."""
    return _risk_scale_from_rows(_collect(store, uid, ledger, now_ms).get(str(strategy), []))


def adapt_auto_decision(store, uid: int, ledger: str, decision, now_ms: int):
    """Reduce weak Auto sleeves and reallocate at most half the freed weight to proven peers.

    Recipients need >=20 realized trades, PF >=1.20, positive average return and
    >=55% wins. Each remains under its original sleeve cap (and probationary 4H
    momentum remains <=5%). Unallocated balance remains cash.
    """
    result = copy.copy(decision)
    result.strategies = list(getattr(decision, "strategies", []) or [])
    original = dict(getattr(decision, "weights", {}) or {})
    if not original:
        result.weights = {}
        return result

    grouped = _collect(store, uid, ledger, now_ms)
    reports = {sid: _metrics(rows) for sid, rows in grouped.items()}
    baseline_total = sum(max(0.0, _finite(value, 0.0)) for value in original.values())
    adjusted = {}
    for sid, raw_weight in original.items():
        weight = max(0.0, _finite(raw_weight, 0.0))
        adjusted[sid] = weight * _risk_scale_from_rows(grouped.get(sid, []))
    freed = max(0.0, baseline_total - sum(adjusted.values()))

    recipients = []
    for sid in original:
        metrics = reports.get(sid)
        if not metrics or metrics["samples"] < REWARD_SAMPLES:
            continue
        if (metrics["profit_factor"] >= 1.20 and metrics["avg_return_pct"] > 0
                and metrics["win_rate_pct"] >= 55.0 and metrics["loss_streak"] < 5):
            recipients.append(sid)

    from regime import BASE_WEIGHT, PROBATION_WEIGHT
    room_by_strategy = {}
    for sid in recipients:
        cap = float(BASE_WEIGHT.get(sid, original.get(sid, 0.0)))
        if sid == "momentum4h" and float(original.get(sid, 0.0)) <= PROBATION_WEIGHT + 1e-9:
            cap = PROBATION_WEIGHT
        room_by_strategy[sid] = max(0.0, cap - adjusted.get(sid, 0.0))

    room = sum(room_by_strategy.values())
    remaining = min(freed * 0.50, room, max(0.0, MAX_AUTO_WEIGHT - sum(adjusted.values())))
    for _ in range(len(recipients) + 1):
        open_ = [sid for sid in recipients if room_by_strategy.get(sid, 0.0) > 1e-9]
        if remaining <= 1e-9 or not open_:
            break
        total_weight = sum(max(0.0, float(original.get(sid, 0.0))) for sid in open_)
        distributed = 0.0
        for sid in open_:
            share = (max(0.0, float(original.get(sid, 0.0))) / total_weight
                     if total_weight > 0 else 1.0 / len(open_))
            add = min(remaining * share, room_by_strategy[sid])
            adjusted[sid] = adjusted.get(sid, 0.0) + add
            room_by_strategy[sid] -= add
            distributed += add
        remaining -= distributed
        if distributed <= 1e-12:
            break

    result.weights = {sid: math.floor(max(0.0, value) * 10_000 + 1e-9) / 10_000
                      for sid, value in adjusted.items() if value > 0}
    if sum(result.weights.values()) > MAX_AUTO_WEIGHT + 1e-8:
        raise ValueError("adaptive Auto weights exceeded the 80% deployment ceiling")

    changed = any(abs(result.weights.get(sid, 0.0) - float(original.get(sid, 0.0))) >= 0.0001
                  for sid in set(original) | set(result.weights))
    if changed:
        result.why_ar = (str(getattr(result, "why_ar", "")) +
                         " التعلّم من الصفقات عدّل حصص Auto حسب النتائج المحققة؛ الجزء غير الموزع بقي نقداً.").strip()
        result.why_en = (str(getattr(result, "why_en", "")) +
                         " Realized-trade learning adjusted Auto weights; undistributed capital remains in cash.").strip()
    return result


def report(store, uid: int, now_ms: int) -> dict:
    """Owner-callable metrics; paper and live ledgers are kept separate."""
    output = {"window_days": 90, "minimum_samples": MIN_SAMPLES, "reward_samples": REWARD_SAMPLES}
    for ledger in ("paper", "live"):
        grouped = _collect(store, uid, ledger, now_ms)
        rows = []
        for strategy, trades in grouped.items():
            metrics = _metrics(trades)
            metrics["strategy"] = strategy
            metrics["risk_scale"] = _risk_scale_from_rows(trades)
            rows.append(metrics)
        rows.sort(key=lambda item: (-item["samples"], item["strategy"]))
        output[ledger] = {"total_closed_samples": sum(item["samples"] for item in rows), "strategies": rows}
    return output
