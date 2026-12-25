import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())

import forward_paper
from marketdata import Candle
from store import Store
from strategies.base import Signal

HOUR_MS = 3_600_000
DAY_MS = 86_400_000
BTC = "BTC-USDT-SWAP"


class FakeMD:
    def __init__(self):
        self.prices = {
            BTC: 100.0,
            "BTC-USDT": 98.5,
            "ETH-USDT": 98.5,
            "SOL-USDT": 98.5,
        }
        self.hourly = {}

    async def last_price(self, inst):
        return self.prices[inst]

    async def candles(self, inst, bar="1D", limit=120):
        if bar == "1H":
            return self.hourly.get(inst, [])
        return []

    async def spot_instrument(self, inst):
        return {"minSz": 0.001, "lotSz": 0.001, "tickSz": 0.01, "base": inst.split("-")[0]}


def decision():
    return SimpleNamespace(
        strategies=["trend", "lottery"],
        weights={"trend": 0.50, "lottery": 0.08},
        btc_bias=1,
        market_state="uptrend",
        risk_scale=1.0,
    )


class ForwardPaperFlushTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_shot_runner_can_wait_for_the_background_observer(self):
        import engine
        previous = engine._FORWARD_PAPER_TASK
        finished = asyncio.Event()

        async def observer():
            await asyncio.sleep(0)
            finished.set()

        try:
            engine._FORWARD_PAPER_TASK = asyncio.create_task(observer())
            await engine.await_forward_paper()
            self.assertTrue(finished.is_set())
            self.assertTrue(engine._FORWARD_PAPER_TASK.done())
        finally:
            engine._FORWARD_PAPER_TASK = previous


class ForwardPaperTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "forward.sqlite3")
        self.md = FakeMD()
        self.now_ms = 1_800_000_000_000
        self.trend = Signal(
            "trend", BTC, "long", 100.0, 95.0, None,
            "55-day breakout", self.now_ms - DAY_MS - 60_000,
        )
        self.pro = Signal(
            "momentum4h", BTC, "long", 100.0, 95.0, None,
            "4H momentum", self.now_ms - 4 * HOUR_MS - 60_000,
        )

    async def test_three_independent_books_open_virtual_positions(self):
        summaries = await forward_paper.update(
            self.store,
            self.md,
            {"trend": [self.trend], "momentum4h": [self.pro], "lottery": []},
            decision(),
            self.now_ms,
        )
        state = forward_paper._load_state(self.store)
        self.assertEqual(set(summaries), set(forward_paper.BOOK_NAMES) | {"auto_full"})
        self.assertEqual(summaries["auto_full"]["allocation_usdt"], 1000.0)
        self.assertIn("Patient spot sleeve", summaries["auto_full"]["portfolio_scope"])
        self.assertEqual(len(state["books"]["auto_ohlcv"]["open"]), 1)
        self.assertEqual(len(state["books"]["trend_only"]["open"]), 1)
        self.assertEqual(len(state["books"]["pro_4h"]["open"]), 1)
        self.assertTrue(all(
            pos["paper_only"]
            for book in state["books"].values()
            for pos in book["open"]
        ))
        self.assertEqual(summaries["trend_only"]["allocation_usdt"], 1000.0)
        self.assertGreater(
            state["books"]["trend_only"]["open"][0]["notional"],
            state["books"]["auto_ohlcv"]["open"][0]["notional"],
        )

    async def test_hourly_stop_closes_the_virtual_position_and_books_costs(self):
        await forward_paper.update(
            self.store, self.md,
            {"trend": [self.trend], "momentum4h": [], "lottery": []},
            decision(), self.now_ms,
        )
        state = forward_paper._load_state(self.store)
        opened = state["books"]["trend_only"]["open"][0]
        first_hour = ((opened["opened_ts"] + HOUR_MS - 1) // HOUR_MS) * HOUR_MS
        self.md.hourly[BTC] = [
            Candle(first_hour, 100.0, 101.0, 90.0, 94.0, 1_000.0)
        ]
        now = self.now_ms + forward_paper.UPDATE_INTERVAL_MS
        summaries = await forward_paper.update(
            self.store, self.md, {}, decision(), now
        )
        state = forward_paper._load_state(self.store)
        book = state["books"]["trend_only"]
        self.assertEqual(book["open"], [])
        self.assertEqual(len(book["closed"]), 1)
        closed = book["closed"][0]
        self.assertEqual(closed["exit_reason"], "stop loss")
        self.assertEqual(closed["exit"], 95.0)
        self.assertGreater(closed["execution_cost"], 0)
        self.assertLess(closed["net_pnl"], 0)
        self.assertEqual(summaries["trend_only"]["closed_trades"], 1)

    async def test_stale_signal_is_not_opened(self):
        stale = Signal(
            "trend", BTC, "long", 100.0, 95.0, None,
            "stale breakout", self.now_ms - DAY_MS - 20 * HOUR_MS,
        )
        await forward_paper.update(
            self.store, self.md,
            {"trend": [stale], "momentum4h": [], "lottery": []},
            decision(), self.now_ms,
        )
        state = forward_paper._load_state(self.store)
        for book in state["books"].values():
            self.assertEqual(book["open"], [])

    async def test_forward_update_is_throttled_to_five_minutes(self):
        await forward_paper.update(self.store, self.md, {}, decision(), self.now_ms)
        self.assertFalse(forward_paper.is_due(
            self.store, self.now_ms + forward_paper.UPDATE_INTERVAL_MS - 1
        ))
        self.assertTrue(forward_paper.is_due(
            self.store, self.now_ms + forward_paper.UPDATE_INTERVAL_MS
        ))

    async def test_mark_to_market_records_unrealized_pnl_and_drawdown(self):
        await forward_paper.update(
            self.store, self.md,
            {"trend": [self.trend], "momentum4h": [], "lottery": []},
            decision(), self.now_ms,
        )
        self.md.prices[BTC] = 94.0
        now = self.now_ms + forward_paper.UPDATE_INTERVAL_MS
        summaries = await forward_paper.update(
            self.store, self.md, {}, decision(), now
        )
        row = summaries["trend_only"]
        self.assertLess(row["unrealized_pnl_usdt"], 0.0)
        self.assertLess(row["current_equity_usdt"], 1000.0)
        self.assertGreater(row["max_marked_equity_drawdown_pct"], 0.0)
        self.assertEqual(row["open_positions"], 1)

    async def test_missing_mark_price_does_not_replace_the_last_equity_mark(self):
        await forward_paper.update(
            self.store, self.md,
            {"trend": [self.trend], "momentum4h": [], "lottery": []},
            decision(), self.now_ms,
        )
        state_before = forward_paper._load_state(self.store)
        peak_before = state_before["books"]["trend_only"]["peak_equity"]
        self.md.prices.pop(BTC)
        now = self.now_ms + forward_paper.UPDATE_INTERVAL_MS
        summaries = await forward_paper.update(
            self.store, self.md, {}, decision(), now
        )
        state_after = forward_paper._load_state(self.store)
        self.assertIsNone(summaries["trend_only"]["unrealized_pnl_usdt"])
        self.assertEqual(state_after["books"]["trend_only"]["peak_equity"], peak_before)

    def test_lifetime_metrics_survive_more_than_500_closed_trades(self):
        book = forward_paper._new_state()["books"]["trend_only"]
        expected = 0.0
        base = self.now_ms
        for i in range(505):
            pos = {
                "trade_id": f"trend:{i}", "candidate": "trend_only", "strategy": "trend",
                "inst": BTC, "side": "long", "entry": 100.0, "stop": 95.0, "tp": None,
                "notional": 100.0, "opened_ts": base + i * 1_000,
                "funding_events": 0, "funding_paid": 0.0,
            }
            book["open"].append(pos)
            exit_price = 101.0 if i % 2 else 99.0
            expected += (0.86 if i % 2 else -1.14)
            forward_paper._finish_trade(book, pos, exit_price, base + (i + 1) * 1_000, "test")
        summary = forward_paper._summary("trend_only", book, base + 1_000_000, None, None)
        self.assertEqual(len(book["closed"]), 500)
        self.assertEqual(summary["recent_closed_trades"], 500)
        self.assertEqual(summary["closed_trades"], 505)
        self.assertAlmostEqual(summary["realized_net_pnl_usdt"], expected, places=6)
        self.assertEqual(summary["statistics_scope"], "since_observer_start")

    def test_legacy_state_migration_rebuilds_totals_from_trade_snapshots(self):
        legacy = forward_paper._new_state()
        legacy["version"] = 1
        legacy_book = legacy["books"]["trend_only"]
        legacy_book["closed"] = [{
            "trade_id": "trend:legacy-1", "net_pnl": 2.5, "exit_ts": self.now_ms,
        }]
        self.store.meta_set(forward_paper.STATE_KEY, json.dumps(legacy))
        self.store.record_research_snapshot(
            self.now_ms, "paper_forward_trade", BTC, "trend:legacy-2",
            {"trade_id": "trend:legacy-2", "candidate": "trend_only", "event": "closed", "net_pnl": -1.0, "exit_ts": self.now_ms + 1},
        )
        migrated = forward_paper._load_state(self.store)
        stats = migrated["books"]["trend_only"]["stats"]
        self.assertEqual(migrated["version"], forward_paper.STATE_VERSION)
        self.assertEqual(stats["closed_trade_count"], 2)
        self.assertAlmostEqual(stats["realized_net_pnl_usdt"], 1.5)
        self.assertEqual(stats["history_basis"], "available_one_year_forward_snapshots")

    def test_report_is_read_only_and_labels_books_as_paper_only(self):
        report = forward_paper.report(self.store)
        self.assertEqual(set(report), set(forward_paper.BOOK_NAMES) | {"auto_full"})
        self.assertTrue(all(row["paper_only"] for row in report.values()))
        self.assertFalse(hasattr(forward_paper, "place_market"))


    def test_auto_full_candidates_include_every_selected_perpetual_sleeve(self):
        selected = ["trend", "lottery", "momentum4h", "copy", "grid", "patient"]
        weights = {"trend": 0.30, "lottery": 0.08, "momentum4h": 0.05,
                   "copy": 0.25, "grid": 0.12, "patient": 0.10}
        signals = {sid: [object()] for sid in selected}
        d = SimpleNamespace(strategies=selected, weights=weights)
        rows = dict(forward_paper._candidate_rows("auto_full_perps", signals, d))
        self.assertEqual(set(rows), {"trend", "lottery", "momentum4h", "copy", "grid"})
        self.assertNotIn("patient", rows)
        self.assertAlmostEqual(rows["copy"], 0.25)
        self.assertAlmostEqual(rows["grid"], 0.12)

    def test_state_v2_migration_adds_new_books_without_losing_old_ledgers(self):
        state = forward_paper._new_state()
        state["version"] = 2
        old_trade = {"trade_id": "trend:kept", "net_pnl": 4.0, "exit_ts": self.now_ms}
        state["books"]["trend_only"]["closed"] = [old_trade]
        self.store.meta_set(forward_paper.STATE_KEY, json.dumps(state))
        migrated = forward_paper._load_state(self.store)
        self.assertEqual(migrated["version"], 3)
        self.assertEqual(migrated["books"]["trend_only"]["closed"], [old_trade])
        self.assertEqual(set(migrated["books"]), set(forward_paper.BOOK_NAMES))
        self.assertEqual(migrated["books"]["auto_full_perps"]["closed"], [])

    def test_patient_cooldown_state_survives_forward_book_reload(self):
        state = forward_paper._new_state()
        book = state["books"]["patient_spot"]
        book["patient_last_buy"] = {"BTC-USDT": self.now_ms}
        book["patient_next_id"] = 8
        book["patient_realized"] = 2.25
        self.store.meta_set(forward_paper.STATE_KEY, json.dumps(state))
        loaded = forward_paper._load_state(self.store)["books"]["patient_spot"]
        self.assertEqual(loaded["patient_last_buy"]["BTC-USDT"], self.now_ms)
        self.assertEqual(loaded["patient_next_id"], 8)
        self.assertAlmostEqual(loaded["patient_realized"], 2.25)

    def test_copy_lead_missing_snapshot_never_means_lead_closed(self):
        pos = {"reason": "copy:leader-1:sub-22", "opened_ts": self.now_ms}
        self.assertFalse(forward_paper._copy_lead_closed(self.store, pos))
        self.store.record_research_snapshot(
            self.now_ms + 1, "copy_leader_positions", "leader-1", "bucket-1",
            {"lookup_status": "success", "observed_at": self.now_ms + 1,
             "positions": [{"subPosId": "sub-22"}]},
        )
        self.assertFalse(forward_paper._copy_lead_closed(self.store, pos))
        # Only a later successful response with an empty positions list closes the copy.
        self.store.record_research_snapshot(
            self.now_ms + 2, "copy_leader_positions", "leader-1", "bucket-2",
            {"lookup_status": "success", "observed_at": self.now_ms + 2, "positions": []},
        )
        self.assertTrue(forward_paper._copy_lead_closed(self.store, pos))

    async def test_grid_book_uses_gridbot_path_and_fill_costs(self):
        import gridbot
        width, count = 0.10, 25
        lo, hi, stop = gridbot.levels(100.0, width)
        sig = Signal("grid", BTC, "short", 100.0, stop, None,
                     f"grid:{width:.5f}:{count}", self.now_ms - DAY_MS - 60_000)
        d = SimpleNamespace(
            strategies=["grid"], weights={"grid": 0.12}, btc_bias=-1,
            market_state="downtrend", risk_scale=1.0,
        )
        opened = await forward_paper._open_signals(
            forward_paper._new_state()["books"]["grid_only"], "grid_only",
            {"grid": [sig]}, d, self.md, self.now_ms, store=self.store,
        )
        self.assertEqual(len(opened), 1)
        position = opened[0]
        self.assertAlmostEqual(position["grid"]["lo"], lo)
        self.assertAlmostEqual(position["grid"]["hi"], hi)
        self.assertGreater(position["margin"], gridbot.MIN_MARGIN_USDT)

        book = forward_paper._new_state()["books"]["grid_only"]
        book["open"].append(position)
        first_hour = ((self.now_ms + HOUR_MS - 1) // HOUR_MS) * HOUR_MS
        self.md.hourly[BTC] = [
            Candle(first_hour, 100.0, stop * 1.04, 99.0, stop * 1.02, 1_000.0)
        ]
        closed = await forward_paper._manage_open(book, self.md, first_hour + HOUR_MS, store=self.store)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["exit_reason"], "grid stop")
        self.assertEqual(closed[0]["execution_cost"], 0.0)  # included in gridbot's simulated cell fills
        self.assertNotEqual(closed[0]["grid_net_fraction"], 0.0)

    async def test_patient_spot_only_exits_at_profit_target_and_charges_both_fees(self):
        import patient
        hourly = [
            Candle(self.now_ms - (24-i) * HOUR_MS, 100.0, 100.2, 99.8, 100.0, 1_000.0)
            for i in range(24)
        ]
        self.md.hourly["BTC-USDT"] = hourly
        self.md.hourly["ETH-USDT"] = hourly
        self.md.hourly["SOL-USDT"] = hourly
        book = forward_paper._new_state()["books"]["patient_spot"]
        d = SimpleNamespace(strategies=["patient"], weights={"patient": 0.10}, market_state="uptrend")
        opened = await forward_paper._open_patient(book, self.md, d, self.now_ms)
        self.assertEqual(len(opened), 1)
        lot = opened[0]
        self.assertAlmostEqual(lot["notional"], 24.0)  # 12% of the $200 Patient budget base
        self.assertGreater(lot["target"], lot["entry"])
        self.assertIsNone(lot["stop"])

        # A normal move that does not touch the target must never liquidate the lot.
        self.md.hourly["BTC-USDT"] = hourly + [
            Candle(self.now_ms, lot["entry"], lot["entry"] * 1.005,
                   lot["entry"] * 0.995, lot["entry"] * 1.002, 1_000.0)
        ]
        self.assertEqual(await forward_paper._manage_patient_open(book, self.md, self.now_ms + HOUR_MS), [])
        # The lot closes only when an hourly high reaches the rounded-up target.
        self.md.hourly["BTC-USDT"].append(
            Candle(self.now_ms + HOUR_MS, lot["entry"], lot["target"] + 0.01,
                   lot["entry"] * 0.99, lot["target"], 1_000.0)
        )
        closed = await forward_paper._manage_patient_open(book, self.md, self.now_ms + 2 * HOUR_MS)
        self.assertEqual(len(closed), 1)
        self.assertGreater(closed[0]["net_pnl"], 0.0)
        self.assertGreater(closed[0]["execution_cost"], 0.0)


if __name__ == "__main__":
    unittest.main()
