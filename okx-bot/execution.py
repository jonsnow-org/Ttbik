"""Maker-first (post-only) entries with a clean fallback, and execution-quality arithmetic.

The order state machine never guesses: it reports 'filled' or 'partial' (real exposure), 'unfilled' (exchange confirmed
zero fill, safe to fall back to market) or 'unknown' (anything else: the caller keeps the pending marker and halts).
"""
from __future__ import annotations

import asyncio

MAKER_TIMEOUT_S = 10.0
POLL_S = 2.0
_CANCELLED = {"canceled", "cancelled", "rejected", "mmp_canceled", "order_failed"}


def passive_price(side: str, bid: float, ask: float, tick: float, imbalance: float | None = None) -> float | None:
    """A price that rests on our side of the book. Improves the touch by one tick only when the spread has room and the
    book leans our way (the queue is likely to run away from us). Never crosses."""
    if not (bid > 0 and ask > bid and tick > 0):
        return None
    lean = 0.0 if imbalance is None else (imbalance if side == "long" else -imbalance)
    improve = tick if lean > 0.3 and ask - bid > 1.5 * tick else 0.0
    return bid + improve if side == "long" else ask - improve


def slippage_bps(side: str, reference: float, fill: float) -> float | None:
    """Positive = worse than the reference price."""
    if not (reference > 0 and fill > 0):
        return None
    return (1 if side == "long" else -1) * (fill - reference) / reference * 10_000


def _filled(row: dict) -> float:
    try:
        return float(row.get("accFillSz") or 0.0)
    except (TypeError, ValueError):
        return -1.0


def classify(row) -> str:
    if not isinstance(row, dict):
        return "unknown"
    state, got = str(row.get("state") or "").lower(), _filled(row)
    if got < 0:
        return "unknown"
    if state == "filled" and got > 0:
        return "filled"
    if state in _CANCELLED:
        return "partial" if got > 0 else "unfilled"
    return "unknown"


async def maker_entry(okx, uid: int, inst: str, *, place, cl_ord_id: str, timeout_s: float = MAKER_TIMEOUT_S,
                      poll_s: float = POLL_S, sleep=asyncio.sleep) -> tuple[str, dict | None]:
    """`place()` submits the post-only order. Polls, cancels the remainder, reads the final state back."""
    try:
        await place()
    except Exception as exc:          # the request may still have reached OKX: only the read-back below decides
        if getattr(okx, "is_auth_lost", None) and okx.is_auth_lost(exc):
            raise
    waited = 0.0
    row = None
    while True:
        try:
            row = await okx.order_details(uid, inst, cl_ord_id=cl_ord_id)
        except Exception:
            row = None
        if classify(row) != "unknown":
            return classify(row), row
        if waited >= timeout_s:
            break
        await sleep(poll_s)
        waited += poll_s
    try:
        await okx.cancel_order(uid, inst, cl_ord_id=cl_ord_id)
    except Exception:
        pass                          # it may have filled in the meantime: read again
    try:
        row = await okx.order_details(uid, inst, cl_ord_id=cl_ord_id)
    except Exception:
        return "unknown", None
    return classify(row), row
