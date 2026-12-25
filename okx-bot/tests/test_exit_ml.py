import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backtest.exit_ml import (
    BAR_MS,
    FEATURES,
    MIN_EXPECTED_EDGE,
    PROFIT_BUFFER,
    ROUND_TRIP_COST,
    STOP_ATR,
    _barrier_return,
    _features,
    _funding_cost,
    _policy_returns,
    _target_touched_before,
    _trend_side,
    select_threshold,
    Sample,
)
from marketdata import Candle


def rising_candles(count=140, start=100.0, step=0.15):
    return [
        Candle(i * BAR_MS, start + i * step, start + i * step + 0.3,
               start + i * step - 0.2, start + i * step, 1000.0 + i)
        for i in range(count)
    ]


class ExitMLFeatureTests(unittest.TestCase):
    def test_features_are_finite_and_match_the_declared_schema(self):
        candles = rising_candles()
        row = _features(candles[:130], 100, 1, 30, candles[100].c, 2.0)
        self.assertEqual(len(row), len(FEATURES))
        self.assertTrue(all(value == value and abs(value) < 1e6 for value in row))

    def test_trend_side_uses_prior_price_history(self):
        self.assertEqual(_trend_side(rising_candles()), 1)
        falling = [
            Candle(i * BAR_MS, 200 - i * 0.2, 200 - i * 0.2 + 0.1,
                   200 - i * 0.2 - 0.3, 200 - i * 0.2, 1000.0)
            for i in range(140)
        ]
        self.assertEqual(_trend_side(falling), -1)


class TripleBarrierTests(unittest.TestCase):
    def test_target_before_stop_books_a_net_positive_result(self):
        future = [Candle(BAR_MS, 100.0, 102.0, 99.5, 101.8, 1000.0)]
        result = _barrier_return(100.0, 1, 2.0, future)
        self.assertGreater(result, 0.0)
        self.assertAlmostEqual(result, PROFIT_BUFFER - 0.00005, places=8)

    def test_recovery_return_includes_funding_paid_before_the_decision(self):
        future = [Candle(BAR_MS, 100.0, 102.0, 99.5, 101.8, 1000.0)]
        result = _barrier_return(100.0, 1, 2.0, future, age_bars=24)
        self.assertAlmostEqual(result, PROFIT_BUFFER - _funding_cost(25), places=8)

    def test_same_candle_target_and_stop_is_resolved_conservatively_as_stop(self):
        future = [Candle(BAR_MS, 100.0, 103.0, 97.0, 101.0, 1000.0)]
        result = _barrier_return(100.0, 1, 2.0, future)
        self.assertLess(result, -0.02)

    def test_short_target_is_directionally_symmetric(self):
        future = [Candle(BAR_MS, 100.0, 100.2, 97.0, 97.5, 1000.0)]
        result = _barrier_return(100.0, -1, 2.0, future)
        self.assertGreater(result, 0.0)

    def test_invalid_barrier_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            _barrier_return(0.0, 1, 2.0, [Candle(BAR_MS, 1, 2, 0.5, 1, 1)])


class HistoricalBarrierTests(unittest.TestCase):
    def test_prior_long_take_profit_touch_excludes_a_later_underwater_sample(self):
        candles = [
            Candle(0, 100.0, 100.6, 99.8, 100.4, 1000.0),
            Candle(BAR_MS, 100.4, 100.5, 99.9, 100.0, 1000.0),
        ]
        target = 100.0 * (1.0 + ROUND_TRIP_COST + PROFIT_BUFFER)
        self.assertTrue(_target_touched_before(candles, 0, 1, 1, target))

    def test_prior_short_take_profit_touch_is_detected(self):
        candles = [
            Candle(0, 100.0, 100.2, 99.4, 99.6, 1000.0),
            Candle(BAR_MS, 99.6, 100.1, 99.5, 100.0, 1000.0),
        ]
        target = 100.0 * (1.0 - ROUND_TRIP_COST - PROFIT_BUFFER)
        self.assertTrue(_target_touched_before(candles, 0, 1, -1, target))


class ValidationThresholdTests(unittest.TestCase):
    def test_threshold_selection_requires_a_validation_edge(self):
        rows = []
        probs = []
        expected = []
        for i in range(360):
            exit_now = -0.01
            wait = 0.01 if i < 80 else -0.02
            rows.append(Sample(i, "BTC-USDT-SWAP", 6, tuple(0.0 for _ in FEATURES),
                               int(wait > 0), wait, exit_now))
            probs.append(0.9 if i < 80 else 0.2)
            expected.append(0.01 if i < 80 else -0.02)
        threshold = select_threshold(rows, probs, expected)
        self.assertIsNotNone(threshold)
        self.assertGreaterEqual(threshold, 0.5)

    def test_policy_uses_incremental_return_not_absolute_wait_return(self):
        row = Sample(1, "BTC-USDT-SWAP", 6, tuple(0.0 for _ in FEATURES), 1, -0.005, -0.010)
        decision = _policy_returns([row], [0.9], [0.001], 0.5)
        self.assertEqual(decision, [(-0.010, False)])

    def test_threshold_is_not_selected_when_model_has_no_edge(self):
        rows = [
            Sample(i, "BTC-USDT-SWAP", 6, tuple(0.0 for _ in FEATURES), 0, -0.02, -0.01)
            for i in range(360)
        ]
        threshold = select_threshold(rows, [0.9] * len(rows), [-0.02] * len(rows))
        self.assertIsNone(threshold)


if __name__ == "__main__":
    unittest.main()
