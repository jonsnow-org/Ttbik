import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backtest.exit_ml import (
    BAR_MS, DAY_MS, FEATURES, MIN_EXPECTED_EDGE, PROFIT_BUFFER, ROUND_TRIP_COST,
    Sample, _auc, _barrier_return, _classifier_metrics, _daily_series, _fit_platt, _funding_cost, _hac_summary,
    _policy_returns, _regression_calibration_pass, _time_balanced_weights, _weighted_auc,
    _weighted_mae, _weighted_mean, _weighted_pinball, _weighted_quantile,
    select_classifier_threshold, select_threshold, split_samples,
)
from marketdata import Candle


class BarrierSimulationTests(unittest.TestCase):
    def test_target_before_stop_books_net_positive(self):
        future = [Candle(BAR_MS, 100.0, 102.0, 99.5, 101.8, 1000.0)]
        self.assertAlmostEqual(_barrier_return(100.0, 1, 2.0, future), PROFIT_BUFFER - 0.00005, places=8)

    def test_funding_paid_before_decision_is_in_wait_outcome(self):
        future = [Candle(BAR_MS, 100.0, 102.0, 99.5, 101.8, 1000.0)]
        self.assertAlmostEqual(_barrier_return(100.0, 1, 2.0, future, age_bars=24),
                               PROFIT_BUFFER - _funding_cost(25), places=8)

    def test_same_bar_stop_wins(self):
        future = [Candle(BAR_MS, 100.0, 103.0, 97.0, 101.0, 1000.0)]
        self.assertLess(_barrier_return(100.0, 1, 2.0, future), -0.02)

    def test_stop_gap_is_filled_at_adverse_open(self):
        future = [Candle(BAR_MS, 95.0, 97.0, 94.0, 96.0, 1000.0)]
        self.assertAlmostEqual(_barrier_return(100.0, 1, 2.0, future),
                               -0.05 - ROUND_TRIP_COST - _funding_cost(1), places=8)

    def test_short_target_is_directionally_symmetric(self):
        future = [Candle(BAR_MS, 100.0, 100.2, 97.0, 97.5, 1000.0)]
        self.assertGreater(_barrier_return(100.0, -1, 2.0, future), 0.0)

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(ValueError):
            _barrier_return(0.0, 1, 2.0, [Candle(BAR_MS, 1, 2, 0.5, 1, 1)])


class ModelDecisionTests(unittest.TestCase):
    def test_label_is_wait_outperforms_exit_not_eventual_recovery(self):
        exit_now = -0.02
        better = Sample(1, "BTC-USDT-SWAP", 6, tuple(0.0 for _ in FEATURES),
                        int((-0.005 - exit_now) >= MIN_EXPECTED_EDGE), -0.005, exit_now)
        recovers_but_wait_is_worse = Sample(2, "BTC-USDT-SWAP", 6, tuple(0.0 for _ in FEATURES),
                                             int((-0.03 - exit_now) >= MIN_EXPECTED_EDGE), -0.03, exit_now)
        self.assertEqual(better.label, 1)
        self.assertEqual(recovers_but_wait_is_worse.label, 0)

    def test_wait_requires_classifier_mean_and_lower_tail_agreement(self):
        row = Sample(1, "BTC-USDT-SWAP", 6, tuple(0.0 for _ in FEATURES), 1, -0.005, -0.010)
        self.assertEqual(_policy_returns([row], [0.9], [0.002], [0.001], 0.5), [(-0.005, True)])
        self.assertEqual(_policy_returns([row], [0.9], [0.002], [-0.001], 0.5), [(-0.010, False)])
        self.assertEqual(_policy_returns([row], [0.9], [0.001], [0.001], 0.5), [(-0.010, False)])
        self.assertEqual(_policy_returns([row], [0.4], [0.002], [0.001], 0.5), [(-0.010, False)])

    def test_threshold_rejects_no_edge(self):
        rows = [Sample(i * DAY_MS, "BTC-USDT-SWAP", 6, tuple(0.0 for _ in FEATURES), 0, -0.02, -0.01)
                for i in range(360)]
        self.assertIsNone(select_threshold(rows, [0.9] * len(rows), [-0.02] * len(rows), [-0.02] * len(rows)))

    def test_threshold_requires_hac_edge_and_coverage(self):
        rows, probabilities, expected, q20 = [], [], [], []
        for i in range(360):
            delta = 0.008 if i < 120 else -0.004
            exit_now = -0.020
            rows.append(Sample((i + 1) * DAY_MS, "BTC-USDT-SWAP", 6, tuple(0.0 for _ in FEATURES),
                               int(delta >= MIN_EXPECTED_EDGE), exit_now + delta, exit_now,
                               entry_ts=(i + 1) * DAY_MS - 6 * BAR_MS))
            probabilities.append(0.9 if delta > 0 else 0.1)
            expected.append(delta)
            q20.append(delta * 0.8)
        threshold = select_threshold(rows, probabilities, expected, q20)
        self.assertIsNotNone(threshold)
        self.assertGreaterEqual(threshold, 0.5)

    def test_hac_lower_bound_positive_for_persistent_edge(self):
        result = _hac_summary([0.01] * 40)
        self.assertGreater(result["lcb95"], 0)


class RegressionCalibrationTests(unittest.TestCase):
    def test_weighted_mae_uses_time_balanced_weights(self):
        self.assertAlmostEqual(_weighted_mae([1.0, 3.0], [1.0, 2.0], [1.0, 3.0]), 0.75)

    def test_weighted_mean_and_quantile(self):
        values, weights = [0.0, 10.0, 20.0], [1.0, 1.0, 2.0]
        self.assertAlmostEqual(_weighted_mean(values, weights), 12.5)
        self.assertEqual(_weighted_quantile(values, weights, 0.20), 0.0)
        self.assertEqual(_weighted_quantile(values, weights, 0.80), 20.0)

    def test_weighted_pinball_loss(self):
        self.assertAlmostEqual(_weighted_pinball([0.0, 2.0], [1.0, 1.0], [1.0, 1.0], 0.20), 0.5)

    def test_constant_regressors_fail_calibration_gate(self):
        self.assertFalse(_regression_calibration_pass(0.20, 0.30, 0.0, 0.0))

    def test_regressors_must_beat_constant_baselines(self):
        self.assertFalse(_regression_calibration_pass(0.08, -0.02, 0.01, 0.02))
        self.assertTrue(_regression_calibration_pass(0.02, 0.03, 0.01, 0.02))




class ClassifierOnlyDecisionTests(unittest.TestCase):
    def test_classifier_only_policy_passes_only_with_positive_purged_holdout_edge(self):
        rows, probabilities = [], []
        for i in range(360):
            delta = 0.008 if i < 120 else -0.004
            exit_now = -0.020
            rows.append(Sample(
                (i + 1) * DAY_MS, "BTC-USDT-SWAP", 6,
                tuple(0.0 for _ in FEATURES),
                int(delta >= MIN_EXPECTED_EDGE), exit_now + delta, exit_now,
                entry_ts=(i + 1) * DAY_MS - 6 * BAR_MS,
            ))
            probabilities.append(0.9 if delta > 0 else 0.1)
        threshold = select_classifier_threshold(rows, probabilities)
        self.assertIsNotNone(threshold)
        metrics = _classifier_metrics(rows, probabilities, threshold)
        self.assertGreater(metrics["daily_incremental_return_pct"], 0.0)
        self.assertGreater(metrics["daily_incremental_lcb95_pct"], 0.0)
        self.assertGreaterEqual(metrics["held_position_count"], 30)

    def test_classifier_only_policy_rejects_no_edge_even_with_high_probability(self):
        rows = [
            Sample((i + 1) * DAY_MS, "BTC-USDT-SWAP", 6, tuple(0.0 for _ in FEATURES),
                   0, -0.03, -0.02, entry_ts=(i + 1) * DAY_MS - 6 * BAR_MS)
            for i in range(360)
        ]
        self.assertIsNone(select_classifier_threshold(rows, [0.95] * len(rows)))

    def test_sample_partitions_purge_entire_position_group_across_year_boundaries(self):
        from backtest.exit_ml import (
            CALIBRATION_START, HOLDOUT_START, POLICY_START,
            TRAIN_START, MAX_SAMPLE_AGE, HORIZON,
        )
        span = (MAX_SAMPLE_AGE + HORIZON) * BAR_MS
        crossing = Sample(
            CALIBRATION_START - 2 * DAY_MS, "BTC-USDT-SWAP", 24,
            tuple(0.0 for _ in FEATURES), 1, 0.01, -0.01,
            entry_ts=CALIBRATION_START - span // 2,
        )
        clean_train = Sample(
            TRAIN_START + 5 * DAY_MS, "ETH-USDT-SWAP", 6,
            tuple(0.0 for _ in FEATURES), 1, 0.01, -0.01,
            entry_ts=TRAIN_START + 5 * DAY_MS - 6 * BAR_MS,
        )
        partitions = split_samples([crossing, clean_train])
        self.assertNotIn(crossing, partitions["train"])
        self.assertNotIn(crossing, partitions["calibration"])
        self.assertIn(clean_train, partitions["train"])

class CalibrationTests(unittest.TestCase):
    def test_platt_calibration_converges(self):
        logits = [-3, -2, -1, 1, 2, 3] * 20
        labels = [0, 0, 0, 1, 1, 1] * 20
        a, b, status = _fit_platt(logits, labels, [1.0] * len(labels))
        self.assertEqual(status, "ok")
        self.assertGreater(a, 0.05)

    def test_repeated_ages_from_one_position_share_one_trade_weight(self):
        rows = [
            Sample(1, "BTC", 3, tuple(0.0 for _ in FEATURES), 0, -0.1, -0.1, entry_ts=100),
            Sample(2, "BTC", 6, tuple(0.0 for _ in FEATURES), 0, -0.1, -0.1, entry_ts=100),
            Sample(1, "ETH", 3, tuple(0.0 for _ in FEATURES), 0, -0.1, -0.1, entry_ts=200),
            Sample(1, "SOL", 3, tuple(0.0 for _ in FEATURES), 0, -0.1, -0.1, entry_ts=300),
        ]
        weights = _time_balanced_weights(rows)
        self.assertAlmostEqual(sum(weights[:2]), weights[2], places=6)
        self.assertAlmostEqual(weights[2], weights[3], places=6)

    def test_weighted_auc_gives_half_credit_for_tied_scores(self):
        self.assertAlmostEqual(_weighted_auc([0, 1], [0.5, 0.5], [10.0, 1.0]), 0.5)

    def test_daily_series_averages_position_age_samples_with_equal_trade_weight(self):
        rows = [
            Sample(DAY_MS, "BTC", 3, tuple(0.0 for _ in FEATURES), 0, -0.1, -0.1, entry_ts=100),
            Sample(2 * DAY_MS, "BTC", 6, tuple(0.0 for _ in FEATURES), 0, -0.1, -0.1, entry_ts=100),
            Sample(DAY_MS, "ETH", 3, tuple(0.0 for _ in FEATURES), 0, -0.1, -0.1, entry_ts=200),
        ]
        daily = _daily_series(rows, [1.0, 3.0, 1.0])
        self.assertAlmostEqual(daily[0], 1.0)
        self.assertAlmostEqual(daily[1], 3.0)

    def test_auc_ties_have_half_credit(self):
        self.assertAlmostEqual(_auc([0, 1], [0.5, 0.5]), 0.5)


if __name__ == "__main__":
    unittest.main()
