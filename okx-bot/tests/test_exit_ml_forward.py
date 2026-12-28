import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import exit_ml_forward
from marketdata import Candle
from store import Store

BAR_MS = 14_400_000
BASE_TS = 1_700_000_000_000
BTC = "BTC-USDT-SWAP"


class FakeMD:
    def __init__(self, candles):
        self.rows = {BTC: candles}
        self.calls = []

    async def candles(self, inst, bar="1D", limit=120):
        self.calls.append((inst, bar, limit))
        if bar != "4H":
            return []
        return self.rows.get(inst, [])


def make_bars(count=103, close=99.0, high=100.10):
    return [
        Candle(
            BASE_TS + i * BAR_MS,
            100.0,
            high,
            98.80,
            close,
            1_000.0 + i,
        )
        for i in range(count)
    ]


def pro_book(opened_ts=None, side="long", entry=100.0, stop=95.0):
    opened_ts = BASE_TS + 100 * BAR_MS + 1_000 if opened_ts is None else opened_ts
    return {
        "open": [{
            "trade_id": "pro_4h:momentum4h:BTC-USDT-SWAP:1700000000",
            "candidate": "pro_4h",
            "strategy": "momentum4h",
            "inst": BTC,
            "side": side,
            "entry": entry,
            "stop": stop,
            "opened_ts": opened_ts,
            "paper_only": True,
            "notional": 100.0,
        }]
    }


class ExitMLForwardObserverTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "exit-ml-forward.sqlite3")
        self.bars = make_bars()
        self.md = FakeMD(self.bars)
        self.book = pro_book()
        self.decision_now = self.bars[102].ts + BAR_MS

    async def test_collects_loss_decision_only_from_pro_paper_positions(self):
        before = copy.deepcopy(self.book)
        summary = await exit_ml_forward.update(
            self.store, self.md, self.book, self.decision_now
        )
        state = exit_ml_forward._load_state(self.store)
        decisions = self.store.research_snapshots(
            exit_ml_forward.DECISION_KIND, since_ts=0, limit=20
        )
        self.assertEqual(len(state["pending"]), 1)
        self.assertEqual(summary["pending_samples"], 1)
        self.assertEqual(summary["settled_samples"], 0)
        self.assertEqual(len(decisions), 1)
        payload = decisions[0]["payload"]
        self.assertEqual(payload["candidate"], "pro_4h")
        self.assertEqual(payload["dependence_group"], payload["trade_id"])
        self.assertEqual(payload["age"], 3)
        self.assertLess(payload["exit_now_return"], 0.0)
        self.assertEqual(len(payload["features"]), len(__import__("backtest.exit_ml", fromlist=["FEATURES"]).FEATURES))
        self.assertTrue(payload["paper_only"])
        self.assertFalse(payload["live_model_enabled"])
        self.assertEqual(self.book, before)

    async def test_same_trade_age_is_recorded_once(self):
        await exit_ml_forward.update(self.store, self.md, self.book, self.decision_now)
        await exit_ml_forward.update(self.store, self.md, self.book, self.decision_now + 1_000)
        state = exit_ml_forward._load_state(self.store)
        decisions = self.store.research_snapshots(
            exit_ml_forward.DECISION_KIND, since_ts=0, limit=20
        )
        self.assertEqual(len(state["pending"]), 1)
        self.assertEqual(len(decisions), 1)

    async def test_settles_after_exactly_twelve_future_closed_bars(self):
        await exit_ml_forward.update(self.store, self.md, self.book, self.decision_now)
        # The 12-bar window begins at the bar immediately after the decision candle.
        for i in range(103, 115):
            self.bars.append(Candle(
                BASE_TS + i * BAR_MS,
                99.0,
                100.50,   # reaches the cost-aware recovery target
                98.90,
                100.20,
                1_200.0,
            ))
        self.md.rows[BTC] = self.bars
        settle_now = self.bars[114].ts + BAR_MS
        summary = await exit_ml_forward.update(
            self.store, self.md, {"open": []}, settle_now
        )
        state = exit_ml_forward._load_state(self.store)
        settled = self.store.research_snapshots(
            exit_ml_forward.SAMPLE_KIND, since_ts=0, limit=20
        )
        self.assertEqual(state["pending"], {})
        self.assertEqual(summary["settled_samples"], 1)
        self.assertEqual(len(settled), 1)
        payload = settled[0]["payload"]
        self.assertEqual(payload["label"], 1)
        self.assertGreater(payload["wait_return"], payload["exit_now_return"])
        self.assertGreaterEqual(payload["future_bars"], 12)
        self.assertFalse(payload["live_model_enabled"])

    async def test_incomplete_future_window_expires_without_fabricated_label(self):
        await exit_ml_forward.update(self.store, self.md, self.book, self.decision_now)
        # Drop one candle from the 12-bar horizon; after the grace window it must be invalid, not labelled.
        for i in range(103, 115):
            if i == 108:
                continue
            self.bars.append(Candle(
                BASE_TS + i * BAR_MS, 99.0, 100.50, 98.90, 100.20, 1_200.0
            ))
        self.md.rows[BTC] = self.bars
        future_end = self.bars[102].ts + BAR_MS + 12 * BAR_MS
        now = future_end + exit_ml_forward.DATA_GAP_GRACE_MS + 1
        summary = await exit_ml_forward.update(self.store, self.md, {"open": []}, now)
        state = exit_ml_forward._load_state(self.store)
        settled = self.store.research_snapshots(exit_ml_forward.SAMPLE_KIND, since_ts=0, limit=20)
        invalid = self.store.research_snapshots(exit_ml_forward.INVALID_KIND, since_ts=0, limit=20)
        self.assertEqual(state["pending"], {})
        self.assertEqual(summary["invalid_samples"], 1)
        self.assertEqual(settled, [])
        self.assertEqual(len(invalid), 1)
        self.assertEqual(invalid[0]["payload"]["reason"], "incomplete_forward_candle_window")

    async def test_ignores_green_or_non_pro_positions(self):
        green_bars = make_bars(close=101.0, high=101.2)
        green_md = FakeMD(green_bars)
        now = green_bars[102].ts + BAR_MS
        result = await exit_ml_forward.update(self.store, green_md, pro_book(), now)
        self.assertEqual(result["pending_samples"], 0)

        other = pro_book()
        other["open"][0]["strategy"] = "trend"
        result = await exit_ml_forward.update(self.store, self.md, other, self.decision_now)
        self.assertEqual(result["pending_samples"], 0)

    async def test_public_data_gap_does_not_raise_or_modify_trade_book(self):
        self.md.rows[BTC] = []
        before = copy.deepcopy(self.book)
        result = await exit_ml_forward.update(
            self.store, self.md, self.book, self.decision_now
        )
        self.assertEqual(result["pending_samples"], 0)
        self.assertEqual(self.book, before)


if __name__ == "__main__":
    unittest.main()
