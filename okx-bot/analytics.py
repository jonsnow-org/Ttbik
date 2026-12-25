"""Paid quantitative analytics over the bot's own closed-position ledger."""
from __future__ import annotations

import math

from collections import defaultdict


def summarize(closed: list[dict], allocation: float) -> dict:
    """Return auditable performance metrics; no predictions or claims about future returns."""
    rows = sorted(closed, key=lambda p: (int(p.get("exit_ts") or 0), int(p.get("id") or 0)))
    pnl_values = [float(p.get("pnl") or 0.0) for p in rows]
    wins = [p for p in pnl_values if p > 0]
    losses = [-p for p in pnl_values if p < 0]
    total = sum(pnl_values)

    peak, equity, max_dd = 0.0, 0.0, 0.0
    losing_streak = longest_losing_streak = 0
    for pnl in pnl_values:
        equity += pnl
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
        if pnl < 0:
            losing_streak += 1
            longest_losing_streak = max(longest_losing_streak, losing_streak)
        else:
            losing_streak = 0

    grouped: dict[str, list[float]] = defaultdict(list)
    for row, pnl in zip(rows, pnl_values):
        grouped[str(row.get("strategy") or "unknown")].append(pnl)

    by_strategy = {}
    for name, values in sorted(grouped.items()):
        gross_win = sum(v for v in values if v > 0)
        gross_loss = -sum(v for v in values if v < 0)
        by_strategy[name] = {
            "trades": len(values),
            "wins": sum(v > 0 for v in values),
            "pnl": sum(values),
            "profit_factor": gross_win / gross_loss if gross_loss else (float("inf") if gross_win else None),
            "expectancy": sum(values) / len(values),
        }

    gross_win, gross_loss = sum(wins), sum(losses)
    return {
        "trades": len(rows),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": len(wins) / len(rows) if rows else 0.0,
        "profit_factor": gross_win / gross_loss if gross_loss else (float("inf") if gross_win else None),
        "expectancy": total / len(rows) if rows else 0.0,
        "average_win": gross_win / len(wins) if wins else 0.0,
        "average_loss": gross_loss / len(losses) if losses else 0.0,
        "net_pnl": total,
        "return_pct": total / allocation * 100 if allocation > 0 else 0.0,
        "max_drawdown": max_dd,
        "max_drawdown_pct": max_dd / allocation * 100 if allocation > 0 else 0.0,
        "longest_losing_streak": longest_losing_streak,
        "by_strategy": by_strategy,
        "source_note": "Closed-position ledger; live entries use OKX realized P&L when reconciliation is available.",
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
