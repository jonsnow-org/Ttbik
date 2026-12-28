import math
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import forward_factors
from marketdata import Candle

DAY = 86_400_000
FOUR = 14_400_000
BTC = "BTC-USDT-SWAP"


def candles(n=100, bar=DAY, start=1_700_000_000_000, trend=0.002, volume=1_000_000.0):
    out, price = [], 100.0
    for i in range(n):
        next_price = price * (1 + trend)
        out.append(Candle(start + i * bar, price, next_price * 1.001,
                          price * 0.999, next_price, volume))
        price = next_price
    return out


class ForwardFactorTests(unittest.TestCase):
    def test_mtf_uses_only_completed_bars_and_only_reduces_risk(self):
        daily = candles(100)
        four = candles(100, bar=FOUR)
        decision = max(daily[-1].ts + DAY, four[-1].ts + FOUR)
        self.assertEqual(forward_factors.mtf_trend_scale(BTC, "long", decision, daily, four), 1.0)
        opposing = candles(100, bar=FOUR, trend=-0.002)
        scale = forward_factors.mtf_trend_scale(BTC, "long", decision, daily, opposing)
        self.assertIn(scale, (0.60, 0.82))
        # An unfinished future bar cannot change a point-in-time decision.
        poisoned = opposing + [Candle(decision, 100, 1000, 1, 900, 1e9)]
        self.assertEqual(forward_factors.mtf_trend_scale(BTC, "long", decision, daily, poisoned), scale)

    def test_basis_uses_prior_adverse_distribution_and_fails_closed_when_missing(self):
        rows = [
            {"inst": BTC, "ts": i * DAY, "payload": {"basis_pct": 0.0002}}
            for i in range(1, 31)
        ]
        now = 31 * DAY
        self.assertEqual(forward_factors.basis_scale(BTC, "long", now, 0.0003, rows), 1.0)
        self.assertLess(forward_factors.basis_scale(BTC, "long", now, 0.002, rows), 1.0)
        self.assertEqual(forward_factors.basis_scale(BTC, "short", now, 0.002, rows), 1.0)
        self.assertIsNone(forward_factors.basis_scale(BTC, "long", now, None, rows))

    def test_funding_factor_accepts_only_realized_settlements_known_at_decision(self):
        now = 10 * DAY
        rows = [
            {"inst": BTC, "ts": now - 16 * 60 * 60_000,
             "payload": {"funding_time": now - 16 * 60 * 60_000, "realized_rate": 0.0005, "fundingRate": 0.9}},
            {"inst": BTC, "ts": now - 8 * 60 * 60_000,
             "payload": {"funding_time": now - 8 * 60 * 60_000, "realized_rate": 0.0005}},
            {"inst": BTC, "ts": now + 1,
             "payload": {"funding_time": now + 1, "realized_rate": 0.8}},
            {"inst": BTC, "ts": now,
             "payload": {"funding_time": now, "fundingRate": 0.9}},
        ]
        self.assertLess(forward_factors.settled_funding_scale(BTC, "long", now, rows), 1.0)
        self.assertEqual(forward_factors.settled_funding_scale(BTC, "short", now, rows), 1.0)
        self.assertIsNone(forward_factors.settled_funding_scale("ETH-USDT-SWAP", "long", now, rows))

    def test_liquidity_and_l2_factors_never_increase_size_and_require_fresh_data(self):
        strategy = SimpleNamespace(bar="1D", max_leverage=3.0)
        sig_scale = forward_factors.liquidity_proxy_scale(strategy, candles(30), 1_800_000_000_000, 1000, 0.5)
        self.assertIsNotNone(sig_scale)
        self.assertLessEqual(sig_scale, 1.0)
        now = 1_800_000_000_000
        ctx = {"book_timestamp": now, "spread_pct": 0.001, "bid_depth_10bps_usdt": 100, "ask_depth_10bps_usdt": 100}
        l2 = forward_factors.l2_depth_scale(ctx, now, 1000, 0.5, strategy)
        self.assertIsNotNone(l2)
        self.assertLessEqual(l2, 1.0)
        self.assertIsNone(forward_factors.l2_depth_scale({**ctx, "book_timestamp": now - 20 * 60_000}, now, 1000, 0.5, strategy))

    def test_slippage_factor_requires_real_top_of_book_samples(self):
        rows = [
            {"inst": BTC, "ts": i * DAY, "snapshot_key": f"44:{i}:trend",
             "payload": {"reference_source": "top_of_book", "slippage_bps": 8.0}}
            for i in range(8)
        ]
        rows.append({"inst": BTC, "ts": 9 * DAY, "snapshot_key": "44:9:trend",
                     "payload": {"reference_source": "last_trade", "slippage_bps": 100.0}})
        self.assertLess(forward_factors.actual_slippage_scale("trend", BTC, 20 * DAY, rows), 1.0)
        self.assertIsNone(forward_factors.actual_slippage_scale("trend", BTC, 20 * DAY, rows[:7]))

    def test_recent_performance_needs_minimum_point_in_time_sample(self):
        rows = []
        for i in range(20):
            rows.append({"strategy": "trend", "inst": BTC, "exit_ts": (i + 1) * DAY,
                         "entry": 100.0, "stop": 90.0, "notional": 100.0, "net_pnl": -2.0})
        scale = forward_factors.recent_performance_scale("trend", BTC, 30 * DAY, rows)
        self.assertIsNotNone(scale)
        self.assertLess(scale, 1.0)
        self.assertIsNone(forward_factors.recent_performance_scale("lottery", BTC, 30 * DAY, rows))

    def test_correlation_factor_respects_cluster_risk_and_unknown_data(self):
        strategy = SimpleNamespace(risk_per_trade=0.015)
        signal = SimpleNamespace(inst=BTC, side="long")
        one = candles(50)
        open_pos = [{"inst": "ETH-USDT-SWAP", "side": "long", "entry": 100, "stop": 90, "notional": 100}]
        scale = forward_factors.correlation_exposure_scale(
            strategy, signal, one[-1].ts + DAY, open_pos,
            {BTC: one, "ETH-USDT-SWAP": one}, 1000.0, 0.5,
        )
        self.assertGreaterEqual(scale, 0.0)
        self.assertLessEqual(scale, 1.0)
        self.assertIsNone(forward_factors.correlation_exposure_scale(
            strategy, signal, one[-1].ts + DAY, open_pos, {}, 1000.0, 0.5,
        ))

    def test_factor_aggregations_are_bounded_and_missing_data_is_neutral(self):
        scales = {"mtf_trend": 0.8, "basis": None, "settled_funding": 0.5}
        self.assertAlmostEqual(forward_factors.aggregate(scales, ("mtf_trend", "basis", "settled_funding"), "product"), 0.4)
        self.assertAlmostEqual(forward_factors.aggregate(scales, ("mtf_trend", "basis", "settled_funding"), "geometric_mean"), math.sqrt(0.4))
        self.assertAlmostEqual(forward_factors.aggregate(scales, ("mtf_trend", "basis", "settled_funding"), "arithmetic_mean"), 0.65)
        self.assertEqual(forward_factors.aggregate({"mtf_trend": None}, ("mtf_trend",)), 1.0)


if __name__ == "__main__":
    unittest.main()
