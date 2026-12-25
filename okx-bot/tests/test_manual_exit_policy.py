import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())

import engine
from marketdata import Candle
from store import Store

DAY = 86_400_000
INST = "BTC-USDT-SWAP"


class Notes:
    def __init__(self):
        self.messages = []

    async def __call__(self, uid, message):
        self.messages.append((uid, message))


class FakeMD:
    def __init__(self, candles, price):
        self.daily = candles
        self.price = price

    async def last_price(self, inst):
        return self.price

    async def candles(self, inst, bar="1D", limit=120):
        return self.daily if bar == "1D" else []


class AlwaysExitStrategy:
    id = "probe"
    bar = "1D"
    max_hold_ms = 0

    def exit_for(self, side, entry_ts, entry, candles):
        return True, "test strategy exit"


class ManualExitPolicyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "bot.sqlite3")
        self.notes = Notes()
        self.uid = 901
        self.now_ms = int(time.time() * 1000)
        self.opened_ms = self.now_ms - 2 * DAY
        self.store.set(self.uid, lang="en", mode="live", connected=1, exit_policy="manual")
        self.position_id = self.store.add_position(
            self.uid,
            strategy="probe",
            inst=INST,
            side="long",
            mode="live",
            notional=100.0,
            contracts=1.0,
            entry=100.0,
            stop=90.0,
            tp=None,
            reason="manual-exit test",
            exchange_pos_id="position-1",
            opened_ts_ms=self.opened_ms,
        )
        self.exchange_position = {
            "instId": INST,
            "pos": "1",
            "posSide": "long",
            "posId": "position-1",
        }
        self.md = FakeMD(
            [Candle(self.opened_ms + DAY, 100.0, 101.0, 97.0, 98.0, 1000.0)],
            price=98.0,
        )

    async def _run_management(self, policy):
        self.store.set(self.uid, exit_policy=policy)
        with (
            mock.patch.dict(engine.REGISTRY, {"probe": AlwaysExitStrategy()}),
            mock.patch.object(
                engine.okx, "open_positions",
                new=AsyncMock(return_value=[self.exchange_position]),
            ),
            mock.patch.object(engine, "_watch_stop", new=AsyncMock(return_value=False)) as watch,
            mock.patch.object(engine, "_ratchet_stop", new=AsyncMock()) as ratchet,
            mock.patch.object(engine, "_close_live_managed", new=AsyncMock(return_value=True)) as close,
        ):
            await engine.manage_positions(
                self.store, self.md, self.notes, self.store.user(self.uid), live=True
            )
        return watch, ratchet, close

    async def test_manual_mode_defers_strategy_exit_and_keeps_stop_watchdog_active(self):
        watch, ratchet, close = await self._run_management("manual")

        self.assertEqual(len(self.store.open_positions(self.uid)), 1)
        close.assert_not_awaited()
        watch.assert_awaited_once()
        ratchet.assert_awaited_once()
        self.assertEqual(
            self.store.meta_get(f"manual_exit_pending:{self.position_id}"),
            "test strategy exit",
        )
        self.assertTrue(any("manual control" in text.lower() for _, text in self.notes.messages))

    async def test_default_auto_mode_keeps_existing_strategy_exit_behavior(self):
        self.store.set(self.uid, exit_policy="auto")
        watch, ratchet, close = await self._run_management("auto")

        close.assert_awaited_once()
        self.assertFalse(self.store.meta_get(f"manual_exit_pending:{self.position_id}"))
        self.assertEqual(len(self.store.open_positions(self.uid)), 1)  # the mocked OKX close awaits reconciliation

    async def test_policy_is_manual_only_for_live_positions(self):
        self.assertTrue(engine.manual_exit_enabled({"exit_policy": "manual"}, {"mode": "live"}))
        self.assertFalse(engine.manual_exit_enabled({"exit_policy": "manual"}, {"mode": "paper"}))
        self.assertFalse(engine.manual_exit_enabled({"exit_policy": "auto"}, {"mode": "live"}))
        self.assertFalse(engine.manual_exit_enabled({}, {"mode": "live"}))

    async def test_manual_exit_notice_is_deduplicated(self):
        pos = self.store.open_positions(self.uid)[0]
        await engine._record_manual_exit(
            self.store, self.notes, self.store.user(self.uid), pos, 98.0, "strategy exit"
        )
        await engine._record_manual_exit(
            self.store, self.notes, self.store.user(self.uid), pos, 98.0, "strategy exit"
        )
        self.assertEqual(len(self.notes.messages), 1)
        self.assertEqual(
            self.store.meta_get(f"manual_exit_pending:{self.position_id}"),
            "strategy exit",
        )

    async def test_profit_notice_only_fires_once_after_pending_exit_is_indicatively_green(self):
        pos = self.store.open_positions(self.uid)[0]
        self.store.meta_set(f"manual_exit_pending:{self.position_id}", "strategy exit")
        await engine._manual_exit_profit_notice(
            self.store, self.notes, self.store.user(self.uid), pos, 102.0
        )
        await engine._manual_exit_profit_notice(
            self.store, self.notes, self.store.user(self.uid), pos, 103.0
        )
        self.assertEqual(len(self.notes.messages), 1)
        self.assertTrue(self.store.meta_get(f"manual_exit_green:{self.position_id}"))
        self.assertEqual(len(self.store.open_positions(self.uid)), 1)

    async def test_no_positive_exit_notice_after_manual_okx_close(self):
        pos = self.store.open_positions(self.uid)[0]
        self.store.meta_set(f"manual_exit_pending:{self.position_id}", "strategy exit")
        md = FakeMD(self.md.daily, price=110.0)
        with (
            mock.patch.object(engine.okx, "open_positions", new=AsyncMock(return_value=[])),
            mock.patch.object(engine, "_reconcile_live_position", new=AsyncMock(return_value=True)),
            mock.patch.object(engine, "_manual_exit_profit_notice", new=AsyncMock()) as notice,
        ):
            await engine.manage_positions(
                self.store, md, self.notes, self.store.user(self.uid), live=True
            )
        notice.assert_not_awaited()

    async def test_store_defaults_existing_accounts_to_automatic(self):
        fresh = Store(Path(tempfile.mkdtemp()) / "migration.sqlite3")
        user = fresh.user(123)
        self.assertEqual(user["exit_policy"], "auto")
        fresh.set(123, exit_policy="manual")
        self.assertEqual(fresh.user(123)["exit_policy"], "manual")


if __name__ == "__main__":
    unittest.main()
