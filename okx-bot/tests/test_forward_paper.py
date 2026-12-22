import asyncio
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
        self.prices = {BTC: 100.0}
        self.hourly = {}

    async def last_price(self, inst):
        return self.prices[inst]

    async def candles(self, inst, bar="1D", limit=120):
        if bar == "1H":
            return self.hourly.get(inst, [])
        return []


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
        self.assertEqual(set(summaries), {"auto_ohlcv", "trend_only", "pro_4h"})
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

    def test_cumulative_statistics_survive_more_than_detail_history_limit(self):
        book = forward_paper._load_state(self.store)["books"]["trend_only"]
        for index in range(forward_paper.CLOSED_HISTORY_LIMIT + 100):
            pos = {
                "trade_id": f"trend:BTC:{index}",
                "side": "long",
                "entry": 100.0,
                "notional": 100.0,
                "opened_ts": self.now_ms,
                "funding_events": 0,
                "funding_paid": 0.0,
            }
            forward_paper._finish_trade(book, pos, 101.0, self.now_ms + index, "test")
        summary = forward_paper._summary("trend_only", book, self.now_ms, None, None)
        self.assertEqual(len(book["closed"]), forward_paper.CLOSED_HISTORY_LIMIT)
        self.assertEqual(summary["closed_trades"], forward_paper.CLOSED_HISTORY_LIMIT + 100)
        self.assertAlmostEqual(summary["realized_net_pnl_usdt"], (forward_paper.CLOSED_HISTORY_LIMIT + 100) * 0.86, places=5)
        self.assertEqual(summary["win_rate_pct"], 100.0)

    def test_legacy_state_marks_retained_history_as_partial_baseline(self):
        legacy = forward_paper._new_state()
        legacy["books"]["trend_only"]["closed"] = [{
            "exit_ts": self.now_ms,
            "net_pnl": 2.5,
        }]
        self.store.meta_set(forward_paper.STATE_KEY, __import__("json").dumps(legacy))
        migrated = forward_paper._load_state(self.store)["books"]["trend_only"]
        summary = forward_paper._summary("trend_only", migrated, self.now_ms, None, None)
        self.assertEqual(summary["closed_trades"], 1)
        self.assertEqual(summary["realized_net_pnl_usdt"], 2.5)
        self.assertEqual(summary["metrics_scope"], "legacy_retained_history_only")

    def test_report_is_read_only_and_labels_books_as_paper_only(self):
        report = forward_paper.report(self.store)
        self.assertEqual(set(report), {"auto_ohlcv", "trend_only", "pro_4h"})
        self.assertTrue(all(row["paper_only"] for row in report.values()))
        self.assertFalse(hasattr(forward_paper, "place_market"))


if __name__ == "__main__":
    unittest.main()
