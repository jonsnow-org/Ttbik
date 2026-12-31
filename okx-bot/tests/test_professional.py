import os, sys, tempfile, unittest, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())

import analytics
import intelligence
import marketdata
import risk
import regime
import engine
from unittest.mock import patch
import okx_client
from marketdata import Candle, _near_mid_depth_usdt
from store import Store


class RiskBudgetTests(unittest.TestCase):
    def test_trade_size_includes_cost_reserve(self):
        notional, reason = risk.size_trade(100.0, 100.0, 98.0, 0.015, 3, 1.0)
        self.assertEqual(reason, "ok")
        self.assertLessEqual(risk.trade_risk_amount(notional, 100.0, 98.0), 1.5000001)

    def test_minimum_contract_cannot_overrun_strategy_risk(self):
        notional, reason = risk.size_trade(100.0, 100.0, 92.0, 0.005, 2, 37.5)
        self.assertEqual(notional, 0.0)
        self.assertEqual(reason, "min_contract_too_risky")

    def test_portfolio_budget_subtracts_all_open_stop_risk(self):
        positions = [
            {"notional": 50.0, "entry": 100.0, "stop": 98.0},
            {"notional": 50.0, "entry": 100.0, "stop": 99.0},
        ]
        used = risk.portfolio_risk_used(positions)
        remaining = risk.remaining_portfolio_risk(100.0, positions)
        self.assertGreater(used, 1.5)
        self.assertAlmostEqual(remaining, 3.0 - used, places=8)


class DerivativesIntelligenceTests(unittest.TestCase):
    def test_spread_blocks_illiquid_market(self):
        ok, scale, reason = intelligence.evaluate_derivatives_signal(
            "long", {"funding_rate": 0, "spread_pct": 0.003, "oi_change_10m_pct": None, "bid_depth_10bps_usdt": 20000, "ask_depth_10bps_usdt": 20000}
        )
        self.assertFalse(ok)
        self.assertEqual(scale, 0)
        self.assertEqual(reason, "spread_too_wide")

    def test_crowded_funding_blocks_directional_entry(self):
        long_ok, _, long_reason = intelligence.evaluate_derivatives_signal(
            "long", {"funding_rate": 0.0008, "spread_pct": 0.0002, "oi_change_10m_pct": 0, "bid_depth_10bps_usdt": 20000, "ask_depth_10bps_usdt": 20000}
        )
        short_ok, _, _ = intelligence.evaluate_derivatives_signal(
            "short", {"funding_rate": 0.0008, "spread_pct": 0.0002, "oi_change_10m_pct": 0, "bid_depth_10bps_usdt": 20000, "ask_depth_10bps_usdt": 20000}
        )
        self.assertFalse(long_ok)
        self.assertEqual(long_reason, "long_funding_crowded")
        self.assertTrue(short_ok)

    def test_oi_surge_reduces_risk_without_blocking(self):
        ok, scale, reason = intelligence.evaluate_derivatives_signal(
            "long", {"funding_rate": 0, "spread_pct": 0.0002, "oi_change_10m_pct": 25, "bid_depth_10bps_usdt": 20000, "ask_depth_10bps_usdt": 20000}
        )
        self.assertTrue(ok)
        self.assertEqual(scale, 0.70)
        self.assertEqual(reason, "ok")

    def test_missing_context_fails_closed(self):
        self.assertFalse(intelligence.evaluate_derivatives_signal("long", {})[0])

    def test_missing_orderbook_depth_fails_closed(self):
        ctx = {"funding_rate": 0.0, "spread_pct": 0.0002, "oi_change_10m_pct": 0.0}
        allowed, scale, reason = intelligence.evaluate_derivatives_signal("long", ctx)
        self.assertFalse(allowed)
        self.assertEqual(scale, 0.0)
        self.assertEqual(reason, "derivatives_context_invalid")

    def test_thin_side_depth_reduces_risk(self):
        ctx = {"funding_rate": 0.0, "spread_pct": 0.0002, "oi_change_10m_pct": 0.0,
               "bid_depth_10bps_usdt": 30000.0, "ask_depth_10bps_usdt": 4000.0}
        allowed, scale, reason = intelligence.evaluate_derivatives_signal("long", ctx)
        self.assertTrue(allowed)
        self.assertLess(scale, 1.0)
        self.assertEqual(reason, "ok")

    def test_directional_book_depth_uses_executable_side(self):
        ctx = {"funding_rate": 0.0, "spread_pct": 0.0002, "oi_change_10m_pct": 0.0,
               "bid_depth_10bps_usdt": 30000.0, "ask_depth_10bps_usdt": 1000.0}
        self.assertEqual(intelligence.evaluate_derivatives_signal("long", ctx)[2], "orderbook_depth_too_thin")
        self.assertTrue(intelligence.evaluate_derivatives_signal("short", ctx)[0])

    def test_missing_oi_history_blocks_entries_after_restart(self):
        allowed, scale, reason = intelligence.evaluate_derivatives_signal(
            "long", {"funding_rate": 0.0, "spread_pct": 0.0002, "oi_change_10m_pct": None, "bid_depth_10bps_usdt": 20000, "ask_depth_10bps_usdt": 20000}
        )
        self.assertFalse(allowed)
        self.assertEqual(scale, 0.0)
        self.assertEqual(reason, "open_interest_history_warming")



class OIHistoryPersistenceTests(unittest.TestCase):
    def test_recent_samples_are_restored_and_10m_change_uses_latest_eligible_point(self):
        inst = "TEST-USDT-SWAP"
        marketdata._oi_samples.pop(inst, None)
        now = time.time()
        marketdata.seed_oi_samples(inst, [
            (now - 720, 100.0),
            (now - 660, 110.0),
            (now - 600, 120.0),
            (now - 540, 130.0),
        ])
        self.assertAlmostEqual(marketdata.oi_change_10m_pct(inst, 132.0, now), 10.0)
        marketdata.seed_oi_samples(inst, [(now - 600, 120.0), (now - 500, -1.0)])
        self.assertEqual(len(marketdata._oi_samples[inst]), 4)
        marketdata._oi_samples.pop(inst, None)


class OrderBookDepthTests(unittest.TestCase):
    def test_depth_counts_only_levels_inside_ten_basis_point_band(self):
        levels = [["100.00", "10"], ["99.90", "5"], ["99.80", "100"]]
        # For bids at mid 100 and ctVal 0.01, only first two levels are within 10 bps.
        depth = _near_mid_depth_usdt(levels, 100.0, 0.01, "bid")
        self.assertAlmostEqual(depth, 10.0 * 100.0 * 0.01 + 5.0 * 99.9 * 0.01)

    def test_invalid_depth_metadata_returns_zero(self):
        self.assertEqual(_near_mid_depth_usdt([["100", "10"]], 100.0, 0.0, "bid"), 0.0)


class ResearchSnapshotStoreTests(unittest.TestCase):
    def test_snapshots_are_deduplicated_and_queryable(self):
        store = Store(Path(tempfile.mkdtemp()) / "research.sqlite3")
        store.record_research_snapshot(1000, "strategy_signal", "BTC-USDT-SWAP",
                                       "trend:1D:123", {"allowed": False, "depth": 1000})
        store.record_research_snapshot(2000, "strategy_signal", "BTC-USDT-SWAP",
                                       "trend:1D:123", {"allowed": True, "depth": 12000})
        rows = store.research_snapshots("strategy_signal", since_ts=0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ts"], 2000)
        self.assertEqual(rows[0]["payload"]["depth"], 12000)


class RegimeTests(unittest.TestCase):
    def _series(self, rising: bool):
        out = []
        n = 150
        start = 1_700_000_000_000
        for i in range(n):
            close = 100.0 + (i * 0.8 if rising else -i * 0.5)
            out.append(Candle(start + i * 86_400_000, close - 0.2, close + 0.5, close - 0.5, close, 1000.0))
        return out

    def test_uptrend_is_classified(self):
        state = regime.classify_market(self._series(True))
        self.assertEqual(state.name, "uptrend")
        self.assertEqual(state.btc_bias, 1)
        self.assertGreaterEqual(state.confidence_pct, 0)
        self.assertLessEqual(state.confidence_pct, 100)
        self.assertGreater(state.risk_scale, 0)
        self.assertLessEqual(state.risk_scale, 1.0)

    def test_unknown_market_has_zero_risk(self):
        state = regime.classify_market(self._series(True)[:80])
        self.assertEqual(state.name, "unknown")
        self.assertEqual(state.risk_scale, 0.0)

    def test_auto_always_offers_momentum4h_when_it_has_a_signal(self):
        btc = self._series(True)
        without_approval = regime.choose(
            btc, 0, 0, 0, 0,
            momentum4h_signals=1, pro_promoted=False, pro_probation=False,
        )
        approved = regime.choose(
            btc, 0, 0, 0, 0,
            momentum4h_signals=1, pro_promoted=True,
        )
        self.assertIn("momentum4h", without_approval.strategies)
        self.assertIn("momentum4h", approved.strategies)
        self.assertAlmostEqual(without_approval.weights["momentum4h"], approved.weights["momentum4h"])


class StandaloneStrategyGovernanceTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "standalone-gates.sqlite3")
        self.now_ms = 1_800_000_000_000

    @staticmethod
    def decision(state, above=True, confidence=70.0):
        return type("Decision", (), {
            "market_state": state,
            "btc_above_ema50": above,
            "confidence_pct": confidence,
        })()

    def test_manual_momentum4h_cannot_bypass_unmet_promotion_gate(self):
        with patch.object(engine.strategy_governor, "is_active", return_value=False):
            self.assertEqual(
                engine.standalone_entry_blocker(
                    self.store, "momentum4h", self.decision("uptrend"), self.now_ms
                ),
                "momentum4h_not_promoted",
            )

    def test_manual_momentum4h_allowed_only_after_full_promotion(self):
        with patch.object(engine.strategy_governor, "is_active", return_value=True):
            self.assertIsNone(
                engine.standalone_entry_blocker(
                    self.store, "momentum4h", self.decision("uptrend"), self.now_ms
                )
            )

    def test_grid_is_short_only_in_confirmed_downtrend(self):
        self.assertEqual(
            engine.standalone_entry_blocker(
                self.store, "grid", self.decision("sideways"), self.now_ms
            ),
            "grid_requires_confirmed_downtrend",
        )
        self.assertIsNone(
            engine.standalone_entry_blocker(
                self.store, "grid", self.decision("downtrend", above=False), self.now_ms
            )
        )

    def test_meme_breakout_requires_eligible_btc_regime(self):
        self.assertEqual(
            engine.standalone_entry_blocker(
                self.store, "lottery", self.decision("downtrend", above=False), self.now_ms
            ),
            "meme_requires_bullish_regime",
        )
        self.assertEqual(
            engine.standalone_entry_blocker(
                self.store, "lottery", self.decision("uptrend", above=False), self.now_ms
            ),
            "meme_requires_bullish_regime",
        )
        self.assertIsNone(
            engine.standalone_entry_blocker(
                self.store, "lottery", self.decision("transition", above=True), self.now_ms
            )
        )

    def test_patient_direct_mode_uses_auto_regime_confidence_gate(self):
        self.assertEqual(
            engine.standalone_entry_blocker(
                self.store, "patient", self.decision("downtrend", above=False), self.now_ms
            ),
            "patient_requires_eligible_regime",
        )
        self.assertEqual(
            engine.standalone_entry_blocker(
                self.store, "patient", self.decision("sideways", confidence=34.9), self.now_ms
            ),
            "patient_requires_eligible_regime",
        )
        self.assertIsNone(
            engine.standalone_entry_blocker(
                self.store, "patient", self.decision("sideways", confidence=35.0), self.now_ms
            )
        )


class AnalyticsTests(unittest.TestCase):
    def test_quant_summary_metrics(self):
        report = analytics.summarize([
            {"id": 1, "strategy": "trend", "pnl": 2.0, "exit_ts": 1},
            {"id": 2, "strategy": "trend", "pnl": -1.0, "exit_ts": 2},
            {"id": 3, "strategy": "copy", "pnl": 3.0, "exit_ts": 3},
            {"id": 4, "strategy": "copy", "pnl": -2.0, "exit_ts": 4},
        ], 100.0)
        self.assertEqual(report["trades"], 4)
        self.assertAlmostEqual(report["win_rate"], 0.5)
        self.assertAlmostEqual(report["profit_factor"], 5.0 / 3.0)
        self.assertAlmostEqual(report["expectancy"], 0.5)
        self.assertEqual(report["longest_losing_streak"], 1)
        self.assertIn("trend", report["by_strategy"])

    def test_summary_attributes_losses_by_instrument_side_and_exit_reason(self):
        base = 1_800_000_000_000
        report = analytics.summarize([
            {"id": 1, "strategy": "trend", "inst": "BTC-USDT-SWAP", "side": "long",
             "pnl": 2.0, "opened_ts": base, "exit_ts": base + 3_600_000, "reason_close": "take profit"},
            {"id": 2, "strategy": "lottery", "inst": "DOGE-USDT-SWAP", "side": "long",
             "pnl": -3.0, "opened_ts": base, "exit_ts": base + 7_200_000, "reason_close": "stop loss"},
            {"id": 3, "strategy": "grid", "inst": "ETH-USDT-SWAP", "side": "short",
             "pnl": -1.0, "opened_ts": base, "exit_ts": base + 10_800_000,
             "reason_close": "settlement not found (estimated)"},
        ], 100.0)
        self.assertEqual(report["by_instrument"]["DOGE-USDT-SWAP"]["pnl"], -3.0)
        self.assertEqual(report["by_side"]["short"]["losses"], 1)
        self.assertEqual(report["by_close_reason"]["stop loss"]["losses"], 1)
        self.assertEqual(report["estimated_closes"], 1)
        self.assertAlmostEqual(report["average_holding_hours"], 2.0)
        self.assertEqual(report["worst_trades"][0]["inst"], "DOGE-USDT-SWAP")



class ExecutionReferenceTests(unittest.TestCase):
    def test_long_uses_fresh_ask_and_short_uses_fresh_bid(self):
        book = {"bid": 99.9, "ask": 100.1, "age_s": 0.4}
        self.assertEqual(analytics.execution_reference("long", 100.0, book), (100.1, "top_of_book"))
        self.assertEqual(analytics.execution_reference("short", 100.0, book), (99.9, "top_of_book"))

    def test_stale_or_invalid_book_falls_back_to_last_trade(self):
        stale = {"bid": 99.9, "ask": 100.1, "age_s": 2.1}
        self.assertEqual(analytics.execution_reference("long", 100.0, stale), (100.0, "last_price"))
        crossed = {"bid": 100.2, "ask": 100.1, "age_s": 0.1}
        self.assertEqual(analytics.execution_reference("short", 100.0, crossed), (100.0, "last_price"))

    def test_invalid_last_price_reports_unavailable(self):
        self.assertEqual(analytics.execution_reference("long", 0.0, None), (None, "unavailable"))


class ExchangeOrderIdempotencyTests(unittest.TestCase):
    def test_duplicate_persistence_for_same_exchange_order_returns_existing_position(self):
        store = Store(Path(tempfile.mkdtemp()) / "orders.sqlite3")
        kwargs = dict(strategy="trend", inst="BTC-USDT-SWAP", side="long", mode="live",
                      notional=20.0, contracts=2.0, entry=100.0, stop=95.0,
                      tp=None, reason="test", entry_order_id="exchange-order-42",
                      exchange_pos_id="exchange-position-42")
        first = store.add_position(22, **kwargs)
        second = store.add_position(22, **kwargs)
        self.assertEqual(first, second)
        self.assertEqual(len(store.open_positions(22)), 1)
        self.assertEqual(store.position_by_order_id(22, "exchange-order-42")["id"], first)


class StarsStoreTests(unittest.TestCase):
    def test_subscription_activation_is_idempotent_and_extends(self):
        store = Store(Path(tempfile.mkdtemp()) / "bot.sqlite3")
        now = 1_800_000_000
        self.assertTrue(store.activate_star_subscription(7, "charge-1", "okx_quant_pro_30d", "XTR", 350, now_ts=now))
        self.assertFalse(store.activate_star_subscription(7, "charge-1", "okx_quant_pro_30d", "XTR", 350, now_ts=now + 100))
        first = store.subscription(7, now_ts=now + 1)
        self.assertEqual(first["expires_ts"], now + 30 * 86400)
        self.assertTrue(store.activate_star_subscription(7, "charge-2", "okx_quant_pro_30d", "XTR", 350, now_ts=now + 10))
        extended = store.subscription(7, now_ts=now + 20)
        self.assertEqual(extended["expires_ts"], now + 60 * 86400)
        self.assertTrue(store.has_payment_charge("charge-1"))

    def test_users_with_pending_orders_are_found_even_when_not_active(self):
        store = Store(Path(tempfile.mkdtemp()) / "pending.sqlite3")
        store.set(41, consent_ts=1, consent_ver="old-disclaimer", paused=1)
        store.meta_set("pending_order:41", '{"inst":"BTC-USDT-SWAP","cl_ord_id":"id"}')
        users = store.users_with_pending_orders("new-disclaimer")
        self.assertEqual([u["tg_id"] for u in users], [41])

    def test_open_positions_are_managed_after_disclaimer_version_changes(self):
        store = Store(Path(tempfile.mkdtemp()) / "positions.sqlite3")
        store.set(42, consent_ts=1, consent_ver="old-disclaimer", paused=1)
        store.add_position(42, strategy="trend", inst="BTC-USDT-SWAP", side="long",
                           mode="live", notional=20, contracts=1, entry=100,
                           stop=95, tp=None, reason="existing managed position")
        users = store.users_with_open_positions("new-disclaimer")
        self.assertEqual([u["tg_id"] for u in users], [42])

    def test_only_latest_paid_charge_can_be_refunded_and_entitlement_is_revoked(self):
        store = Store(Path(tempfile.mkdtemp()) / "refund.sqlite3")
        now = 1_800_000_000
        self.assertTrue(store.activate_star_subscription(9, "old-charge", "okx_quant_pro_30d", "XTR", 350, now_ts=now))
        self.assertTrue(store.activate_star_subscription(9, "latest-charge", "okx_quant_pro_30d", "XTR", 350, now_ts=now + 10))
        self.assertFalse(store.mark_payment_refunded(9, "old-charge", now_ts=now + 20))
        self.assertTrue(store.mark_payment_refunded(9, "latest-charge", now_ts=now + 20))
        self.assertFalse(store.mark_payment_refunded(9, "latest-charge", now_ts=now + 30))
        self.assertIsNone(store.subscription(9, now_ts=now + 31))
        self.assertEqual(store.payment_charge(9, "latest-charge")["status"], "refunded")

    def test_only_latest_paid_charge_can_be_refunded_and_entitlement_is_revoked(self):
        store = Store(Path(tempfile.mkdtemp()) / "refund.sqlite3")
        now = 1_800_000_000
        self.assertTrue(store.activate_star_subscription(9, "old-charge", "okx_quant_pro_30d", "XTR", 350, now_ts=now))
        self.assertTrue(store.activate_star_subscription(9, "latest-charge", "okx_quant_pro_30d", "XTR", 350, now_ts=now + 10))
        self.assertFalse(store.mark_payment_refunded(9, "old-charge", now_ts=now + 20))
        self.assertTrue(store.mark_payment_refunded(9, "latest-charge", now_ts=now + 20))
        self.assertFalse(store.mark_payment_refunded(9, "latest-charge", now_ts=now + 30))
        self.assertIsNone(store.subscription(9, now_ts=now + 31))
        self.assertEqual(store.payment_charge(9, "latest-charge")["status"], "refunded")



class CapitalAllocationStoreTests(unittest.TestCase):
    def test_allocation_increase_rebases_equity_baselines_not_trade_pnl(self):
        store = Store(Path(tempfile.mkdtemp()) / "capital.sqlite3")
        now = int(time.time())
        today = time.strftime("%Y-%m-%d", time.gmtime(now))
        store.set(101, amount=10.0, day_ts=today, day_start_equity=10.5, peak_equity=12.0)
        old, new, delta = store.adjust_allocation(101, 15.0, now_ts=now)
        user = store.user(101)
        self.assertEqual((old, new, delta), (10.0, 15.0, 5.0))
        self.assertAlmostEqual(user["day_start_equity"], 15.5)
        self.assertAlmostEqual(user["peak_equity"], 17.0)
        self.assertEqual(user["amount"], 15.0)

    def test_allocation_change_does_not_rebase_a_previous_utc_day(self):
        store = Store(Path(tempfile.mkdtemp()) / "capital-old-day.sqlite3")
        now = int(time.time())
        store.set(102, amount=10.0, day_ts="2000-01-01", day_start_equity=9.0, peak_equity=13.0)
        store.adjust_allocation(102, 15.0, now_ts=now)
        user = store.user(102)
        self.assertAlmostEqual(user["day_start_equity"], 9.0)
        self.assertAlmostEqual(user["peak_equity"], 18.0)




class ContractSizingTests(unittest.TestCase):
    def test_minimum_contracts_rounds_up_to_lot_increment(self):
        self.assertEqual(okx_client.minimum_contracts("0.015", "0.01"), 0.02)
        self.assertEqual(okx_client.minimum_contracts("0.02", "0.01"), 0.02)

    def test_contract_conversion_never_returns_less_than_executable_minimum(self):
        self.assertEqual(okx_client.contracts_for(1.99, 100.0, 1.0, 0.01, 0.015), 0.0)
        self.assertAlmostEqual(okx_client.contracts_for(2.00, 100.0, 1.0, 0.01, 0.015), 0.02)

    def test_invalid_contract_metadata_fails_closed(self):
        self.assertEqual(okx_client.minimum_contracts(0.01, 0.0), 0.0)
        self.assertEqual(okx_client.contracts_for(10.0, 100.0, 1.0, 0.0, 0.01), 0.0)


if __name__ == "__main__":
    unittest.main()


class UnifiedCapitalControlTests(unittest.TestCase):
    def test_new_total_is_absolute_and_rebases_only_its_difference(self):
        store = Store(Path(tempfile.mkdtemp()) / "capital-unified.sqlite3")
        now = int(time.time())
        today = time.strftime("%Y-%m-%d", time.gmtime(now))
        store.set(301, amount=10.0, day_ts=today, day_start_equity=10.0, peak_equity=12.0)
        old, new, delta = store.adjust_allocation(301, 15.0, now_ts=now)
        self.assertEqual((old, new, delta), (10.0, 15.0, 5.0))
        self.assertEqual(store.user(301)["amount"], 15.0)


class UnifiedCapitalControlTests(unittest.TestCase):
    def test_new_total_is_absolute_and_rebases_only_the_difference(self):
        store = Store(Path(tempfile.mkdtemp()) / "capital-unified.sqlite3")
        now = int(time.time())
        today = time.strftime("%Y-%m-%d", time.gmtime(now))
        store.set(301, amount=10.0, day_ts=today, day_start_equity=10.0, peak_equity=12.0)
        old, new, delta = store.adjust_allocation(301, 15.0, now_ts=now)
        self.assertEqual((old, new, delta), (10.0, 15.0, 5.0))
        self.assertEqual(store.user(301)["amount"], 15.0)
