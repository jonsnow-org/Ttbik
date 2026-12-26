"""Auditable quantitative analytics over the bot's closed-position ledger."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timezone


def _metrics(values: list[float]) -> dict:
    wins = [v for v in values if v > 0]
    losses = [-v for v in values if v < 0]
    gross_win, gross_loss = sum(wins), sum(losses)
    total = sum(values)
    return {
        "trades": len(values),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": len(wins) / len(values) if values else 0.0,
        "pnl": total,
        "profit_factor": gross_win / gross_loss if gross_loss else (float("inf") if gross_win else None),
        "expectancy": total / len(values) if values else 0.0,
        "average_win": gross_win / len(wins) if wins else 0.0,
        "average_loss": gross_loss / len(losses) if losses else 0.0,
    }


def _grouped(rows: list[dict], field: str, fallback: str = "unknown") -> dict:
    grouped: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        key = str(row.get(field) or fallback).strip()[:100] or fallback
        grouped[key].append(float(row.get("pnl") or 0.0))
    return {key: _metrics(values) for key, values in sorted(
        grouped.items(), key=lambda item: (sum(item[1]), item[0])
    )}


def _exit_month(row: dict) -> str:
    try:
        stamp = int(row.get("exit_ts") or 0)
        if stamp <= 0:
            return "unknown"
        if stamp < 100_000_000_000:  # tolerate legacy second-based timestamps
            stamp *= 1000
        return datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).strftime("%Y-%m")
    except (TypeError, ValueError, OverflowError, OSError):
        return "unknown"


def summarize(closed: list[dict], allocation: float) -> dict:
    """Return realized P&L, loss attribution and drawdown metrics without predictions."""
    rows = sorted(closed, key=lambda p: (int(p.get("exit_ts") or 0), int(p.get("id") or 0)))
    pnl_values = [float(p.get("pnl") or 0.0) for p in rows]
    overall = _metrics(pnl_values)

    peak, equity, max_dd = 0.0, 0.0, 0.0
    losing_streak = longest_losing_streak = 0
    holding_hours = []
    for row, pnl in zip(rows, pnl_values):
        equity += pnl
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
        if pnl < 0:
            losing_streak += 1
            longest_losing_streak = max(longest_losing_streak, losing_streak)
        else:
            losing_streak = 0
        try:
            opened = int(row.get("opened_ts") or 0)
            exited = int(row.get("exit_ts") or 0)
            if opened > 0 and exited >= opened:
                scale = 3_600_000 if max(opened, exited) >= 100_000_000_000 else 3600
                holding_hours.append((exited - opened) / scale)
        except (TypeError, ValueError):
            pass

    by_strategy = _grouped(rows, "strategy")
    by_instrument = _grouped(rows, "inst")
    by_side = _grouped(rows, "side")
    by_close_reason = _grouped(rows, "reason_close")
    by_month = _grouped(
        [{**row, "_month": _exit_month(row)} for row in rows], "_month"
    )
    estimated = sum(
        1 for row in rows
        if "estimated" in str(row.get("reason_close") or "").lower()
        or "settlement not found" in str(row.get("reason_close") or "").lower()
    )
    worst_trades = [
        {
            "inst": str(row.get("inst") or "unknown"),
            "strategy": str(row.get("strategy") or "unknown"),
            "side": str(row.get("side") or "unknown"),
            "pnl": float(row.get("pnl") or 0.0),
            "reason": str(row.get("reason_close") or "unknown"),
            "exit_ts": int(row.get("exit_ts") or 0),
        }
        for row in sorted(rows, key=lambda item: float(item.get("pnl") or 0.0))[:5]
        if float(row.get("pnl") or 0.0) < 0
    ]
    return {
        **overall,
        # Stable explicit alias used by owner diagnostics; retain "pnl" for existing callers.
        "net_pnl": overall["pnl"],
        "return_pct": overall["pnl"] / allocation * 100 if allocation > 0 else 0.0,
        "max_drawdown": max_dd,
        "max_drawdown_pct": max_dd / allocation * 100 if allocation > 0 else 0.0,
        "longest_losing_streak": longest_losing_streak,
        "average_holding_hours": sum(holding_hours) / len(holding_hours) if holding_hours else None,
        "estimated_closes": estimated,
        "by_strategy": by_strategy,
        "by_instrument": by_instrument,
        "by_side": by_side,
        "by_close_reason": by_close_reason,
        "by_month": by_month,
        "worst_trades": worst_trades,
        "source_note": (
            "Closed-position ledger. Live P&L is taken from OKX realized history when reconciled; "
            "paper P&L uses the bot's paper execution-cost model. Estimated/ambiguous settlements "
            "are counted separately and should not be treated as confirmed live results."
        ),
    }


def execution_reference(side: str, last_price: float, book: dict | None,
                        max_age_s: float = 2.0) -> tuple[float | None, str]:
    """Use a fresh executable-side top-of-book quote, else an audit-only last-price fallback."""
    if side not in ("long", "short"):
        return None, "unavailable"
    try:
        age = float((book or {}).get("age_s"))
        bid = float((book or {}).get("bid"))
        ask = float((book or {}).get("ask"))
        if (math.isfinite(age) and 0.0 <= age <= max_age_s
                and math.isfinite(bid) and math.isfinite(ask)
                and bid > 0 and ask >= bid):
            return (ask if side == "long" else bid), "top_of_book"
    except (TypeError, ValueError):
        pass
    try:
        last = float(last_price)
        if math.isfinite(last) and last > 0:
            return last, "last_price"
    except (TypeError, ValueError):
        pass
    return None, "unavailable"


def slippage_bps(side: str, reference: float, fill: float) -> float | None:
    """Execution quality of a fill. Positive = worse than the reference price."""
    if not (reference > 0 and fill > 0):
        return None
    return (1 if side == "long" else -1) * (fill - reference) / reference * 10_000
