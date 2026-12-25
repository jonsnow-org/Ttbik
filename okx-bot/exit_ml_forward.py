"""Forward-only dataset collector for the Pro 4H recovery-exit challenger.

This module records point-in-time decision features and settles their 12-bar outcomes
from public OHLCV data. It is deliberately disconnected from model inference, live
positions, account data and exchange order APIs.
"""
from __future__ import annotations

import json
import logging
import math

from backtest.exit_ml import (
    AGES, BAR_MS, HORIZON, MIN_EXPECTED_EDGE, PROFIT_BUFFER, ROUND_TRIP_COST,
    _barrier_return, _barrier_touched, _features, _funding_cost,
)

log = logging.getLogger(__name__)
STATE_KEY = "okx_exit_ml_forward_state_v1"
SUMMARY_KEY = "okx_exit_ml_forward_summary_v1"
STATE_VERSION = 1
MAX_PENDING = 2_000
MAX_SEEN_KEYS = 10_000
MAX_CANDLES = 220
DATA_GAP_GRACE_MS = 2 * BAR_MS
SAMPLE_KIND = "exit_ml_forward_sample"
DECISION_KIND = "exit_ml_forward_decision"
INVALID_KIND = "exit_ml_forward_invalid"


def _empty_state() -> dict:
    return {
        "version": STATE_VERSION,
        "pending": {},
        "seen_keys": [],
        "settled_count": 0,
        "invalid_count": 0,
        "last_update_ms": 0,
        "last_sample_ts": 0,
    }


def _load_state(store) -> dict:
    raw = store.meta_get(STATE_KEY)
    if not raw:
        return _empty_state()
    try:
        state = json.loads(raw)
        if state.get("version") != STATE_VERSION:
            return _empty_state()
        pending = state.get("pending")
        seen = state.get("seen_keys")
        if not isinstance(pending, dict) or not isinstance(seen, list):
            return _empty_state()
        clean = _empty_state()
        clean["pending"] = {
            str(key): value for key, value in pending.items()
            if isinstance(key, str) and isinstance(value, dict)
        }
        clean["seen_keys"] = [str(x) for x in seen[-MAX_SEEN_KEYS:] if isinstance(x, str)]
        for key in ("settled_count", "invalid_count", "last_update_ms", "last_sample_ts"):
            try:
                clean[key] = max(0, int(state.get(key) or 0))
            except (TypeError, ValueError):
                clean[key] = 0
        return clean
    except (TypeError, ValueError, json.JSONDecodeError):
        return _empty_state()


def _closed_candles(rows, now_ms: int) -> list:
    by_ts = {}
    for candle in rows or []:
        try:
            ts = int(candle.ts)
            values = (float(candle.o), float(candle.h), float(candle.l), float(candle.c), float(candle.vq))
            if ts < 0 or ts + BAR_MS > int(now_ms) or not all(math.isfinite(x) for x in values):
                continue
            if min(values[:4]) <= 0 or values[1] < max(values[0], values[2], values[3]) or values[2] > min(values[0], values[3]):
                continue
            by_ts[ts] = candle
        except (TypeError, ValueError, AttributeError):
            continue
    return [by_ts[key] for key in sorted(by_ts)]


def _remember(state: dict, key: str) -> bool:
    seen = state["seen_keys"]
    if key in seen:
        return False
    seen.append(key)
    if len(seen) > MAX_SEEN_KEYS:
        del seen[:-MAX_SEEN_KEYS]
    return True


async def _candles_for_instruments(md, instruments: set[str], now_ms: int) -> dict[str, list]:
    result = {}
    for inst in sorted(instruments):
        try:
            rows = await md.candles(inst, "4H", MAX_CANDLES)
            result[inst] = _closed_candles(rows, now_ms)
        except Exception as exc:  # public data gaps must not affect paper positions
            log.warning("exit-ML forward candles unavailable for %s: %s", inst, exc)
    return result


def _settle_pending(store, state: dict, candles_by_inst: dict[str, list], now_ms: int) -> None:
    for key, sample in list(state["pending"].items()):
        inst = str(sample.get("inst") or "")
        bars = candles_by_inst.get(inst) or []
        if not bars:
            continue
        by_ts = {int(c.ts): c for c in bars}
        decision_ts = int(sample["decision_ts"])
        future_ts = [decision_ts + i * BAR_MS for i in range(HORIZON)]
        future = [by_ts.get(ts) for ts in future_ts]
        if any(candle is None for candle in future):
            if int(now_ms) > int(sample["future_end_ts"]) + DATA_GAP_GRACE_MS:
                state["invalid_count"] += 1
                store.record_research_snapshot(
                    int(now_ms), INVALID_KIND, inst, key,
                    {"reason": "incomplete_forward_candle_window", "decision_ts": decision_ts,
                     "required_bars": HORIZON, "source": "pro_4h_forward_paper"},
                )
                del state["pending"][key]
            continue
        try:
            wait_return = float(_barrier_return(
                float(sample["entry"]), int(sample["side"]), float(sample["stop_distance"]),
                future, age_bars=int(sample["age"]),
            ))
            exit_now = float(sample["exit_now_return"])
            incremental = wait_return - exit_now
            if not all(math.isfinite(x) for x in (wait_return, exit_now, incremental)):
                raise ValueError("non-finite forward outcome")
            payload = {
                **sample,
                "event": "settled",
                "wait_return": wait_return,
                "exit_now_return": exit_now,
                "incremental_return": incremental,
                "label": int(incremental >= MIN_EXPECTED_EDGE),
                "settled_ts": int(now_ms),
                "future_bars": HORIZON,
                "source": "pro_4h_forward_paper",
                "paper_only": True,
                "live_model_enabled": False,
            }
            store.record_research_snapshot(int(now_ms), SAMPLE_KIND, inst, key, payload)
            state["settled_count"] += 1
            state["last_sample_ts"] = int(now_ms)
            del state["pending"][key]
        except Exception as exc:
            log.warning("exit-ML forward sample settlement failed for %s: %s", key, exc)
            state["invalid_count"] += 1
            store.record_research_snapshot(
                int(now_ms), INVALID_KIND, inst, key,
                {"reason": "settlement_error", "detail": str(exc)[:160],
                 "source": "pro_4h_forward_paper"},
            )
            del state["pending"][key]


def _capture_open_positions(store, state: dict, book: dict, candles_by_inst: dict[str, list], now_ms: int) -> None:
    for pos in list((book or {}).get("open") or []):
        if pos.get("strategy") != "momentum4h" or pos.get("paper_only") is not True:
            continue
        inst = str(pos.get("inst") or "")
        bars = candles_by_inst.get(inst) or []
        if len(bars) < 80:
            continue
        try:
            entry = float(pos["entry"])
            stop = float(pos["stop"])
            side = 1 if str(pos["side"]).lower() == "long" else -1
            opened_ts = int(pos["opened_ts"])
            stop_distance = abs(entry - stop)
            if not all(math.isfinite(x) and x > 0 for x in (entry, stop, stop_distance)) or stop_distance <= 0:
                continue
            entry_idx = next(
                (i for i, candle in enumerate(bars) if int(candle.ts) + BAR_MS > opened_ts),
                None,
            )
            if entry_idx is None:
                continue
            for age in AGES:
                decision_idx = entry_idx + int(age) - 1
                if decision_idx >= len(bars):
                    continue
                decision_candle = bars[decision_idx]
                decision_ts = int(decision_candle.ts) + BAR_MS
                if decision_ts > int(now_ms):
                    continue
                trade_id = str(pos.get("trade_id") or "")
                if not trade_id:
                    continue
                key = f"{trade_id}:{age}:{decision_candle.ts}"
                if key in state["pending"] or not _remember(state, key):
                    continue
                close = float(decision_candle.c)
                exit_now = side * (close / entry - 1.0) - ROUND_TRIP_COST - _funding_cost(int(age))
                if not math.isfinite(exit_now) or exit_now >= 0:
                    continue
                stop_px = entry - side * stop_distance
                target_px = entry + side * entry * (ROUND_TRIP_COST + PROFIT_BUFFER)
                if _barrier_touched(bars, entry_idx, decision_idx, side, stop_px, target_px):
                    continue
                history_start = max(0, decision_idx - 120)
                history = bars[history_start:decision_idx + 1]
                feature_entry_idx = max(0, entry_idx - history_start)
                feature_row = _features(history, feature_entry_idx, side, int(age), entry, stop_distance)
                if len(feature_row) == 0 or not all(math.isfinite(float(x)) for x in feature_row):
                    continue
                if len(state["pending"]) >= MAX_PENDING:
                    state["seen_keys"].remove(key)
                    return
                payload = {
                    "schema_version": 1,
                    "trade_id": trade_id,
                    "dependence_group": trade_id,
                    "candidate": "pro_4h",
                    "inst": inst,
                    "side": side,
                    "age": int(age),
                    "features": [float(x) for x in feature_row],
                    "entry": entry,
                    "stop_distance": stop_distance,
                    "decision_bar_ts": int(decision_candle.ts),
                    "decision_ts": decision_ts,
                    "future_end_ts": decision_ts + HORIZON * BAR_MS,
                    "decision_price": close,
                    "exit_now_return": float(exit_now),
                    "source": "pro_4h_forward_paper",
                    "paper_only": True,
                    "live_model_enabled": False,
                }
                state["pending"][key] = payload
                store.record_research_snapshot(int(now_ms), DECISION_KIND, inst, key, payload)
        except Exception as exc:  # noqa: BLE001 - one malformed paper row cannot stop the observer
            log.warning("exit-ML forward position skipped for %s: %s", inst, exc)
            continue


async def update(store, md, book: dict, now_ms: int) -> dict:
    """Collect and settle forward-only Pro 4H exit samples. No model inference and no orders."""
    state = _load_state(store)
    instruments = {
        str(sample.get("inst")) for sample in state["pending"].values()
        if isinstance(sample, dict) and sample.get("inst")
    }
    instruments.update(
        str(pos.get("inst")) for pos in ((book or {}).get("open") or [])
        if pos.get("strategy") == "momentum4h" and pos.get("inst")
    )
    if instruments:
        candles_by_inst = await _candles_for_instruments(md, instruments, int(now_ms))
        _settle_pending(store, state, candles_by_inst, int(now_ms))
        _capture_open_positions(store, state, book, candles_by_inst, int(now_ms))
    state["last_update_ms"] = int(now_ms)
    store.meta_set(STATE_KEY, json.dumps(state, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    summary = {
        "paper_only": True,
        "live_model_enabled": False,
        "pending_samples": len(state["pending"]),
        "settled_samples": int(state["settled_count"]),
        "invalid_samples": int(state["invalid_count"]),
        "last_sample_ts": int(state["last_sample_ts"]),
        "updated_ms": int(now_ms),
    }
    store.meta_set(SUMMARY_KEY, json.dumps(summary, separators=(",", ":"), allow_nan=False))
    return summary


def report(store, now_ms: int | None = None) -> dict:
    """Read-only sample counts; optional freshness data is calculated without touching the collector."""
    raw = store.meta_get(SUMMARY_KEY)
    try:
        value = json.loads(raw) if raw else {}
    except (TypeError, ValueError, json.JSONDecodeError):
        value = {}
    if not isinstance(value, dict):
        value = {}
    result = {
        "paper_only": True,
        "live_model_enabled": False,
        "pending_samples": max(0, int(value.get("pending_samples") or 0)),
        "settled_samples": max(0, int(value.get("settled_samples") or 0)),
        "invalid_samples": max(0, int(value.get("invalid_samples") or 0)),
        "last_sample_ts": max(0, int(value.get("last_sample_ts") or 0)),
        "updated_ms": max(0, int(value.get("updated_ms") or 0)),
    }
    if now_ms is not None:
        age = int(now_ms) - result["updated_ms"] if result["updated_ms"] else None
        result["age_ms"] = age
        result["stale"] = age is None or age < 0 or age > 15 * 60_000
    return result
