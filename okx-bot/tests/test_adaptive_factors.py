import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backtest import data as D
from backtest.adaptive_factors import (
    DAY,
    _actual_slippage_scale,
    _basis_scale,
    _correlation_exposure_scale,
    _funding_scale,
    _mtf_trend_scale,
    _recent_performance_scale,
    build_basis_series,
    load_forward_snapshots,
    make_factor_gate,
)
from backtest.portfolio import run_auto_core
from marketdata import Candle
from strategies.base import Signal, Strategy


BTC = "BTC-USDT-SWAP"
ETH = "ETH-USDT-SWAP"


def candles(n=100, *, start=1_700_000_000_000, bar_ms=DAY, multiplier=1.0):
    rows = []
    for index in range(n):
        close = (100.0 + index) * multiplier
        rows.append(Candle(start + index * bar_ms, close - 0.1, close + 1.0,
                           close - 1.0, close, 1_000_000.0))
    return rows


class OneSignal(Strategy):
    id = "trend"
    instruments = (BTC,)
    bar = "1D"
    risk_per_trade = 0.015
    max_leverage = 3.0
    max_positions = 3

    def signal_from(self, inst, rows):
        if len(rows) != 121:
            return None
        last = rows[-1]
        return Signal(self.id, inst, "long", last.c, last.c * 0.95,
                      None, "adaptive factor integration", last.ts)

    def exit_for(self, *args):
        return False, ""


class AdaptiveDataTests(unittest.TestCase):
    def test_confirmed_mark_index_parser_drops_unclosed_and_old_rows(self):
        rows = [
            ["100", "10", "11", "9", "10.5", "1"],
            ["200", "10", "11", "9", "10.5", "0"],
            ["300", "10", "11", "9", "10.5", "1"],
            ["400", "0", "11", "9", "10.5", "1"],
        ]
        parsed = D._parse_confirmed_price_rows(rows, 150)
        self.assertEqual([row.ts for row in parsed], [300])

    def test_funding_archive_parser_requires_explicit_realized_rate(self):
        settled = "fundingTime,realizedRate,fundingRate\n1700000000000,0.001,0.9\n"
        parsed = D._parse_funding_archive_csv(settled, 0, 2_000_000_000_000)
        self.assertEqual(parsed, {1_700_000_000_000: 0.001})

        predicted_only = "fundingTime,fundingRate\n1700000000000,0.9\n"
        self.assertEqual(D._parse_funding_archive_csv(predicted_only, 0, 2_000_000_000_000), {})

    def test_funding_month_windows_are_contiguous_and_at_most_ten_months(self):
        start = int(__import__("datetime").datetime(2022, 1, 1, tzinfo=__import__("datetime").timezone.utc).timestamp() * 1000)
        end = int(__import__("datetime").datetime(2024, 12, 31, 23, 59, tzinfo=__import__("datetime").timezone.utc).timestamp() * 1000)
        windows = list(D._funding_month_windows(start, end))
        self.assertGreaterEqual(len(windows), 3)
        for index, (begin, finish) in enumerate(windows):
            self.assertLessEqual(begin, finish)
            if index:
                self.assertEqual(begin, windows[index - 1][1] + 1)
            self.assertLessEqual(finish - begin, 11 * 31 * DAY)

    def test_basis_uses_only_exactly_matching_mark_and_index_bar_timestamps(self):
        mark = {BTC: [Candle(0, 100, 102, 99, 101, 0), Candle(DAY, 102, 103, 101, 102, 0)]}
        index = {BTC: [Candle(0, 100, 101, 99, 100, 0), Candle(2 * DAY, 102, 103, 101, 102, 0)]}
        basis = build_basis_series({
            "mark": {"1D": mark, "4H": {}},
            "index": {"1D": index, "4H": {}},
        })
        self.assertAlmostEqual(basis["1D"][BTC][DAY], 0.01)
        self.assertNotIn(2 * DAY, basis["1D"][BTC])


class AdaptiveFactorTests(unittest.TestCase):
    def test_multitimeframe_scale_is_bounded_and_uses_completed_bars(self):
        daily = candles(90)
        four_hour = candles(90, bar_ms=4 * 60 * 60_000)
        decision = max(daily[-1].ts + DAY, four_hour[-1].ts + 4 * 60 * 60_000)
        data = {"1D": {BTC: daily}, "4H": {BTC: four_hour}}
        aligned = _mtf_trend_scale(BTC, "long", decision, data)
        self.assertEqual(aligned, 1.0)
        self.assertLessEqual(aligned, 1.0)
        # A strong candle that closes after the decision cannot alter the point-in-time signal.
        data["1D"][BTC] = daily + [Candle(decision, 1.0, 10_000.0, 0.5, 9_000.0, 1_000_000.0)]
        self.assertEqual(_mtf_trend_scale(BTC, "long", decision, data), aligned)

    def test_multitimeframe_neutral_daily_state_does_not_penalize_aligned_4h(self):
        daily = [Candle(i * DAY, 100.0, 101.0, 99.0, 100.0, 1_000_000.0) for i in range(90)]
        four_hour = candles(90, bar_ms=4 * 60 * 60_000)
        decision = max(daily[-1].ts + DAY, four_hour[-1].ts + 4 * 60 * 60_000)
        scale = _mtf_trend_scale(BTC, "long", decision, {"1D": {BTC: daily}, "4H": {BTC: four_hour}})
        self.assertEqual(scale, 1.0)

    def test_basis_penalizes_only_extreme_adverse_premium_relative_to_past(self):
        past = {stamp * DAY: 0.0002 for stamp in range(1, 41)}
        ordinary = {"1D": {BTC: {**past, 41 * DAY: 0.0003}}, "4H": {}}
        extreme = {"1D": {BTC: {**past, 41 * DAY: 0.002}}, "4H": {}}
        ordinary_scale = _basis_scale(BTC, "long", "1D", 41 * DAY, ordinary)
        extreme_scale = _basis_scale(BTC, "long", "1D", 41 * DAY, extreme)
        short_scale = _basis_scale(BTC, "short", "1D", 41 * DAY, extreme)
        self.assertEqual(ordinary_scale, 1.0)
        self.assertLess(extreme_scale, 1.0)
        self.assertEqual(short_scale, 1.0)
        self.assertIsNone(_basis_scale(BTC, "long", "1D", 200 * DAY, extreme))

    def test_funding_factor_uses_only_settled_events_before_decision(self):
        decision = 10 * DAY
        history = {BTC: {
            decision - 16 * 60 * 60_000: 0.0005,
            decision - 8 * 60 * 60_000: 0.0005,
            decision + 8 * 60 * 60_000: 0.5,
        }}
        long_scale = _funding_scale(BTC, "long", decision, history)
        short_scale = _funding_scale(BTC, "short", decision, history)
        self.assertLess(long_scale, 1.0)
        self.assertEqual(short_scale, 1.0)
        self.assertIsNone(_funding_scale(ETH, "long", decision, history))

    def test_actual_slippage_requires_eight_prior_real_fills(self):
        rows = [{"ts": index * DAY, "slippage_bps": 8.0} for index in range(7)]
        self.assertIsNone(_actual_slippage_scale(SimpleNamespace(id="trend"), BTC, 20 * DAY,
                                                 {("trend", BTC): rows}))
        rows.append({"ts": 7 * DAY, "slippage_bps": 8.0})
        scale = _actual_slippage_scale(SimpleNamespace(id="trend"), BTC, 20 * DAY,
                                       {("trend", BTC): rows})
        self.assertLess(scale, 1.0)
        self.assertIsNone(_actual_slippage_scale(SimpleNamespace(id="trend"), BTC, 100 * DAY,
                                                 {("trend", BTC): rows}))

    def test_recent_performance_requires_20_prior_net_r_observations_and_confidence(self):
        strategy = SimpleNamespace(id="trend")
        trades = [
            SimpleNamespace(strategy="trend", inst=BTC, exit_ts=i * DAY,
                            pnl=-30.0, notional=1_000.0, entry=100.0, stop=90.0)
            for i in range(1, 21)
        ]
        trades.append(SimpleNamespace(strategy="trend", inst=BTC, exit_ts=21 * DAY,
                                      pnl=100_000.0, notional=1_000.0, entry=100.0, stop=90.0))
        scale = _recent_performance_scale(strategy, 21 * DAY, trades, inst=BTC)
        self.assertAlmostEqual(scale, 0.70)
        # Only ten observations existed as of this earlier decision.
        self.assertIsNone(_recent_performance_scale(strategy, 11 * DAY, trades, inst=BTC))

    def test_recent_performance_is_neutral_when_negative_edge_is_not_confident(self):
        strategy = SimpleNamespace(id="trend")
        values = [-20.0] * 10 + [15.0] * 10
        trades = [
            SimpleNamespace(strategy="trend", inst=BTC, exit_ts=i * DAY,
                            pnl=pnl, notional=1_000.0, entry=100.0, stop=90.0)
            for i, pnl in enumerate(values, 1)
        ]
        self.assertEqual(_recent_performance_scale(strategy, 21 * DAY, trades, inst=BTC), 1.0)

    def test_correlation_exposure_only_counts_same_direction_cluster_risk(self):
        rows = candles(40)
        other_rows = [Candle(row.ts, row.o, row.h, row.l, row.c * 2, row.vq) for row in rows]
        other = SimpleNamespace(
            strategy="trend", inst=ETH, side="long", notional=5_000.0,
            entry=100.0, stop=90.0,
        )
        position = SimpleNamespace(trade=other)
        context = {
            "positions": (position,),
            "allocation": 10_000.0,
            "shares": {"trend": 0.4},
            "data": {"1D": {BTC: rows, ETH: other_rows}, "4H": {}},
        }
        sig = SimpleNamespace(inst=BTC, side="long")
        scaled = _correlation_exposure_scale(SimpleNamespace(id="trend", risk_per_trade=0.01),
                                             sig, rows[-1].ts + DAY, context)
        self.assertEqual(scaled, 0.0)

        other.side = "short"
        uncorrelated_direction = _correlation_exposure_scale(
            SimpleNamespace(id="trend", risk_per_trade=0.01), sig,
            rows[-1].ts + DAY, context,
        )
        self.assertEqual(uncorrelated_direction, 1.0)

    def test_forward_snapshot_reader_excludes_last_price_fill_references(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "research.sqlite3"
            connection = sqlite3.connect(path)
            connection.execute(
                "CREATE TABLE research_snapshots(ts INTEGER,kind TEXT,inst TEXT,snapshot_key TEXT,payload TEXT)"
            )
            connection.execute(
                "INSERT INTO research_snapshots VALUES(?,?,?,?,?)",
                (1000, "execution_quality", BTC, "9973:120:trend",
                 json.dumps({"reference_source": "top_of_book", "slippage_bps": 4.5})),
            )
            connection.execute(
                "INSERT INTO research_snapshots VALUES(?,?,?,?,?)",
                (2000, "execution_quality", BTC, "9973:121:trend",
                 json.dumps({"reference_source": "last_price", "slippage_bps": 99.0})),
            )
            connection.execute(
                "INSERT INTO research_snapshots VALUES(?,?,?,?,?)",
                (3000, "market_context", BTC, "3",
                 json.dumps({"spread_pct": 0.0002, "bid_depth_10bps_usdt": 1000,
                             "ask_depth_10bps_usdt": 1200})),
            )
            connection.commit()
            connection.close()

            market, fills, meta = load_forward_snapshots(path)
            self.assertEqual(len(fills[("trend", BTC)]), 1)
            self.assertEqual(fills[("trend", BTC)][0]["slippage_bps"], 4.5)
            self.assertEqual(len(market[BTC]), 1)
            self.assertEqual(meta["valid_execution_fills"], 1)
            self.assertNotIn("9973", json.dumps(list(fills.values())))

    def test_factor_aggregation_compares_product_geometric_and_arithmetic(self):
        inputs = {
            "basis": {"1D": {BTC: {DAY: 0.01}}, "4H": {}},
            "funding": {BTC: {DAY: 0.001}},
            "data": {"1D": {}, "4H": {}},
            "market_snapshots": {},
            "execution_samples": {},
        }
        strat = SimpleNamespace(id="trend", bar="1D")
        sig = SimpleNamespace(inst=BTC, side="long")
        context = {"positions": (), "closed_trades": (), "allocation": 1000.0,
                   "shares": {"trend": 0.4}, "data": inputs["data"], "decision_ts": DAY}
        with patch("backtest.adaptive_factors._factor_values", return_value={
            "basis": 0.5, "settled_funding": 0.8,
        }):
            product = make_factor_gate(("basis", "settled_funding"), inputs, "product")
            geometric = make_factor_gate(("basis", "settled_funding"), inputs, "geometric_mean")
            arithmetic = make_factor_gate(("basis", "settled_funding"), inputs, "arithmetic_mean")
            allowed, product_scale = product(strat, sig, DAY, [], context)
            _, geometric_scale = geometric(strat, sig, DAY, [], context)
            _, arithmetic_scale = arithmetic(strat, sig, DAY, [], context)
            self.assertTrue(allowed)
            self.assertAlmostEqual(product_scale, 0.4)
            self.assertAlmostEqual(geometric_scale, (0.5 * 0.8) ** 0.5)
            self.assertAlmostEqual(arithmetic_scale, 0.65)
            report = geometric.report()
            self.assertEqual(report["_aggregation"], "geometric_mean")
            self.assertEqual(report["basis"]["available"], 1)
            self.assertEqual(report["settled_funding"]["blocked_or_scaled"], 1)
            self.assertEqual(report["_by_strategy"]["trend"]["basis"]["available"], 1)

        with patch("backtest.adaptive_factors._factor_values", return_value={"basis": None}):
            gate = make_factor_gate(("basis",), inputs)
            allowed, scale = gate(strat, sig, DAY, [], context)
            self.assertTrue(allowed)
            self.assertEqual(scale, 1.0)
            self.assertEqual(gate.report()["basis"]["missing"], 1)

    def test_factor_gate_is_applied_only_inside_research_portfolio_simulator(self):
        start = 1_700_000_000_000 // DAY * DAY
        rows = candles(140, start=start)
        data = {"1D": {BTC: rows}, "4H": {}}
        baseline = run_auto_core([OneSignal()], data, start_ts=start, end_ts=start + 140 * DAY)
        reduced = run_auto_core(
            [OneSignal()], data, start_ts=start, end_ts=start + 140 * DAY,
            factor_gate=lambda *args: (True, 0.5),
        )
        self.assertEqual(len(baseline.trades), 1)
        self.assertEqual(len(reduced.trades), 1)
        self.assertLess(reduced.trades[0].notional, baseline.trades[0].notional)
        self.assertNotIn("adaptive_factors", baseline.stats)
        self.assertNotIn("adaptive_factors", reduced.stats)


if __name__ == "__main__":
    unittest.main()
