"""Risk-only feedback from measured OKX market-order execution quality.

Only fresh top-of-book-to-fill measurements are considered. The controller can
reduce new live-entry risk after a meaningful sample; it never increases risk,
changes an open position, or treats missing/stale observations as poor execution.
"""
from __future__ import annotations

import math
import time

WINDOW_MS = 30 * 86_400_000
MIN_SAMPLES = 20
CACHE_TTL_S = 60.0
MAX_ROWS = 10_000

# The simulator budgets roughly 7 bps per side. Persistent adverse slippage at
# that level, with a worse upper tail, justifies a defensive size reduction.
MEDIAN_REDUCE_BPS = 7.0
P90_REDUCE_BPS = 15.0
MEDIAN_HALF_BPS = 14.0
P90_HALF_BPS = 30.0

_cache_store_id: int | None = None
_cache_loaded_at = 0.0
_cache_metrics: dict[tuple[str, str], dict] = {}


def _percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = max(0.0, min(1.0, float(q))) * (len(ordered) - 1)
    low = int(math.floor(position))
    high = int(math.ceil(position))
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def _scale(metrics: dict) -> tuple[float, str]:
    count = int(metrics.get("samples") or 0)
    median = float(metrics.get("median_bps") or 0.0)
    p90 = float(metrics.get("p90_bps") or 0.0)
    if count < MIN_SAMPLES:
        return 1.0, "insufficient_sample"
    if median >= MEDIAN_HALF_BPS and p90 >= P90_HALF_BPS:
        return 0.50, "persistent_severe_adverse_slippage"
    if median >= MEDIAN_REDUCE_BPS and p90 >= P90_REDUCE_BPS:
        return 0.75, "persistent_adverse_slippage"
    return 1.0, "execution_quality_within_guardrails"


def _load_metrics(store, now_ms: int) -> dict[tuple[str, str], dict]:
    global _cache_store_id, _cache_loaded_at, _cache_metrics
    store_id = id(store)
    if (_cache_store_id == store_id
            and time.monotonic() - _cache_loaded_at < CACHE_TTL_S):
        return _cache_metrics

    grouped: dict[tuple[str, str], list[float]] = {}
    latest: dict[tuple[str, str], int] = {}
    rows = store.research_snapshots(
        "execution_quality",
        since_ts=int(now_ms) - WINDOW_MS,
        limit=MAX_ROWS,
    )
    for row in rows:
        payload = row.get("payload") or {}
        # Last-trade fallback measurements remain auditable but cannot calibrate
        # this guard: only a fresh executable-side best bid/ask is suitable.
        if payload.get("reference_source") != "top_of_book":
            continue
        key = str(row.get("snapshot_key") or "")
        strategy = key.rsplit(":", 1)[-1]
        inst = str(row.get("inst") or "")
        if not strategy or not inst:
            continue
        try:
            slippage = float(payload.get("slippage_bps"))
            ts = int(row.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(slippage) or not 0 < ts <= int(now_ms):
            continue
        pair = (strategy, inst)
        grouped.setdefault(pair, []).append(slippage)
        latest[pair] = max(latest.get(pair, 0), ts)

    metrics: dict[tuple[str, str], dict] = {}
    for pair, values in grouped.items():
        metrics[pair] = {
            "strategy": pair[0],
            "inst": pair[1],
            "samples": len(values),
            "median_bps": round(_percentile(values, 0.50), 4),
            "p90_bps": round(_percentile(values, 0.90), 4),
            "latest_ts": latest.get(pair, 0),
        }

    _cache_store_id = store_id
    _cache_loaded_at = time.monotonic()
    _cache_metrics = metrics
    return metrics


def decision(store, strategy: str, inst: str, now_ms: int) -> dict:
    """Return a conservative risk multiplier for one live strategy/instrument pair."""
    metrics = _load_metrics(store, int(now_ms)).get((str(strategy), str(inst)))
    if not metrics:
        metrics = {
            "strategy": str(strategy), "inst": str(inst), "samples": 0,
            "median_bps": 0.0, "p90_bps": 0.0, "latest_ts": 0,
        }
    scale, reason = _scale(metrics)
    return {**metrics, "risk_scale": min(1.0, max(0.50, scale)), "reason": reason}


def report(store, now_ms: int) -> dict:
    """Owner-reportable execution guard evidence, without account identifiers."""
    metrics = _load_metrics(store, int(now_ms))
    rows = []
    for item in metrics.values():
        if int(item.get("samples") or 0) < MIN_SAMPLES:
            continue
        scale, reason = _scale(item)
        rows.append({
            **item,
            "risk_scale": scale,
            "risk_reduction_pct": int(round((1.0 - scale) * 100)),
            "reason": reason,
        })
    rows.sort(key=lambda item: (
        -int(item["risk_reduction_pct"]),
        -float(item["p90_bps"]),
        -int(item["samples"]),
    ))
    return {
        "window_days": 30,
        "minimum_samples": MIN_SAMPLES,
        "reference": "fresh executable-side top of book",
        "rows": rows[:12],
        "evidence_note": "Risk reductions apply only to future live market orders; no data or fewer than 20 samples means no adjustment.",
    }


def clear_cache() -> None:
    """Reset the in-process cache for deterministic unit tests."""
    global _cache_store_id, _cache_loaded_at, _cache_metrics
    _cache_store_id = None
    _cache_loaded_at = 0.0
    _cache_metrics = {}
