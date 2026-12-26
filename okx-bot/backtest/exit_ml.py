"""Leakage-aware, cost-aware XGBoost challenger for autonomous 4H position exits.

The classifier predicts whether continuing to hold a losing position beats exiting now
by a minimum net edge. Separate mean and 20th-percentile return models must agree.
Research-only: this module never imports an account client or submits orders.
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from backtest import data as D
from marketdata import Candle
from strategies.base import adx, atr
from strategies.momentum import TimeSeriesMomentum4H

BAR = "4H"
BAR_MS = 14_400_000
DAY_MS = 86_400_000
HORIZON = 12
AGES = (3, 6, 12, 24)
SAMPLE_STRIDE = 3
MAX_SAMPLE_AGE = max(AGES)
ROUND_TRIP_COST = 0.0014
PROFIT_BUFFER = 0.0030
STOP_ATR = 2.5
FUNDING_PER_8H = 0.0001
MIN_EXPECTED_EDGE = 0.0015
MIN_LOWER_TAIL_EDGE = 0.0003
TRAIN_START = 1_640_995_200_000
CALIBRATION_START = 1_704_067_200_000  # 2024-01-01 UTC
POLICY_START = 1_735_689_600_000       # 2025-01-01 UTC
HOLDOUT_START = 1_767_225_600_000      # 2026-01-01 UTC
HOLDOUT_END = 1_798_761_600_000        # 2027-01-01 UTC
MIN_TRAIN, MIN_CALIBRATION, MIN_POLICY, MIN_HOLDOUT = 200, 100, 100, 100
# Extra large perps used only to learn from (the ten traded ones gave 112 training samples of the 200 required).
# Chosen as long-listed, liquid names before looking at any model result; the bot does not trade them because of this.
TRAINING_ONLY = tuple(f"{c}-USDT-SWAP" for c in
                      ("DOT", "UNI", "ATOM", "NEAR", "FIL", "ETC", "BCH", "APT", "ARB", "OP", "TRX", "SUI", "XLM", "AAVE"))

MIN_REGRESSION_SKILL = 0.01
REGRESSION_CANDIDATES = (
    {"name": "shallow_low_shrinkage", "max_depth": 2, "min_child_weight": 5,
     "lambda": 5.0, "alpha": 0.05, "gamma": 0.0},
    {"name": "shallow_balanced", "max_depth": 2, "min_child_weight": 8,
     "lambda": 10.0, "alpha": 0.10, "gamma": 0.01},
    {"name": "moderate_depth", "max_depth": 3, "min_child_weight": 10,
     "lambda": 15.0, "alpha": 0.20, "gamma": 0.05},
)

FEATURES = (
    "side", "age_bars", "loss_pct", "loss_r", "roc_3", "roc_6", "roc_12", "roc_24",
    "ema_8_gap", "ema_21_gap", "ema_55_gap", "atr_pct", "atr_expansion", "adx_14",
    "volume_z20", "range_atr", "close_location", "pullback_pct", "stop_gap_r",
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
    entry_ts: int = 0

    @property
    def incremental_return(self) -> float:
        return self.wait_return - self.exit_now_return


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


def _funding_cost(age_bars: int) -> float:
    """Conservative one-sided funding reserve, not a forecast of actual signed OKX funding."""
    return max(0, int(age_bars)) * BAR_MS / (8 * 3_600_000) * FUNDING_PER_8H


def _barrier_return(entry: float, side: int, stop_distance: float,
                    future: list[Candle], age_bars: int = 0) -> float:
    """Net return at target, stop or horizon; adverse stop gaps and stop-first same-bar resolution."""
    if entry <= 0 or side not in (-1, 1) or stop_distance <= 0 or not future:
        raise ValueError("invalid barrier simulation inputs")
    stop = entry - side * stop_distance
    target = entry + side * entry * (ROUND_TRIP_COST + PROFIT_BUFFER)
    for n, candle in enumerate(future, start=1):
        stop_hit = candle.l <= stop if side > 0 else candle.h >= stop
        target_hit = candle.h >= target if side > 0 else candle.l <= target
        funding = _funding_cost(age_bars + n)
        if stop_hit:
            fill = min(stop, candle.o) if side > 0 else max(stop, candle.o)
            return side * (fill / entry - 1.0) - ROUND_TRIP_COST - funding
        if target_hit:
            fill = max(target, candle.o) if side > 0 else min(target, candle.o)
            return side * (fill / entry - 1.0) - ROUND_TRIP_COST - funding
    return side * (future[-1].c / entry - 1.0) - ROUND_TRIP_COST - _funding_cost(age_bars + len(future))


def _features(history: list[Candle], entry_idx: int, side: int, age: int,
              entry: float, stop_distance: float) -> tuple[float, ...]:
    """Point-in-time features; history must end at the decision candle."""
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
    close_location = side * ((close - float(current.l)) / candle_range * 2.0 - 1.0) if candle_range > 0 else 0.0
    since_entry = history[max(0, entry_idx):]
    if side > 0:
        pullback = max(0.0, (max(float(c.c) for c in since_entry) - close) / entry * 100.0)
    else:
        pullback = max(0.0, (close - min(float(c.c) for c in since_entry)) / entry * 100.0)
    stop_gap = max(0.0, side * (close - (entry - side * stop_distance)) / stop_distance)
    values = (
        float(side), float(age), max(0.0, -oriented_return) * 100.0,
        oriented_return / stop_fraction if stop_fraction > 0 else 0.0,
        _roc(closes, 3, side), _roc(closes, 6, side), _roc(closes, 12, side), _roc(closes, 24, side),
        side * (close / _ema(closes[-40:], 8) - 1.0) * 100.0,
        side * (close / _ema(closes[-80:], 21) - 1.0) * 100.0,
        side * (close / _ema(closes[-121:], 55) - 1.0) * 100.0,
        current_atr / close * 100.0 if close > 0 else 0.0,
        current_atr / slow_atr if slow_atr > 0 else 1.0,
        float(current_adx or 0.0), max(-8.0, min(8.0, volume_z)),
        candle_range / current_atr if current_atr > 0 else 0.0,
        close_location, pullback, stop_gap,
    )
    return tuple(float(x) if math.isfinite(float(x)) else 0.0 for x in values)


def _barrier_touched(candles: list[Candle], start: int, end: int,
                     side: int, stop: float, target: float) -> bool:
    """Reject positions whose protective stop or recovery target had already triggered."""
    for candle in candles[start:end + 1]:
        if (candle.l <= stop if side > 0 else candle.h >= stop):
            return True
        if (candle.h >= target if side > 0 else candle.l <= target):
            return True
    return False


def build_samples(data: dict[str, list[Candle]], btc_daily: list[Candle] | None = None) -> list[Sample]:
    """Build position-aware recovery samples from the *actual* live 4H entry rule.

    Only completed 4H momentum state flips (30/90 ROC, EMA100, ADX>=20) create a
    hypothetical entry. The fill is next-open, the live BTC daily-direction filter
    is replayed point-in-time, and repeated ages belong to one (instrument, entry_ts)
    group. A new position on the same instrument is not opened until the previous
    strategy exit or protective stop would have closed it.
    """
    from regime import bias_allows, classify_market

    samples: list[Sample] = []
    strategy = TimeSeriesMomentum4H()
    btc_close_times = [int(c.ts) + DAY_MS for c in (btc_daily or [])]
    btc_state_cache: dict[int, object] = {}

    for inst, candles in sorted(data.items()):
        if len(candles) < 180:
            continue
        next_allowed_signal_idx = -1
        for signal_idx in range(103, len(candles) - MAX_SAMPLE_AGE - HORIZON - 2):
            if signal_idx <= next_allowed_signal_idx:
                continue
            signal_history = candles[max(0, signal_idx - 299):signal_idx + 1]
            signal = strategy.signal_from(inst, signal_history)
            if signal is None:
                continue

            entry_idx = signal_idx + 1
            entry = float(candles[entry_idx].o)
            side = 1 if signal.side == "long" else -1
            stop = float(signal.stop)
            stop_distance = side * (entry - stop)
            if entry <= 0 or stop_distance <= 0 or not math.isfinite(stop_distance):
                continue

            entry_ts = int(candles[entry_idx].ts)
            exit_idx = None
            # Replicate the current strategy exit and hard stop so the training set
            # contains only decision points at which the live-style position is open.
            for check_idx in range(entry_idx, len(candles)):
                candle = candles[check_idx]
                stop_hit = candle.l <= stop if side > 0 else candle.h >= stop
                if stop_hit:
                    exit_idx = check_idx
                    break
                live_history = candles[max(0, check_idx - 299):check_idx + 1]
                should_exit, _ = strategy.exit_for(
                    signal.side, entry_ts, entry, live_history,
                )
                if should_exit:
                    exit_idx = check_idx
                    break

            # The BTC regime gate is evaluated once at the entry signal close, exactly
            # as it is in the live engine. It is not re-applied to later management samples.
            if btc_daily is not None:
                signal_decision_ts = int(candles[signal_idx].ts + BAR_MS)
                btc_idx = bisect.bisect_right(btc_close_times, signal_decision_ts) - 1
                if btc_idx < 0:
                    continue
                btc_rows = btc_daily[max(0, btc_idx - 299):btc_idx + 1]
                btc_state = classify_market(btc_rows)
                if btc_state.name == "unknown" or not bias_allows(
                    strategy, signal.side, btc_state.btc_bias
                ):
                    continue

            for age in AGES:
                decision_idx = entry_idx + age - 1
                if decision_idx >= len(candles) - HORIZON:
                    continue
                if exit_idx is not None and decision_idx >= exit_idx:
                    continue

                decision_ts = int(candles[decision_idx].ts + BAR_MS)
                if decision_ts < TRAIN_START or decision_ts >= HOLDOUT_END:
                    continue

                target = entry + side * entry * (ROUND_TRIP_COST + PROFIT_BUFFER)
                if _barrier_touched(candles, entry_idx, decision_idx, side, stop, target):
                    continue
                current_price = float(candles[decision_idx].c)
                if current_price <= 0:
                    continue
                exit_now = side * (current_price / entry - 1.0) - ROUND_TRIP_COST - _funding_cost(age)
                if exit_now >= 0:
                    continue

                future = candles[decision_idx + 1:decision_idx + HORIZON + 1]
                if len(future) != HORIZON:
                    continue
                history_start = max(0, decision_idx - 120)
                history = candles[history_start:decision_idx + 1]
                feature_entry_idx = max(0, entry_idx - history_start)
                feature_row = _features(history, feature_entry_idx, side, age, entry, stop_distance)
                wait_return = _barrier_return(entry, side, stop_distance, future, age_bars=age)
                incremental = wait_return - exit_now
                samples.append(Sample(
                    ts=decision_ts, inst=inst, age=age, features=feature_row,
                    label=int(incremental >= MIN_EXPECTED_EDGE),
                    wait_return=wait_return, exit_now_return=exit_now, entry_ts=entry_ts,
                ))

            # Keep the synthetic book single-position-per-instrument. If the strategy
            # did not exit during the sampled ages, the data horizon is the conservative
            # next re-entry boundary.
            next_allowed_signal_idx = (exit_idx if exit_idx is not None else len(candles))

    return sorted(samples, key=lambda item: (item.ts, item.inst, item.entry_ts))


def split_samples(samples: list[Sample]) -> dict[str, list[Sample]]:
    """Chronological position-group split with a full max-age + outcome-horizon purge."""
    span_ms = (MAX_SAMPLE_AGE + HORIZON) * BAR_MS

    def window(start: int, end: int) -> list[Sample]:
        return [
            row for row in samples
            if int(start) <= int(row.entry_ts) and int(row.entry_ts) + span_ms < int(end)
            and int(row.ts) + HORIZON * BAR_MS < int(end)
        ]

    return {
        "train": window(TRAIN_START, CALIBRATION_START),
        "calibration": window(CALIBRATION_START, POLICY_START),
        "policy_selection": window(POLICY_START, HOLDOUT_START),
        "holdout": window(HOLDOUT_START, HOLDOUT_END),
    }

    """One decision-age per asset/time slice; entry is the next bar open, not a hindsight close."""
    samples: list[Sample] = []
    for inst, candles in sorted(data.items()):
        if len(candles) < 180:
            continue
        for decision_idx in range(125, len(candles) - HORIZON, SAMPLE_STRIDE):
            decision_ts = int(candles[decision_idx].ts + BAR_MS)
            if decision_ts < TRAIN_START or decision_ts >= HOLDOUT_END:
                continue
            age = AGES[(decision_idx // SAMPLE_STRIDE) % len(AGES)]
            signal_idx = decision_idx - age
            entry_idx = signal_idx + 1
            if entry_idx > decision_idx:
                continue
            signal_history = candles[max(0, signal_idx - 120):signal_idx + 1]
            side = _trend_side(signal_history)
            if side == 0:
                continue
            entry = float(candles[entry_idx].o)
            entry_atr = atr(signal_history, 14)
            current_price = float(candles[decision_idx].c)
            if entry <= 0 or entry_atr <= 0 or current_price <= 0:
                continue
            stop_distance = STOP_ATR * entry_atr
            stop = entry - side * stop_distance
            target = entry + side * entry * (ROUND_TRIP_COST + PROFIT_BUFFER)
            if _barrier_touched(candles, entry_idx, decision_idx, side, stop, target):
                continue
            exit_now = side * (current_price / entry - 1.0) - ROUND_TRIP_COST - _funding_cost(age)
            if exit_now >= 0:
                continue
            future = candles[decision_idx + 1:decision_idx + HORIZON + 1]
            if len(future) != HORIZON:
                continue
            history_start = max(0, decision_idx - 120)
            history = candles[history_start:decision_idx + 1]
            feature_entry_idx = max(0, entry_idx - history_start)
            feature_row = _features(history, feature_entry_idx, side, age, entry, stop_distance)
            wait_return = _barrier_return(entry, side, stop_distance, future, age_bars=age)
            incremental = wait_return - exit_now
            samples.append(Sample(
                ts=decision_ts, inst=inst, age=age, features=feature_row,
                label=int(incremental >= MIN_EXPECTED_EDGE),
                wait_return=wait_return, exit_now_return=exit_now,
                entry_ts=int(candles[entry_idx].ts),
            ))
    return sorted(samples, key=lambda item: (item.ts, item.inst, item.entry_ts))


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
        rank_sum += ((i + 1) + j) / 2.0 * sum(int(label) for _, label in ordered[i:j])
        i = j
    return (rank_sum - positives * (positives + 1) / 2.0) / (positives * negatives)



def _weighted_auc(labels, scores, weights) -> float | None:
    """Weighted Mann-Whitney AUC; repeated position ages receive their group weights."""
    if not (len(labels) == len(scores) == len(weights)) or not labels:
        return None
    pairs = sorted(
        (float(score), int(label), float(weight))
        for score, label, weight in zip(scores, labels, weights)
        if float(weight) > 0
    )
    total_pos = sum(weight for _, label, weight in pairs if label == 1)
    total_neg = sum(weight for _, label, weight in pairs if label == 0)
    if total_pos <= 0 or total_neg <= 0:
        return None
    negative_before = 0.0
    wins = 0.0
    i = 0
    while i < len(pairs):
        j = i + 1
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        bucket_pos = sum(weight for _, label, weight in pairs[i:j] if label == 1)
        bucket_neg = sum(weight for _, label, weight in pairs[i:j] if label == 0)
        wins += bucket_pos * (negative_before + 0.5 * bucket_neg)
        negative_before += bucket_neg
        i = j
    return wins / (total_pos * total_neg)


def _sigmoid(value):
    import numpy as np
    return 1.0 / (1.0 + np.exp(-np.clip(np.asarray(value, dtype=np.float64), -35.0, 35.0)))


def _fit_platt(logits, labels, weights) -> tuple[float, float, str]:
    """Fit a two-parameter Platt scaler without adding numerical dependencies to the live bot."""
    z = [float(v) for v in logits]
    y = [float(v) for v in labels]
    w = [float(v) for v in weights]
    if len(z) < MIN_CALIBRATION or len(set(int(v) for v in y)) < 2 or not (len(z) == len(y) == len(w)):
        return 0.0, 0.0, "insufficient_calibration_classes"
    slope, intercept, regularizer = 1.0, 0.0, 1e-4
    for _ in range(100):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for value, target, weight in zip(z, y, w):
            raw = max(-35.0, min(35.0, slope * value + intercept))
            probability = 1.0 / (1.0 + math.exp(-raw))
            residual = weight * (probability - target)
            curvature = weight * probability * (1.0 - probability)
            g0 += residual * value
            g1 += residual
            h00 += curvature * value * value
            h01 += curvature * value
            h11 += curvature
        g0 += regularizer * slope
        g1 += regularizer * intercept
        h00 += regularizer
        h11 += regularizer
        determinant = h00 * h11 - h01 * h01
        if not math.isfinite(determinant) or abs(determinant) < 1e-12:
            return 0.0, 0.0, "singular_calibration"
        step0 = (h11 * g0 - h01 * g1) / determinant
        step1 = (-h01 * g0 + h00 * g1) / determinant
        slope -= step0
        intercept -= step1
        if math.hypot(step0, step1) < 1e-8:
            break
    if not math.isfinite(slope + intercept) or slope <= 0.05:
        return slope, intercept, "weak_or_inverted_calibration"
    return slope, intercept, "ok"


def _time_balanced_weights(rows: list[Sample]) -> list[float]:
    """Equal total weight per originating position; repeated decision ages are not new trades."""
    counts = Counter((row.inst, row.entry_ts) for row in rows)
    raw = [1.0 / counts[(row.inst, row.entry_ts)] for row in rows]
    total = sum(raw)
    if total > 0:
        scale = len(counts) / total
        raw = [value * scale for value in raw]
    return raw


def _weighted_mean(values, weights) -> float:
    if not values or len(values) != len(weights):
        raise ValueError("weighted mean requires matching non-empty arrays")
    total = sum(float(w) for w in weights)
    if total <= 0:
        raise ValueError("weighted mean requires positive total weight")
    return sum(float(x) * float(w) for x, w in zip(values, weights)) / total


def _weighted_quantile(values, weights, quantile: float) -> float:
    if not values or len(values) != len(weights) or not 0.0 <= float(quantile) <= 1.0:
        raise ValueError("weighted quantile requires matching arrays and quantile in [0, 1]")
    pairs = sorted((float(x), float(w)) for x, w in zip(values, weights) if float(w) > 0)
    total = sum(weight for _, weight in pairs)
    if total <= 0:
        raise ValueError("weighted quantile requires positive total weight")
    target = float(quantile) * total
    accumulated = 0.0
    for value, weight in pairs:
        accumulated += weight
        if accumulated >= target:
            return value
    return pairs[-1][0]


def _weighted_mae(actual, predicted, weights) -> float:
    if not actual or not (len(actual) == len(predicted) == len(weights)):
        raise ValueError("weighted MAE requires matching non-empty arrays")
    total = sum(float(w) for w in weights)
    if total <= 0:
        raise ValueError("weighted MAE requires positive total weight")
    return sum(float(w) * abs(float(y) - float(p))
               for y, p, w in zip(actual, predicted, weights)) / total


def _weighted_pinball(actual, predicted, weights, alpha: float) -> float:
    if not actual or not (len(actual) == len(predicted) == len(weights)) or not 0 < alpha < 1:
        raise ValueError("weighted pinball loss requires matching arrays and alpha in (0, 1)")
    total = sum(float(w) for w in weights)
    if total <= 0:
        raise ValueError("weighted pinball loss requires positive total weight")
    losses = []
    for y, p, w in zip(actual, predicted, weights):
        error = float(y) - float(p)
        loss = alpha * error if error >= 0 else (alpha - 1.0) * error
        losses.append(float(w) * loss)
    return sum(losses) / total


def _regression_calibration_pass(mean_skill: float, q20_skill: float,
                                 mean_std: float, q20_std: float) -> bool:
    """Fail closed if either return regressor collapses or cannot beat its constant baseline."""
    return (
        all(math.isfinite(float(value)) for value in (mean_skill, q20_skill, mean_std, q20_std))
        and mean_skill >= MIN_REGRESSION_SKILL
        and q20_skill >= MIN_REGRESSION_SKILL
        and mean_std > 1e-5
        and q20_std > 1e-5
    )


def _daily_series(rows: list[Sample], values) -> list[float]:
    """Daily cross-sectional series with equal influence per source position.

    Samples at ages 3/6/12/24 from the same entry are repeated measures, not four
    independent positions. Position-balanced weights prevent repeatedly sampled
    positions from dominating the daily HAC confidence interval.
    """
    if len(rows) != len(values):
        raise ValueError("daily series requires matching rows and values")
    weights = _time_balanced_weights(rows)
    grouped_num: dict[int, float] = defaultdict(float)
    grouped_den: dict[int, float] = defaultdict(float)
    for row, value, weight in zip(rows, values, weights):
        day = int(row.ts) // DAY_MS
        grouped_num[day] += float(value) * float(weight)
        grouped_den[day] += float(weight)
    return [grouped_num[day] / grouped_den[day] for day in sorted(grouped_num) if grouped_den[day] > 0]


def _hac_summary(values: list[float], max_lag: int = 7) -> dict:
    """Newey-West HAC uncertainty over daily cross-sectional portfolio deltas."""
    x = [float(value) for value in values]
    n = len(x)
    if n < 2:
        mean = sum(x) / n if n else 0.0
        return {"days": n, "mean": mean, "se": None, "lcb95": None, "t_stat": None}
    mean = sum(x) / n
    centered = [value - mean for value in x]
    lag_limit = min(max_lag, n - 1)
    variance = sum(value * value for value in centered) / n
    for lag in range(1, lag_limit + 1):
        covariance = sum(centered[i] * centered[i - lag] for i in range(lag, n)) / n
        variance += 2.0 * (1.0 - lag / (lag_limit + 1.0)) * covariance
    se = math.sqrt(max(0.0, variance) / n)
    return {
        "days": n, "mean": mean, "se": se, "lcb95": mean - 1.96 * se,
        "t_stat": mean / se if se > 0 else (float("inf") if mean > 0 else 0.0),
    }




def _classifier_policy_returns(rows: list[Sample], probabilities, threshold: float):
    """Probability-only alternative: hold only when calibrated P(wait beats exit) clears threshold."""
    decisions = []
    for row, probability in zip(rows, probabilities):
        hold = float(probability) >= float(threshold)
        decisions.append((row.wait_return if hold else row.exit_now_return, hold))
    return decisions


def _classifier_metrics(rows: list[Sample], probabilities, threshold: float | None = None) -> dict:
    if not rows:
        return {"samples": 0}
    if len(rows) != len(probabilities):
        raise ValueError("classifier metrics require matching samples and predictions")
    probs = [max(1e-7, min(1.0 - 1e-7, float(p))) for p in probabilities]
    baseline_policy = [(row.exit_now_return, False) for row in rows]
    policy = baseline_policy if threshold is None else _classifier_policy_returns(rows, probs, threshold)
    deltas = [value - row.exit_now_return for row, (value, _) in zip(rows, policy)]
    daily = _hac_summary(_daily_series(rows, deltas))
    labels = [int(row.label) for row in rows]
    weights = _time_balanced_weights(rows)
    weight_total = sum(weights)
    prevalence = sum(weight * label for weight, label in zip(weights, labels)) / weight_total
    brier = sum(weight * (p - y) ** 2 for p, y, weight in zip(probs, labels, weights)) / weight_total
    baseline_brier = prevalence * (1.0 - prevalence)
    auc = _weighted_auc(labels, probs, weights)
    held_positions = len({
        (row.inst, row.entry_ts)
        for row, (_, held) in zip(rows, policy) if held
    })
    return {
        "samples": len(rows),
        "held_count": sum(1 for _, held in policy if held),
        "held_position_count": held_positions,
        "hold_rate_pct": round(100.0 * sum(1 for _, held in policy if held) / len(rows), 4),
        "active_days": daily["days"],
        "daily_incremental_return_pct": round(float(daily["mean"]) * 100.0, 6),
        "daily_incremental_lcb95_pct": round(float(daily["lcb95"]) * 100.0, 6) if daily["lcb95"] is not None else None,
        "daily_incremental_t_stat": round(float(daily["t_stat"]), 4) if daily["t_stat"] is not None and math.isfinite(daily["t_stat"]) else None,
        "wait_better_auc": round(auc, 6) if auc is not None else None,
        "wait_better_brier": round(brier, 6),
        "brier_skill_vs_prevalence": round(1.0 - brier / baseline_brier, 6) if baseline_brier > 1e-12 else None,
    }


def select_classifier_threshold(rows: list[Sample], probabilities) -> float | None:
    """Choose a single probability-only threshold on 2025; require positive HAC evidence."""
    if len(rows) < MIN_POLICY:
        return None
    candidates = []
    for threshold in (0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90):
        metrics = _classifier_metrics(rows, probabilities, threshold)
        if metrics["held_position_count"] < 30 or metrics["active_days"] < 20:
            continue
        if metrics["daily_incremental_return_pct"] < MIN_EXPECTED_EDGE * 100.0:
            continue
        if metrics["daily_incremental_lcb95_pct"] is None or metrics["daily_incremental_lcb95_pct"] <= 0:
            continue
        candidates.append((
            metrics["daily_incremental_lcb95_pct"],
            metrics["daily_incremental_return_pct"],
            threshold,
        ))
    return max(candidates)[2] if candidates else None

def _policy_returns(rows: list[Sample], probabilities, expected, lower_quantile, threshold: float):
    decisions = []
    for row, probability, estimate, q20 in zip(rows, probabilities, expected, lower_quantile):
        hold = (
            float(probability) >= threshold
            and float(estimate) >= MIN_EXPECTED_EDGE
            and float(q20) >= MIN_LOWER_TAIL_EDGE
        )
        decisions.append((row.wait_return if hold else row.exit_now_return, hold))
    return decisions


def _calibration_bins(rows: list[Sample], probabilities, expected, lower_quantile) -> list[dict]:
    buckets = []
    bands = ((0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.000001))
    for lower, upper in bands:
        selected = [
            (row, float(p), float(mean), float(q))
            for row, p, mean, q in zip(rows, probabilities, expected, lower_quantile)
            if lower <= float(p) < upper
        ]
        if not selected:
            continue
        actual = [row.incremental_return for row, _, _, _ in selected]
        buckets.append({
            "probability_band": f"{lower:.1f}-{min(upper, 1.0):.1f}",
            "samples": len(selected),
            "mean_predicted_wait_better_pct": round(statistics.fmean(p for _, p, _, _ in selected) * 100, 4),
            "actual_wait_better_rate_pct": round(statistics.fmean(row.label for row, _, _, _ in selected) * 100, 4),
            "mean_predicted_incremental_pct": round(statistics.fmean(m for _, _, m, _ in selected) * 100, 6),
            "mean_predicted_q20_incremental_pct": round(statistics.fmean(q for _, _, _, q in selected) * 100, 6),
            "mean_realized_incremental_pct": round(statistics.fmean(actual) * 100, 6),
            "positive_incremental_rate_pct": round(statistics.fmean(v > 0 for v in actual) * 100, 4),
        })
    return buckets


def _metrics(rows: list[Sample], probabilities, expected, lower_quantile, threshold: float | None = None) -> dict:
    if not rows:
        return {"samples": 0}
    policy = (
        [(row.exit_now_return, False) for row in rows]
        if threshold is None else _policy_returns(rows, probabilities, expected, lower_quantile, threshold)
    )
    policy_returns = [value for value, _ in policy]
    baseline = [row.exit_now_return for row in rows]
    deltas = [value - row.exit_now_return for row, (value, _) in zip(rows, policy)]
    daily_policy = _daily_series(rows, policy_returns)
    daily_baseline = _daily_series(rows, baseline)
    delta_stats = _hac_summary(_daily_series(rows, deltas))
    labels = [row.label for row in rows]
    probs = [max(1e-7, min(1.0 - 1e-7, float(p))) for p in probabilities]
    sample_weights = _time_balanced_weights(rows)
    weight_total = sum(sample_weights)
    brier = sum(weight * (p - y) ** 2 for p, y, weight in zip(probs, labels, sample_weights)) / weight_total
    weighted_auc = _weighted_auc(labels, probs, sample_weights)
    gains = sum(v for v in policy_returns if v > 0)
    losses = -sum(v for v in policy_returns if v < 0)
    held = sum(1 for _, hold in policy if hold)
    held_positions = len({
        (row.inst, row.entry_ts)
        for row, (_, hold) in zip(rows, policy) if hold
    })
    return {
        "samples": len(rows), "held_count": held, "held_position_count": held_positions,
        "hold_rate_pct": round(100 * held / len(rows), 4),
        "active_days": delta_stats["days"],
        "daily_policy_return_pct": round(statistics.fmean(daily_policy) * 100, 6),
        "daily_exit_now_return_pct": round(statistics.fmean(daily_baseline) * 100, 6),
        "daily_incremental_return_pct": round(delta_stats["mean"] * 100, 6),
        "daily_incremental_lcb95_pct": round(delta_stats["lcb95"] * 100, 6) if delta_stats["lcb95"] is not None else None,
        "daily_incremental_t_stat": round(delta_stats["t_stat"], 4) if delta_stats["t_stat"] is not None and math.isfinite(delta_stats["t_stat"]) else None,
        "mean_policy_sample_return_pct": round(statistics.fmean(policy_returns) * 100, 6),
        "mean_exit_now_sample_return_pct": round(statistics.fmean(baseline) * 100, 6),
        "always_wait_mean_return_pct": round(statistics.fmean(row.wait_return for row in rows) * 100, 6),
        "profit_factor_diagnostic": round(gains / losses, 6) if losses > 0 else ("inf" if gains > 0 else None),
        "win_rate_pct": round(sum(v > 0 for v in policy_returns) * 100 / len(policy_returns), 4),
        "wait_better_auc": round(weighted_auc, 6) if weighted_auc is not None else None,
        "wait_better_brier": round(brier, 6),
        "probability_calibration_bins": _calibration_bins(rows, probabilities, expected, lower_quantile),
    }


def select_threshold(rows: list[Sample], probabilities, expected, lower_quantile) -> float | None:
    """Choose once on 2025 and require a positive HAC lower confidence bound."""
    if len(rows) < MIN_POLICY:
        return None
    candidates = []
    for threshold in (0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90):
        decisions = _policy_returns(rows, probabilities, expected, lower_quantile, threshold)
        held_positions = len({
            (row.inst, row.entry_ts)
            for row, (_, keep) in zip(rows, decisions) if keep
        })
        if held_positions < 30:
            continue
        deltas = [value - row.exit_now_return for row, (value, _) in zip(rows, decisions)]
        summary = _hac_summary(_daily_series(rows, deltas))
        if summary["days"] < 20:
            continue
        if summary["mean"] >= MIN_EXPECTED_EDGE and summary["lcb95"] is not None and summary["lcb95"] > 0:
            candidates.append((summary["lcb95"], summary["mean"], threshold))
    return max(candidates)[2] if candidates else None


def train_and_evaluate(samples: list[Sample], output_dir: Path | None = None) -> dict:
    """2022-23 train, 2024 calibration, 2025 policy selection, 2026 frozen holdout."""
    partitions = split_samples(samples)
    train = partitions["train"]
    calibration = partitions["calibration"]
    policy_rows = partitions["policy_selection"]
    holdout = partitions["holdout"]
    report = {
        "schema_version": 2,
        "model": "XGBoost wait-vs-exit classifier + mean-return and q20 incremental-return models",
        "bar": BAR, "horizon_bars": HORIZON, "horizon_hours": HORIZON * 4, "features": list(FEATURES),
        "train_period": "2022-01-01 through 2023-12-31",
        "calibration_period": "2024-01-01 through 2024-12-31",
        "policy_selection_period": "2025-01-01 through 2025-12-31",
        "untouched_holdout_period": "2026-01-01 through 2026-12-31",
        "sample_counts": {"train": len(train), "calibration": len(calibration),
                          "policy_selection": len(policy_rows), "holdout": len(holdout)},
        "execution_model": {"entry": "next 4H candle open after completed signal",
                            "round_trip_cost_fraction": ROUND_TRIP_COST,
                            "net_profit_target_above_entry_fraction": PROFIT_BUFFER,
                            "protective_stop_atr_multiple": STOP_ATR,
                            "conservative_funding_proxy_per_8h": FUNDING_PER_8H,
                            "same_bar_target_and_stop": "stop first", "stop_gap": "adverse open-through fill"},
        "sampling": {
            "entry_rule": "live TimeSeriesMomentum4H state flip: ROC30/ROC90, EMA100, ADX>=20",
            "btc_daily_direction_filter": "required at entry signal time by build_samples; missing BTC daily history yields no eligible samples",
            "decision_ages_bars": list(AGES),
            "position_group": "(instrument, entry_ts)",
            "group_weighting": "equal total weight per originating position across all repeated ages",
            "split_purge": "entire position group plus maximum 24-bar age and 12-bar outcome horizon must finish before the next partition",
            "evaluation": "daily cross-sectional mean and Newey-West HAC uncertainty",
        },
        "live_trading_enabled": False, "status": "insufficient_data", "model_exported": False,
        "classifier_only_research_gate_pass": False, "classifier_only_model_exported": False,
    }
    requirements = {
        "train": (len(train), MIN_TRAIN), "calibration": (len(calibration), MIN_CALIBRATION),
        "policy_selection": (len(policy_rows), MIN_POLICY), "holdout": (len(holdout), MIN_HOLDOUT),
    }
    missing = [f"{name}={count}<{minimum}" for name, (count, minimum) in requirements.items() if count < minimum]
    if missing:
        report["reason"] = "Insufficient separated samples: " + ", ".join(missing)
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
        delta = np.asarray([r.incremental_return for r in rows], dtype=np.float32)
        return x, y, delta

    x_train, y_train, delta_train = arrays(train)
    x_cal, y_cal, delta_cal = arrays(calibration)
    x_policy, y_policy, delta_policy = arrays(policy_rows)
    x_hold, y_hold, delta_hold = arrays(holdout)
    if len(set(int(x) for x in y_train)) < 2 or len(set(int(x) for x in y_cal)) < 2:
        report["status"] = "single_class_train_or_calibration"
        return report

    train_w, cal_w = _time_balanced_weights(train), _time_balanced_weights(calibration)
    classifier_params = {"max_depth": 2, "eta": 0.02, "subsample": 0.85, "colsample_bytree": 0.90,
                         "min_child_weight": 25, "lambda": 20.0, "alpha": 0.50, "gamma": 0.05,
                         "tree_method": "hist", "nthread": 2, "seed": 42, "verbosity": 0}
    d_train_cls = xgb.DMatrix(x_train, label=y_train, weight=train_w, feature_names=list(FEATURES))
    d_cal_cls = xgb.DMatrix(x_cal, label=y_cal, weight=cal_w, feature_names=list(FEATURES))
    d_policy = xgb.DMatrix(x_policy, label=y_policy, feature_names=list(FEATURES))
    d_hold = xgb.DMatrix(x_hold, label=y_hold, feature_names=list(FEATURES))
    classifier = xgb.train({**classifier_params, "objective": "binary:logistic", "eval_metric": "logloss"},
                           d_train_cls, num_boost_round=160, evals=[(d_cal_cls, "calibration")], verbose_eval=False)

    # The first run found constant mean and q20 predictions. Select regression settings on 2024 only.
    d_train_reg = xgb.DMatrix(x_train, label=delta_train, weight=train_w, feature_names=list(FEATURES))
    d_cal_reg = xgb.DMatrix(x_cal, label=delta_cal, weight=cal_w, feature_names=list(FEATURES))
    baseline_mean = _weighted_quantile(delta_train.tolist(), train_w, 0.50)
    baseline_q20 = _weighted_quantile(delta_train.tolist(), train_w, 0.20)
    baseline_mean_mae = _weighted_mae(delta_cal.tolist(), [baseline_mean] * len(delta_cal), cal_w)
    baseline_q20_pinball = _weighted_pinball(
        delta_cal.tolist(), [baseline_q20] * len(delta_cal), cal_w, 0.20
    )
    mean_candidates, q20_candidates, candidate_reports = [], [], []
    for candidate in REGRESSION_CANDIDATES:
        reg_params = {
            **classifier_params,
            "max_depth": candidate["max_depth"],
            "min_child_weight": candidate["min_child_weight"],
            "lambda": candidate["lambda"],
            "alpha": candidate["alpha"],
            "gamma": candidate["gamma"],
        }
        candidate_mean = xgb.train(
            {**reg_params, "objective": "reg:squarederror", "eval_metric": "rmse"},
            d_train_reg, num_boost_round=160, evals=[(d_cal_reg, "calibration")], verbose_eval=False,
        )
        candidate_q20 = xgb.train(
            {**reg_params, "objective": "reg:quantileerror", "quantile_alpha": 0.20, "eval_metric": "mae"},
            d_train_reg, num_boost_round=160, evals=[(d_cal_reg, "calibration")], verbose_eval=False,
        )
        cal_mean = candidate_mean.predict(d_cal_reg)
        cal_q20 = candidate_q20.predict(d_cal_reg)
        mean_mae = _weighted_mae(delta_cal.tolist(), cal_mean.tolist(), cal_w)
        q20_pinball = _weighted_pinball(delta_cal.tolist(), cal_q20.tolist(), cal_w, 0.20)
        mean_candidates.append((mean_mae, candidate_mean, candidate, cal_mean))
        q20_candidates.append((q20_pinball, candidate_q20, candidate, cal_q20))
        candidate_reports.append({
            "name": candidate["name"],
            "mean_mae_pct": round(mean_mae * 100.0, 6),
            "mean_skill_vs_constant_pct": round(
                (1.0 - mean_mae / max(1e-12, baseline_mean_mae)) * 100.0, 4
            ),
            "mean_prediction_std_pct": round(float(np.std(cal_mean)) * 100.0, 6),
            "q20_pinball_loss_pct": round(q20_pinball * 100.0, 6),
            "q20_skill_vs_constant_pct": round(
                (1.0 - q20_pinball / max(1e-12, baseline_q20_pinball)) * 100.0, 4
            ),
            "q20_prediction_std_pct": round(float(np.std(cal_q20)) * 100.0, 6),
        })

    mean_mae, mean_model, mean_config, cal_mean_best = min(mean_candidates, key=lambda item: item[0])
    q20_pinball, q20_model, q20_config, cal_q20_best = min(q20_candidates, key=lambda item: item[0])
    mean_skill = 1.0 - mean_mae / max(1e-12, baseline_mean_mae)
    q20_skill = 1.0 - q20_pinball / max(1e-12, baseline_q20_pinball)
    mean_calibration_std = float(np.std(cal_mean_best))
    q20_calibration_std = float(np.std(cal_q20_best))
    regression_pass = _regression_calibration_pass(
        mean_skill, q20_skill, mean_calibration_std, q20_calibration_std
    )
    report["regression_selection"] = {
        "selection_period": "2024 calibration only",
        "baseline_mean_mae_pct": round(baseline_mean_mae * 100.0, 6),
        "selected_mean_mae_pct": round(mean_mae * 100.0, 6),
        "selected_mean_skill_pct": round(mean_skill * 100.0, 4),
        "selected_mean_prediction_std_pct": round(mean_calibration_std * 100.0, 6),
        "baseline_q20_pinball_pct": round(baseline_q20_pinball * 100.0, 6),
        "selected_q20_pinball_pct": round(q20_pinball * 100.0, 6),
        "selected_q20_skill_pct": round(q20_skill * 100.0, 4),
        "selected_q20_prediction_std_pct": round(q20_calibration_std * 100.0, 6),
        "mean_model_config": mean_config,
        "q20_model_config": q20_config,
        "candidates": candidate_reports,
        "passed": regression_pass,
        "minimum_required_skill_pct": MIN_REGRESSION_SKILL * 100.0,
    }

    cal_margin = classifier.predict(d_cal_cls, output_margin=True)
    platt_a, platt_b, calibration_status = _fit_platt(cal_margin, y_cal, cal_w)
    report["platt"] = {"slope": platt_a, "intercept": platt_b, "fit_period": "2024"}
    if calibration_status != "ok":
        report["status"] = "calibration_failed"
        report["calibration_status"] = calibration_status
        return report

    def predict(matrix):
        probability = _sigmoid(platt_a * classifier.predict(matrix, output_margin=True) + platt_b)
        return probability, mean_model.predict(matrix), q20_model.predict(matrix)

    cal_prob, _, _ = predict(d_cal_cls)
    policy_prob, policy_mean, policy_q20 = predict(d_policy)
    hold_prob, hold_mean, hold_q20 = predict(d_hold)
    classifier_threshold = select_classifier_threshold(policy_rows, policy_prob)
    classifier_policy = _classifier_metrics(policy_rows, policy_prob, classifier_threshold)
    classifier_holdout = _classifier_metrics(holdout, hold_prob, classifier_threshold)
    classifier_only_pass = bool(
        classifier_threshold is not None
        and classifier_holdout.get("held_position_count", 0) >= 30
        and classifier_holdout.get("active_days", 0) >= 20
        and (classifier_holdout.get("daily_incremental_return_pct") or 0.0) >= MIN_EXPECTED_EDGE * 100.0
        and (classifier_holdout.get("daily_incremental_lcb95_pct") or -999.0) > 0.0
        and (classifier_holdout.get("wait_better_auc") or 0.0) >= 0.55
        and (classifier_holdout.get("brier_skill_vs_prevalence") or -999.0) > 0.0
        and (classifier_policy.get("daily_incremental_lcb95_pct") or -999.0) > 0.0
    )
    report["classifier_only"] = {
        "model": "Platt-calibrated XGBoost wait-vs-exit classifier; no return regressors",
        "threshold": classifier_threshold,
        "policy_selection": classifier_policy,
        "holdout": classifier_holdout,
        "research_gate_pass": classifier_only_pass,
        "live_trading_enabled": False,
        "mode": "shadow_only",
    }
    report["classifier_only_research_gate_pass"] = classifier_only_pass
    threshold = select_threshold(policy_rows, policy_prob, policy_mean, policy_q20)
    report["model_config"] = {
        "classifier": {**classifier_params, "num_boost_round": 160},
        "mean_regressor": mean_config,
        "q20_regressor": q20_config,
        "num_boost_round": 160,
        "q20_alpha": 0.20,
    }
    report["selected_policy_threshold"] = threshold
    calibration_weight_total = sum(cal_w)
    calibration_prevalence = sum(weight * label for weight, label in zip(cal_w, y_cal)) / calibration_weight_total
    calibration_brier = sum(weight * (prob - label) ** 2
                             for weight, prob, label in zip(cal_w, cal_prob, y_cal)) / calibration_weight_total
    report["calibration"] = {
        "samples": len(calibration),
        "wait_better_prevalence_pct": round(float(calibration_prevalence) * 100, 4),
        "calibrated_brier": round(float(calibration_brier), 6),
    }
    report["policy_selection"] = _metrics(policy_rows, policy_prob, policy_mean, policy_q20, threshold)
    holdout_weights = _time_balanced_weights(holdout)
    holdout_weight_total = sum(holdout_weights)
    report["holdout"] = _metrics(holdout, hold_prob, hold_mean, hold_q20, threshold)
    holdout_auc = _weighted_auc(y_hold.tolist(), hold_prob.tolist(), holdout_weights)
    report["holdout"]["wait_better_auc"] = round(holdout_auc, 6) if holdout_auc is not None else None
    holdout_mean_mae_diag = _weighted_mae(delta_hold.tolist(), hold_mean.tolist(), holdout_weights)
    holdout_mean_mse_diag = sum(
        weight * float(error) ** 2
        for weight, error in zip(holdout_weights, (hold_mean - delta_hold).tolist())
    ) / holdout_weight_total
    report["holdout"]["mean_model_mae_pct"] = round(holdout_mean_mae_diag * 100, 6)
    report["holdout"]["mean_model_rmse_pct"] = round(math.sqrt(max(0.0, holdout_mean_mse_diag)) * 100, 6)
    q_error = (delta_hold - hold_q20).tolist()
    q20_pinball_diag = _weighted_pinball(
        delta_hold.tolist(), hold_q20.tolist(), holdout_weights, 0.20
    )
    report["holdout"]["q20_pinball_loss"] = round(q20_pinball_diag, 8)
    holdout_mean_baseline_mae = _weighted_mae(
        delta_hold.tolist(), [baseline_mean] * len(delta_hold), holdout_weights
    )
    holdout_q20_baseline_pinball = _weighted_pinball(
        delta_hold.tolist(), [baseline_q20] * len(delta_hold), holdout_weights, 0.20
    )
    holdout_mean_mae = _weighted_mae(delta_hold.tolist(), hold_mean.tolist(), holdout_weights)
    holdout_q20_pinball = _weighted_pinball(delta_hold.tolist(), hold_q20.tolist(), holdout_weights, 0.20)
    report["holdout"]["mean_model_skill_vs_training_constant_pct"] = round(
        (1.0 - holdout_mean_mae / max(1e-12, holdout_mean_baseline_mae)) * 100.0, 4
    )
    report["holdout"]["q20_model_skill_vs_training_constant_pct"] = round(
        (1.0 - holdout_q20_pinball / max(1e-12, holdout_q20_baseline_pinball)) * 100.0, 4
    )
    report["holdout"]["mean_model_prediction_std_pct"] = round(float(np.std(hold_mean)) * 100.0, 6)
    report["holdout"]["q20_model_prediction_std_pct"] = round(float(np.std(hold_q20)) * 100.0, 6)
    holdout_prevalence = sum(
        weight * float(label) for weight, label in zip(holdout_weights, y_hold)
    ) / holdout_weight_total
    holdout_brier = sum(
        weight * (float(prob) - float(label)) ** 2
        for weight, prob, label in zip(holdout_weights, hold_prob, y_hold)
    ) / holdout_weight_total
    report["holdout"]["brier_skill_vs_prevalence"] = round(
        1.0 - holdout_brier / max(1e-12, holdout_prevalence * (1.0 - holdout_prevalence)), 6
    )
    report["status"] = (
        "classifier_only_shadow_candidate" if classifier_only_pass and not regression_pass
        else ("regression_calibration_no_skill" if not regression_pass
              else ("no_policy_edge" if threshold is None else "holdout_evaluated"))
    )
    policy_stats, hold_stats = report["policy_selection"], report["holdout"]
    report["research_gate_pass"] = bool(
        regression_pass
        and threshold is not None and hold_stats.get("held_position_count", 0) >= 30 and hold_stats.get("active_days", 0) >= 20
        and (hold_stats.get("daily_incremental_return_pct") or 0.0) >= MIN_EXPECTED_EDGE * 100
        and (hold_stats.get("daily_incremental_lcb95_pct") or -999.0) > 0.0
        and (hold_stats.get("wait_better_auc") or 0.0) >= 0.55
        and (hold_stats.get("brier_skill_vs_prevalence") or -999.0) > 0.0
        and (hold_stats.get("mean_model_skill_vs_training_constant_pct") or -999.0) > 0.0
        and (hold_stats.get("q20_model_skill_vs_training_constant_pct") or -999.0) > 0.0
        and (policy_stats.get("daily_incremental_lcb95_pct") or -999.0) > 0.0
    )
    if classifier_only_pass and output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        classifier.save_model(str(output_dir / "exit_ml_classifier_only.json"))
        (output_dir / "exit_ml_classifier_only_manifest.json").write_text(json.dumps({
            "schema_version": 1, "features": list(FEATURES), "bar": BAR,
            "horizon_bars": HORIZON, "probability_threshold": classifier_threshold,
            "platt": {"slope": platt_a, "intercept": platt_b},
            "mode": "shadow_only", "live_trading_enabled": False,
            "holdout": classifier_holdout,
        }, indent=2, allow_nan=False) + "\n")
        report["classifier_only_model_exported"] = True
    elif output_dir is not None:
        for name in ("exit_ml_classifier_only.json", "exit_ml_classifier_only_manifest.json"):
            (output_dir / name).unlink(missing_ok=True)

    if report["research_gate_pass"] and output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        classifier.save_model(str(output_dir / "exit_ml_classifier.json"))
        mean_model.save_model(str(output_dir / "exit_ml_mean.json"))
        q20_model.save_model(str(output_dir / "exit_ml_q20.json"))
        (output_dir / "exit_ml_manifest.json").write_text(json.dumps({
            "schema_version": 1, "features": list(FEATURES), "bar": BAR, "horizon_bars": HORIZON,
            "probability_threshold": threshold, "mean_incremental_edge": MIN_EXPECTED_EDGE,
            "lower_quantile_edge": MIN_LOWER_TAIL_EDGE, "q20_alpha": 0.20,
            "platt": {"slope": platt_a, "intercept": platt_b},
            "mode": "shadow_only", "holdout": hold_stats,
        }, indent=2, allow_nan=False) + "\n")
        report["model_exported"] = True
    elif output_dir is not None:
        for name in ("exit_ml_classifier.json", "exit_ml_mean.json", "exit_ml_q20.json", "exit_ml_manifest.json"):
            (output_dir / name).unlink(missing_ok=True)
    report["promotion_note"] = (
        "The probability-only classifier is a separate research challenger and can be exported only for shadow "
        "observation after its own 2025 policy-selection and 2026 untouched-holdout gates pass. The combined "
        "classifier+mean+q20 model still requires both regressors to beat constant baselines. Neither model "
        "is loaded by the live engine. Any future use requires live-market calibration and independent forward-paper "
        "evidence; exchange protective stops, liquidation, ADL and account risk breakers remain authoritative."
    )
    return report


def _markdown(report: dict) -> str:
    lines = [
        "# XGBoost autonomous wait-vs-exit challenger", "",
        f"- Status: **{report.get('status')}**",
        f"- Samples: {json.dumps(report.get('sample_counts', {}), sort_keys=True)}",
        f"- Policy threshold: {report.get('selected_policy_threshold')}",
        f"- Classifier-only threshold: {(report.get('classifier_only') or {}).get('threshold')}",
        f"- Classifier-only research gate: {report.get('classifier_only_research_gate_pass', False)}",
        f"- Classifier-only shadow model exported: {report.get('classifier_only_model_exported', False)}",
        f"- Regression calibration selection: {json.dumps(report.get('regression_selection', {}), sort_keys=True)}",
        f"- 2025 selection: {json.dumps(report.get('policy_selection', {}), sort_keys=True)}",
        f"- 2026 untouched holdout: {json.dumps(report.get('holdout', {}), sort_keys=True)}",
        f"- Classifier-only 2025 selection: {json.dumps((report.get('classifier_only') or {}).get('policy_selection', {}), sort_keys=True)}",
        f"- Classifier-only 2026 untouched holdout: {json.dumps((report.get('classifier_only') or {}).get('holdout', {}), sort_keys=True)}",
        f"- Research gate pass: {report.get('research_gate_pass', False)}",
        f"- Model exported for shadow use: {report.get('model_exported', False)}", "",
        "The classifier predicts whether waiting beats exiting now by the required net edge, not whether a trade ever turns green.",
        "Samples are created only from the live 4H state-flip entry rule, including the entry-time BTC daily-direction filter.",
        "All age observations from one instrument/entry timestamp stay in one chronological split; the maximum decision age plus label horizon is purged at split boundaries.",
        "The probability-only classifier is a separate shadow candidate; the combined model still needs both return regressors to beat constant baselines.",
        "No model output is connected to live orders; protective stops remain mandatory.",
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
    instruments = tuple(TimeSeriesMomentum4H().instruments) + TRAINING_ONLY
    data = {}
    for inst in instruments:
        try:
            data[inst] = D.load(inst, BAR, TRAIN_START - 120 * BAR_MS, cache)
        except Exception as exc:
            print(f"missing {inst} {BAR}: {exc}", flush=True)
            data[inst] = []
    try:
        btc_daily = D.load("BTC-USDT-SWAP", "1D", TRAIN_START - 320 * DAY_MS, cache)
    except Exception as exc:
        print(f"missing BTC daily regime history: {exc}", flush=True)
        btc_daily = []
    samples = build_samples(data, btc_daily)
    report = train_and_evaluate(samples, output)
    report["instrument_count"] = len(instruments)
    report["generated_samples"] = len(samples)
    (output / "exit_ml_report.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    (output / "exit_ml_report.md").write_text(_markdown(report) + "\n")
    print(json.dumps({
        "status": report.get("status"), "samples": report.get("sample_counts"),
        "threshold": report.get("selected_policy_threshold"),
        "policy_incremental_pct": report.get("policy_selection", {}).get("daily_incremental_return_pct"),
        "holdout_incremental_pct": report.get("holdout", {}).get("daily_incremental_return_pct"),
        "research_gate_pass": report.get("research_gate_pass", False),
        "model_exported": report.get("model_exported", False),
        "classifier_only_threshold": (report.get("classifier_only") or {}).get("threshold"),
        "classifier_only_incremental_pct": ((report.get("classifier_only") or {}).get("holdout") or {}).get("daily_incremental_return_pct"),
        "classifier_only_gate_pass": report.get("classifier_only_research_gate_pass", False),
        "classifier_only_model_exported": report.get("classifier_only_model_exported", False),
        "live_trading_enabled": False,
    }, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
