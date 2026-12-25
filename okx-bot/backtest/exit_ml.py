"""Walk-forward XGBoost challenger for managing underwater positions.

This is research-only. It never imports the OKX account client or submits orders.
The target is whether a trend-aligned position that is currently net-negative can
recover to a net-positive exit before its original protective stop, within 12 bars.
A classifier estimates recovery probability; a regressor estimates the incremental net return
from waiting rather than exiting now. Both are evaluated chronologically, never with shuffled splits.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from dataclasses import dataclass
from pathlib import Path

from backtest import data as D
from marketdata import Candle
from strategies.base import adx, atr
from strategies.momentum import TimeSeriesMomentum4H

BAR = "4H"
BAR_MS = 14_400_000
HORIZON = 12
AGES = (3, 6, 12, 24)
SAMPLE_STRIDE = 3
ROUND_TRIP_COST = 0.0014
PROFIT_BUFFER = 0.0030
STOP_ATR = 2.5
FUNDING_PER_8H = 0.0001
MIN_EXPECTED_EDGE = 0.0015
TRAIN_START = 1_640_995_200_000  # 2022-01-01 UTC
VALID_START = 1_735_689_600_000  # 2025-01-01 UTC
HOLDOUT_START = 1_767_225_600_000  # 2026-01-01 UTC
HOLDOUT_END = 1_798_761_600_000  # 2027-01-01 UTC

FEATURES = (
    "side",
    "age_bars",
    "loss_pct",
    "loss_r",
    "roc_3",
    "roc_6",
    "roc_12",
    "roc_24",
    "ema_8_gap",
    "ema_21_gap",
    "ema_55_gap",
    "atr_pct",
    "atr_expansion",
    "adx_14",
    "volume_z20",
    "range_atr",
    "close_location",
    "pullback_pct",
    "stop_gap_r",
)


@dataclass(frozen=True)
class Sample:
    ts: int
    inst: str
    age: int
    features: tuple[float, ...]
    label: int
    wait_return: float
    exit_now_return: float


def _ema(values: list[float], period: int) -> float:
    if not values:
        return 0.0
    alpha = 2.0 / (period + 1.0)
    value = float(values[0])
    for item in values[1:]:
        value = alpha * float(item) + (1.0 - alpha) * value
    return value


def _roc(closes: list[float], period: int, side: int) -> float:
    if len(closes) <= period or closes[-period - 1] <= 0:
        return 0.0
    return side * (closes[-1] / closes[-period - 1] - 1.0) * 100.0


def _trend_side(history: list[Candle]) -> int:
    """Use only information available at the hypothetical entry candle."""
    if len(history) < 65 or history[-1].c <= 0:
        return 0
    closes = [float(c.c) for c in history[-220:]]
    fast = _ema(closes[-100:], 20)
    slow = _ema(closes[-220:], 55)
    momentum = closes[-1] / closes[-13] - 1.0
    if closes[-1] > slow and fast > slow and momentum > 0:
        return 1
    if closes[-1] < slow and fast < slow and momentum < 0:
        return -1
    return 0


def _funding_cost(age_bars: int) -> float:
    # Conservative one-sided proxy; this is not a claim about the realised funding
    # direction or rate for a specific OKX position.
    return (max(0, int(age_bars)) * BAR_MS / (8 * 3_600_000)) * FUNDING_PER_8H


def _barrier_return(
    entry: float,
    side: int,
    stop_distance: float,
    future: list[Candle],
    age_bars: int = 0,
) -> float:
    """Net return at target, protective stop, or horizon; stop wins same-bar ambiguity."""
    if entry <= 0 or side not in (-1, 1) or stop_distance <= 0 or not future:
        raise ValueError("invalid barrier simulation inputs")
    stop = entry - side * stop_distance
    target = entry + side * entry * (ROUND_TRIP_COST + PROFIT_BUFFER)
    for n, candle in enumerate(future, start=1):
        stop_hit = candle.l <= stop if side > 0 else candle.h >= stop
        target_hit = candle.h >= target if side > 0 else candle.l <= target
        funding = _funding_cost(age_bars + n)
        if stop_hit:
            return -stop_distance / entry - ROUND_TRIP_COST - funding
        if target_hit:
            return ROUND_TRIP_COST + PROFIT_BUFFER - ROUND_TRIP_COST - funding
    last = future[-1].c
    gross = side * (last / entry - 1.0)
    return gross - ROUND_TRIP_COST - _funding_cost(age_bars + len(future))


def _features(
    history: list[Candle],
    entry_idx: int,
    side: int,
    age: int,
    entry: float,
    stop_distance: float,
) -> tuple[float, ...]:
    """Build a point-in-time feature row; caller passes candles ending at decision time."""
    current = history[-1]
    closes = [float(c.c) for c in history[-121:]]
    volumes = [max(0.0, float(c.vq)) for c in history[-20:]]
    current_atr = atr(history, 14)
    slow_atr = atr(history, 50) if len(history) >= 51 else current_atr
    current_adx = adx(history, 14)
    close = float(current.c)
    oriented_return = side * (close / entry - 1.0)
    stop_fraction = stop_distance / entry
    volume_mean = statistics.fmean(volumes) if volumes else 0.0
    volume_sd = statistics.pstdev(volumes) if len(volumes) > 1 else 0.0
    volume_z = (volumes[-1] - volume_mean) / volume_sd if volume_sd > 1e-12 else 0.0
    candle_range = max(0.0, float(current.h) - float(current.l))
    if candle_range > 0:
        close_location = side * ((close - float(current.l)) / candle_range * 2.0 - 1.0)
    else:
        close_location = 0.0
    since_entry = history[max(0, entry_idx):]
    if side > 0:
        peak = max(float(c.c) for c in since_entry)
        pullback = max(0.0, (peak - close) / entry * 100.0)
    else:
        trough = min(float(c.c) for c in since_entry)
        pullback = max(0.0, (close - trough) / entry * 100.0)
    stop_gap = max(0.0, side * (close - (entry - side * stop_distance)) / stop_distance)
    values = (
        float(side),
        float(age),
        max(0.0, -oriented_return) * 100.0,
        oriented_return / stop_fraction if stop_fraction > 0 else 0.0,
        _roc(closes, 3, side),
        _roc(closes, 6, side),
        _roc(closes, 12, side),
        _roc(closes, 24, side),
        side * (close / _ema(closes[-40:], 8) - 1.0) * 100.0,
        side * (close / _ema(closes[-80:], 21) - 1.0) * 100.0,
        side * (close / _ema(closes[-121:], 55) - 1.0) * 100.0,
        current_atr / close * 100.0 if close > 0 else 0.0,
        current_atr / slow_atr if slow_atr > 0 else 1.0,
        float(current_adx or 0.0),
        max(-8.0, min(8.0, volume_z)),
        candle_range / current_atr if current_atr > 0 else 0.0,
        close_location,
        pullback,
        stop_gap,
    )
    return tuple(float(x) if math.isfinite(float(x)) else 0.0 for x in values)


def _stopped_before(candles: list[Candle], start: int, end: int, side: int, stop: float) -> bool:
    for candle in candles[start:end + 1]:
        if (side > 0 and candle.l <= stop) or (side < 0 and candle.h >= stop):
            return True
    return False


def _target_touched_before(candles: list[Candle], start: int, end: int, side: int, target: float) -> bool:
    """A past take-profit touch means the hypothetical trade would already be closed."""
    for candle in candles[start:end + 1]:
        if (side > 0 and candle.h >= target) or (side < 0 and candle.l <= target):
            return True
    return False


def build_samples(data: dict[str, list[Candle]]) -> list[Sample]:
    """Generate trend-aligned, underwater position observations from public 4H candles."""
    samples: list[Sample] = []
    for inst, candles in sorted(data.items()):
        if len(candles) < 180:
            continue
        for decision_idx in range(125, len(candles) - HORIZON, SAMPLE_STRIDE):
            decision_ts = int(candles[decision_idx].ts + BAR_MS)
            if decision_ts < TRAIN_START or decision_ts >= HOLDOUT_END:
                continue
            current_price = float(candles[decision_idx].c)
            for age in AGES:
                entry_idx = decision_idx - age
                entry_history = candles[max(0, entry_idx - 120):entry_idx + 1]
                side = _trend_side(entry_history)
                if side == 0:
                    continue
                entry = float(candles[entry_idx].c)
                entry_atr = atr(entry_history, 14)
                if entry <= 0 or entry_atr <= 0:
                    continue
                stop_distance = STOP_ATR * entry_atr
                stop = entry - side * stop_distance
                if _stopped_before(candles, entry_idx + 1, decision_idx, side, stop):
                    continue
                target = entry + side * entry * (ROUND_TRIP_COST + PROFIT_BUFFER)
                if _target_touched_before(candles, entry_idx + 1, decision_idx, side, target):
                    continue
                current_gross = side * (current_price / entry - 1.0)
                exit_now = current_gross - ROUND_TRIP_COST - _funding_cost(age)
                # The model is specifically for positions whose executable net mark is red.
                if exit_now >= 0:
                    continue
                future = candles[decision_idx + 1:decision_idx + HORIZON + 1]
                if len(future) != HORIZON:
                    continue
                history = candles[max(0, decision_idx - 120):decision_idx + 1]
                feature_row = _features(history, max(0, len(history) - (decision_idx - entry_idx + 1)),
                                        side, age, entry, stop_distance)
                wait_return = _barrier_return(entry, side, stop_distance, future, age_bars=age)
                samples.append(Sample(
                    ts=decision_ts,
                    inst=inst,
                    age=age,
                    features=feature_row,
                    label=int(wait_return > 0.0),
                    wait_return=wait_return,
                    exit_now_return=exit_now,
                ))
    return sorted(samples, key=lambda item: (item.ts, item.inst, item.age))


def _auc(labels, scores) -> float | None:
    positives = sum(int(x) for x in labels)
    negatives = len(labels) - positives
    if not positives or not negatives:
        return None
    ordered = sorted(zip(scores, labels), key=lambda item: item[0])
    rank_sum = 0.0
    i = 0
    while i < len(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j][0] == ordered[i][0]:
            j += 1
        average_rank = ((i + 1) + j) / 2.0
        rank_sum += average_rank * sum(int(label) for _, label in ordered[i:j])
        i = j
    return (rank_sum - positives * (positives + 1) / 2.0) / (positives * negatives)


def _policy_returns(rows: list[Sample], probabilities, expected, threshold: float):
    decisions = []
    for row, probability, estimate in zip(rows, probabilities, expected):
        hold = float(probability) >= threshold and float(estimate) >= MIN_EXPECTED_EDGE
        decisions.append((row.wait_return if hold else row.exit_now_return, hold))
    return decisions


def _metrics(rows: list[Sample], probabilities, expected, threshold: float | None = None) -> dict:
    if not rows:
        return {"samples": 0}
    if threshold is None:
        policy = [(row.exit_now_return, False) for row in rows]
    else:
        policy = _policy_returns(rows, probabilities, expected, threshold)
    returns = [x[0] for x in policy]
    gains = sum(x for x in returns if x > 0)
    losses = -sum(x for x in returns if x < 0)
    base = [row.exit_now_return for row in rows]
    held = sum(1 for _, hold in policy if hold)
    labels = [row.label for row in rows]
    probs = [max(1e-7, min(1.0 - 1e-7, float(x))) for x in probabilities]
    brier = sum((p - y) ** 2 for p, y in zip(probs, labels)) / len(rows)
    return {
        "samples": len(rows),
        "held_count": held,
        "hold_rate_pct": round(100.0 * held / len(rows), 4),
        "mean_policy_return_pct": round(statistics.fmean(returns) * 100.0, 6),
        "median_policy_return_pct": round(statistics.median(returns) * 100.0, 6),
        "win_rate_pct": round(100.0 * sum(x > 0 for x in returns) / len(returns), 4),
        "profit_factor_diagnostic": round(gains / losses, 6) if losses > 0 else ("inf" if gains > 0 else None),
        "exit_now_mean_return_pct": round(statistics.fmean(base) * 100.0, 6),
        "always_wait_mean_return_pct": round(statistics.fmean(row.wait_return for row in rows) * 100.0, 6),
        "delta_vs_exit_now_pct_points": round((statistics.fmean(returns) - statistics.fmean(base)) * 100.0, 6),
        "recovery_auc": round(_auc(labels, probs), 6) if _auc(labels, probs) is not None else None,
        "recovery_brier": round(brier, 6),
        "overlap_warning": "Overlapping synthetic position observations; diagnostic screen, not a portfolio backtest.",
    }


def _calibration_bins(rows: list[Sample], probabilities, expected_delta) -> list[dict]:
    """Show whether recovery probabilities and incremental-return estimates calibrate by bin."""
    buckets = []
    for lower, upper in ((0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.000001)):
        selected = [
            (row, float(probability), float(delta))
            for row, probability, delta in zip(rows, probabilities, expected_delta)
            if lower <= float(probability) < upper
        ]
        if not selected:
            continue
        actual_deltas = [row.wait_return - row.exit_now_return for row, _, _ in selected]
        buckets.append({
            "probability_band": f"{lower:.1f}-{min(upper, 1.0):.1f}",
            "samples": len(selected),
            "mean_predicted_recovery_pct": round(statistics.fmean(p for _, p, _ in selected) * 100.0, 4),
            "actual_recovery_rate_pct": round(
                100.0 * statistics.fmean(row.label for row, _, _ in selected), 4
            ),
            "mean_predicted_incremental_return_pct": round(
                statistics.fmean(delta for _, _, delta in selected) * 100.0, 6
            ),
            "mean_realized_incremental_return_pct": round(
                statistics.fmean(actual_deltas) * 100.0, 6
            ),
            "positive_incremental_rate_pct": round(
                100.0 * statistics.fmean(value > 0 for value in actual_deltas), 4
            ),
        })
    return buckets


def select_threshold(rows: list[Sample], probabilities, expected) -> float | None:
    """Choose a single probability threshold on 2025 validation data, then freeze it."""
    if len(rows) < 300:
        return None
    baseline = statistics.fmean(row.exit_now_return for row in rows)
    candidates = []
    for threshold in (0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80):
        decisions = _policy_returns(rows, probabilities, expected, threshold)
        held = sum(1 for _, hold in decisions if hold)
        if held < 50:
            continue
        mean_return = statistics.fmean(value for value, _ in decisions)
        if mean_return > baseline:
            candidates.append((mean_return, threshold))
    return max(candidates)[1] if candidates else None


def train_and_evaluate(samples: list[Sample]) -> dict:
    """Train only on 2022-24, calibrate only on 2025, and report 2026 once."""
    train = [s for s in samples if TRAIN_START <= s.ts and s.ts + HORIZON * BAR_MS < VALID_START]
    valid = [s for s in samples if VALID_START <= s.ts and s.ts + HORIZON * BAR_MS < HOLDOUT_START]
    holdout = [s for s in samples if HOLDOUT_START <= s.ts and s.ts + HORIZON * BAR_MS < HOLDOUT_END]
    report = {
        "schema_version": 1,
        "model": "XGBoost recovery classifier + incremental net-return regressor",
        "bar": BAR,
        "horizon_bars": HORIZON,
        "horizon_hours": HORIZON * 4,
        "features": list(FEATURES),
        "train_period": "2022-01-01 through 2024-12-31",
        "validation_period": "2025-01-01 through 2025-12-31",
        "untouched_holdout_period": "2026-01-01 through 2026-12-31",
        "sample_counts": {"train": len(train), "validation": len(valid), "holdout": len(holdout)},
        "execution_model": {
            "round_trip_cost_fraction": ROUND_TRIP_COST,
            "net_profit_target_above_entry_fraction": PROFIT_BUFFER,
            "protective_stop_atr_multiple": STOP_ATR,
            "conservative_funding_proxy_per_8h": FUNDING_PER_8H,
            "same_bar_target_and_stop": "stop first",
        },
        "live_trading_enabled": False,
        "status": "insufficient_data",
    }
    if min(len(train), len(valid), len(holdout)) < 300:
        report["reason"] = "At least 300 temporally separated observations are required in each split."
        return report

    try:
        import numpy as np
        import xgboost as xgb
    except Exception as exc:
        report["status"] = "dependency_error"
        report["reason"] = f"XGBoost unavailable: {exc}"
        return report

    def arrays(rows):
        x = np.asarray([r.features for r in rows], dtype=np.float32)
        y = np.asarray([r.label for r in rows], dtype=np.float32)
        target = np.asarray([r.wait_return - r.exit_now_return for r in rows], dtype=np.float32)
        return x, y, target

    x_train, y_train, r_train = arrays(train)
    x_valid, y_valid, r_valid = arrays(valid)
    x_hold, y_hold, r_hold = arrays(holdout)
    if len(set(int(x) for x in y_train)) < 2:
        report["status"] = "single_class_training_data"
        return report

    # Use XGBoost's native DMatrix/train API. This deliberately avoids the
    # scikit-learn wrapper so the research runner needs only XGBoost itself.
    params = {
        "max_depth": 3,
        "eta": 0.025,
        "subsample": 0.80,
        "colsample_bytree": 0.80,
        "min_child_weight": 18,
        "lambda": 12.0,
        "alpha": 0.10,
        "tree_method": "hist",
        "nthread": 2,
        "seed": 42,
        "verbosity": 0,
    }
    d_train = xgb.DMatrix(x_train, label=y_train, feature_names=list(FEATURES))
    d_valid = xgb.DMatrix(x_valid, label=y_valid, feature_names=list(FEATURES))
    d_hold = xgb.DMatrix(x_hold, label=y_hold, feature_names=list(FEATURES))
    classifier = xgb.train(
        {**params, "objective": "binary:logistic", "eval_metric": "logloss"},
        d_train,
        num_boost_round=240,
        evals=[(d_valid, "validation")],
        verbose_eval=False,
    )
    regressor = xgb.train(
        {**params, "objective": "reg:squarederror", "eval_metric": "rmse"},
        xgb.DMatrix(x_train, label=r_train, feature_names=list(FEATURES)),
        num_boost_round=240,
        evals=[(xgb.DMatrix(x_valid, label=r_valid, feature_names=list(FEATURES)), "validation")],
        verbose_eval=False,
    )

    valid_prob = classifier.predict(d_valid)
    valid_expected = regressor.predict(d_valid)
    threshold = select_threshold(valid, valid_prob, valid_expected)
    hold_prob = classifier.predict(d_hold)
    hold_expected = regressor.predict(d_hold)

    report["model_config"] = {**params, "num_boost_round": 240}
    report["selected_validation_threshold"] = threshold
    report["validation"] = _metrics(valid, valid_prob, valid_expected, threshold)
    report["validation"]["incremental_regression_mae_pct"] = round(
        float(np.mean(np.abs(valid_expected - (r_valid - np.asarray([r.exit_now_return for r in valid], dtype=np.float32))))) * 100.0, 6
    )
    report["validation"]["incremental_regression_rmse_pct"] = round(
        float(np.sqrt(np.mean((valid_expected - (r_valid - np.asarray([r.exit_now_return for r in valid], dtype=np.float32))) ** 2))) * 100.0, 6
    )
    report["validation"]["probability_calibration_bins"] = _calibration_bins(valid, valid_prob, valid_expected)
    report["holdout"] = _metrics(holdout, hold_prob, hold_expected, threshold)
    report["holdout"]["incremental_regression_mae_pct"] = round(
        float(np.mean(np.abs(hold_expected - (r_hold - np.asarray([r.exit_now_return for r in holdout], dtype=np.float32))))) * 100.0, 6
    )
    report["holdout"]["incremental_regression_rmse_pct"] = round(
        float(np.sqrt(np.mean((hold_expected - (r_hold - np.asarray([r.exit_now_return for r in holdout], dtype=np.float32))) ** 2))) * 100.0, 6
    )
    report["holdout"]["probability_calibration_bins"] = _calibration_bins(holdout, hold_prob, hold_expected)
    report["holdout_classifier_auc"] = round(_auc(y_hold.tolist(), hold_prob.tolist()), 6) if len(set(y_hold.tolist())) > 1 else None
    report["holdout_classifier_brier"] = round(float(np.mean((hold_prob - y_hold) ** 2)), 6)
    report["status"] = "no_validation_edge" if threshold is None else "holdout_evaluated"
    if threshold is not None:
        hold_delta = report["holdout"].get("delta_vs_exit_now_pct_points", 0.0)
        report["research_gate_pass"] = bool(
            report["holdout"]["held_count"] >= 50
            and hold_delta > 0.0
            and (report["holdout_classifier_auc"] or 0.0) > 0.52
        )
    else:
        report["research_gate_pass"] = False
    report["promotion_note"] = (
        "Research challenger only. A holdout pass is not sufficient for live use: it still needs "
        "independent forward-paper shadow evidence, portfolio-level replay, fees/slippage/funding "
        "stress, and a guarded deployment review."
    )
    return report


def _markdown(report: dict) -> str:
    lines = [
        "# XGBoost recovery-exit challenger",
        "",
        f"- Status: **{report.get('status')}**",
        f"- Samples: {json.dumps(report.get('sample_counts', {}), sort_keys=True)}",
        f"- Validation threshold: {report.get('selected_validation_threshold')}",
        f"- 2025 validation diagnostics: {json.dumps(report.get('validation', {}), sort_keys=True)}",
        f"- 2026 holdout: {json.dumps(report.get('holdout', {}), sort_keys=True)}",
        f"- Research gate pass: {report.get('research_gate_pass', False)}",
        "",
        "This is a diagnostic research screen using overlapping synthetic position observations, not a portfolio backtest.",
        "The model was not connected to the live order path. Protective stops remain mandatory; no model can guarantee that every exit is profitable.",
        "A holdout pass still requires independent forward-paper shadow evidence and a portfolio-level execution-cost review.",
        "",
    ]
    if report.get("reason"):
        lines.append(f"Reason: {report['reason']}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", default="bt_cache")
    parser.add_argument("--out", default="results")
    args = parser.parse_args()
    cache, output = Path(args.cache), Path(args.out)
    output.mkdir(parents=True, exist_ok=True)
    instruments = tuple(TimeSeriesMomentum4H().instruments)
    data = {}
    for inst in instruments:
        try:
            data[inst] = D.load(inst, BAR, TRAIN_START - 120 * BAR_MS, cache)
        except Exception as exc:
            print(f"missing {inst} {BAR}: {exc}", flush=True)
            data[inst] = []
    samples = build_samples(data)
    report = train_and_evaluate(samples)
    report["instrument_count"] = len(instruments)
    report["generated_samples"] = len(samples)
    (output / "exit_ml_report.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    (output / "exit_ml_report.md").write_text(_markdown(report) + "\n")
    print(json.dumps({
        "status": report.get("status"),
        "samples": report.get("sample_counts"),
        "threshold": report.get("selected_validation_threshold"),
        "holdout": report.get("holdout"),
        "research_gate_pass": report.get("research_gate_pass", False),
        "live_trading_enabled": False,
    }, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
