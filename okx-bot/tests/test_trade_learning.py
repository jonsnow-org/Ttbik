import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())

import patient
import regime
import trade_learning
import engine
from marketdata import Candle
from store import Store


NOW = 1_800_000_000_000
DAY = 86_400_000


def add_closed(store, uid, strategy, mode, index, pnl, notional=100.0):
    opened = NOW - (index + 2) * 60_000
    pos = store.add_position(
        uid, strategy=strategy, inst=f"{strategy}-{index}-USDT-SWAP",
        side="long", mode=mode, notional=notional, contracts=None,
        entry=100.0, stop=95.0, tp=None, reason="learning-test",
        opened_ts_ms=opened,
    )
    store.close_position(pos, 100.0 + pnl, pnl, "test", exit_ts_ms=NOW - (index + 1) * 60_000)


class TradeLearningTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "learning.sqlite3")
        self.uid = 17

    def test_manual_strategy_risk_only_reduces_after_minimum_realized_sample(self):
        for i in range(11):
            add_closed(self.store, self.uid, "trend", "live", i, -1.0)
        self.assertEqual(trade_learning.strategy_risk_scale(self.store, self.uid, "live", "trend", NOW), 1.0)
        add_closed(self.store, self.uid, "trend", "live", 11, -1.0)
        self.assertLessEqual(trade_learning.strategy_risk_scale(self.store, self.uid, "live", "trend", NOW), 0.70)

    def test_paper_and_live_ledgers_and_users_never_mix(self):
        for i in range(12):
            add_closed(self.store, self.uid, "trend", "paper", i, -1.0)
            add_closed(self.store, self.uid + 1, "trend", "live", i, 3.0)
        self.assertLess(trade_learning.strategy_risk_scale(self.store, self.uid, "paper", "trend", NOW), 1.0)
        self.assertEqual(trade_learning.strategy_risk_scale(self.store, self.uid, "live", "trend", NOW), 1.0)
        self.assertEqual(trade_learning.strategy_risk_scale(self.store, self.uid + 1, "live", "trend", NOW), 1.0)

    def test_adaptive_auto_cuts_weak_sleeve_and_rewards_a_proven_peer_within_caps(self):
        for i in range(12):
            add_closed(self.store, self.uid, "trend", "paper", i, -1.0)
        for i in range(20):
            add_closed(self.store, self.uid, "copy", "paper", i, 2.0)
        decision = SimpleNamespace(
            strategies=["trend", "copy"],
            weights={"trend": 0.40, "copy": 0.20},
            why_ar="التوزيع: اختبار",
            why_en="Allocation: test",
        )
        before = dict(decision.weights)
        adjusted = trade_learning.adapt_auto_decision(self.store, self.uid, "paper", decision, NOW)
        self.assertLess(adjusted.weights["trend"], before["trend"])
        self.assertGreater(adjusted.weights["copy"], before["copy"])
        self.assertLessEqual(adjusted.weights["copy"], regime.BASE_WEIGHT["copy"])
        self.assertLessEqual(sum(adjusted.weights.values()), 0.80)
        self.assertEqual(decision.weights, before)

    def test_patient_spot_closes_are_learned_from_their_separate_ledger(self):
        state = {
            "lots": [],
            "closed": [{"inst": "BTC-USDT", "profit": -1.0, "cost": 10.0,
                        "buy_ts": NOW - 3 * DAY, "sell_ts": NOW - i * 60_000}
                       for i in range(1, 13)],
            "realized": -12.0, "next_id": 1, "last_buy": {},
        }
        self.store.meta_set(patient._key(self.uid, "paper"), json.dumps(state))
        self.assertLess(trade_learning.strategy_risk_scale(self.store, self.uid, "paper", "patient", NOW), 1.0)



    def test_estimated_exchange_settlement_is_excluded_from_learning(self):
        pos = self.store.add_position(
            self.uid, strategy="trend", inst="BTC-USDT-SWAP", side="long", mode="live",
            notional=100.0, contracts=1.0, entry=100.0, stop=95.0, tp=None,
            reason="learning-test",
        )
        self.store.close_position(
            pos, 95.0, -5.0, "closed on OKX; settlement not found", exit_ts_ms=NOW,
        )
        rows = trade_learning._collect(self.store, self.uid, "live", NOW)
        self.assertEqual(rows.get("trend", []), [])

    def test_report_keeps_paper_and_live_separate(self):
        add_closed(self.store, self.uid, "trend", "paper", 1, 1.0)
        report = trade_learning.report(self.store, self.uid, NOW)
        self.assertEqual(report["paper"]["strategies"][0]["strategy"], "trend")
        self.assertEqual(report["live"]["strategies"], [])


class AutoPatientEligibilityTests(unittest.TestCase):
    @staticmethod
    def strong_uptrend():
        rows = []
        start = NOW - 150 * DAY
        for i in range(150):
            close = 100.0 + i * 0.8
            rows.append(Candle(start + i * DAY, close - 0.2, close + 0.5, close - 0.5, close, 10_000.0))
        return rows

    def test_auto_keeps_patient_and_spot_grid_available_in_every_known_regime(self):
        up = regime.choose(self.strong_uptrend(), 1, 0, 0, 0)
        self.assertAlmostEqual(up.weights.get("patient", 0.0), 0.10)
        self.assertAlmostEqual(up.weights.get("spotgrid", 0.0), 0.15)
        down_rows = []
        start = NOW - 150 * DAY
        for i in range(150):
            close = 250.0 - i * 0.8
            down_rows.append(Candle(start + i * DAY, close + 0.2, close + 0.5, close - 0.5, close, 10_000.0))
        down = regime.choose(down_rows, 0, 0, 0, 0)
        self.assertEqual(down.market_state, "downtrend")
        self.assertAlmostEqual(down.weights.get("patient", 0.0), 0.075)
        self.assertAlmostEqual(down.weights.get("spotgrid", 0.0), 0.15)
        unknown = regime.choose([], 0, 0)
        self.assertEqual(unknown.weights, {})
        flat = [Candle(NOW - (120-i)*DAY, 100, 100.2, 99.8, 100, 1000) for i in range(120)]
        side = regime.choose(flat, 0, 0)
        self.assertAlmostEqual(side.weights.get("patient", 0.0), 0.075)
        self.assertAlmostEqual(side.weights.get("spotgrid", 0.0), 0.15)

    def test_small_account_removal_keeps_existing_sleeves_and_cash_cap(self):
        d = regime.choose(self.strong_uptrend(), 1, 0, 0, 0)
        trimmed = regime.without_patient(d)
        self.assertNotIn("patient", trimmed.weights)
        self.assertLessEqual(sum(trimmed.weights.values()), 0.80)


class ProfitLockTests(unittest.TestCase):
    def test_long_position_locks_break_even_then_half_r_then_one_r(self):
        from risk import profit_lock_level
        entry, stop = 100.0, 90.0
        self.assertAlmostEqual(profit_lock_level("long", entry, stop, 110.0, stop), 100.19)
        self.assertAlmostEqual(profit_lock_level("long", entry, stop, 115.0, stop), 105.19)
        self.assertAlmostEqual(profit_lock_level("long", entry, stop, 120.0, stop), 110.19)
        self.assertAlmostEqual(profit_lock_level("long", entry, stop, 125.0, stop), 115.19)
        self.assertAlmostEqual(profit_lock_level("long", entry, stop, 130.0, stop), 120.19)

    def test_short_position_lock_is_directionally_correct_and_never_widens(self):
        from risk import profit_lock_level
        self.assertAlmostEqual(profit_lock_level("short", 100.0, 110.0, 80.0, 110.0), 89.81)
        self.assertAlmostEqual(profit_lock_level("short", 100.0, 110.0, 75.0, 110.0), 84.81)
        self.assertAlmostEqual(profit_lock_level("short", 100.0, 110.0, 70.0, 110.0), 79.81)
        self.assertIsNone(profit_lock_level("short", 100.0, 110.0, 89.0, 90.0))
        self.assertIsNone(profit_lock_level("long", 100.0, 90.0, 109.0, 90.0))
        self.assertIsNone(profit_lock_level("long", 100.0, 90.0, 120.0, 111.0))




class AutoExecutionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    class DipMarket:
        async def last_price(self, inst):
            return 98.0

        async def candles(self, inst, bar="1H", limit=30):
            return [
                Candle(NOW - (30 - i) * 3_600_000, 100.0 if i < 29 else 98.0,
                       100.0 if i < 29 else 98.0, 100.0 if i < 29 else 98.0,
                       100.0 if i < 29 else 98.0, 1000.0)
                for i in range(30)
            ]

        async def spot_instrument(self, inst):
            return {"minSz": 0.0001, "lotSz": 0.000001, "tickSz": 0.01, "base": inst.split("-")[0]}

    @staticmethod
    def strong_uptrend():
        rows = []
        start = NOW - 150 * DAY
        for i in range(150):
            close = 100.0 + i * 0.8
            rows.append(Candle(start + i * DAY, close - 0.2, close + 0.5, close - 0.5, close, 10_000.0))
        return rows

    async def test_account_specific_auto_decision_keeps_shared_market_decision_immutable(self):
        store = Store(Path(tempfile.mkdtemp()) / "auto.sqlite3")
        decision = regime.choose(self.strong_uptrend(), 1, 0, 0, 0)
        original_weights = dict(decision.weights)
        user = {"tg_id": 89, "amount": 1000.0, "strategy": "auto1x"}
        adjusted = await engine.auto_decision_for_account(
            store, None, decision, {}, user, [], False, NOW,
        )
        self.assertGreater(adjusted.weights.get("patient", 0.0), 0.0)
        self.assertEqual(decision.weights, original_weights)

        small = await engine.auto_decision_for_account(
            store, None, decision, {}, {"tg_id": 90, "amount": 10.0, "strategy": "auto1x"}, [], False, NOW,
        )
        self.assertNotIn("patient", small.weights)
        self.assertEqual(decision.weights, original_weights)

    async def test_auto_patient_order_uses_only_its_assigned_sleeve(self):
        store = Store(Path(tempfile.mkdtemp()) / "patient-auto.sqlite3")
        messages = []

        async def notify(uid, message):
            messages.append((uid, message))

        user = {"tg_id": 91, "lang": "en", "amount": 1000.0}
        await patient.buy_step(
            store, self.DipMarket(), notify, user, False, NOW,
            allocation_amount=200.0,  # 10% account sleeve after Patient's 50% deployment cap
        )
        state = patient.load(store, 91, "paper")
        self.assertEqual(len(state["lots"]), 1)
        self.assertAlmostEqual(state["lots"][0]["cost"], 24.0)
        self.assertLessEqual(patient.deployed(state), 100.0)
        self.assertTrue(messages)


class ManualCardPositionProtectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_manual_card_position_gets_generic_profit_lock_without_a_registry_strategy(self):
        store = Store(Path(tempfile.mkdtemp()) / "manual.sqlite3")
        pos_id = store.add_position(
            44, strategy="manual", inst="BTC-USDT-SWAP", side="long", mode="paper",
            notional=100.0, contracts=None, entry=100.0, stop=90.0, tp=None,
            reason="signal card", opened_ts_ms=NOW - 60_000,
        )
        pos = store.open_positions(44)[0]
        await engine._ratchet_stop(
            store, None, None, {"tg_id": 44, "lang": "en"}, pos, None, [], False, 120.0,
        )
        updated = store.open_positions(44)[0]
        self.assertEqual(updated["id"], pos_id)
        self.assertAlmostEqual(updated["trail_stop"], 110.19)
