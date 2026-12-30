import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["TELEGRAM_BOT_TOKEN"] = "x"
import bot
import engine
import okx_client
import ws_feed
from store import Store

INST = "BTC-USDT-SWAP"


def stop_row(**kw):
    return {"instId": INST, "side": "sell", "algoId": "a1", "state": "live", "slTriggerPx": "95", "sz": "2",
            "posSide": "net", "ordType": "conditional", **kw}


class MD:
    px = 100.0

    async def last_price(self, inst):
        return self.px

    async def instrument(self, inst):
        return {"tickSz": 0.1}

    async def candles(self, *a):
        return []


class Fake:
    """OKX as seen by the engine."""

    def __init__(self):
        self.position = [{"instId": INST, "pos": "2", "posSide": "net", "posId": "p1", "mgnMode": "isolated"}]
        self.algos, self.placed, self.closed = [], [], []
        self.position_error = self.algo_error = self.place_error = self.close_error = None
        self.place_lands = False

    async def open_positions(self, uid):
        if self.position_error:
            raise self.position_error
        return list(self.position)

    async def pending_algo_orders(self, uid, inst):
        if self.algo_error:
            raise self.algo_error
        return list(self.algos)

    async def place_stop(self, uid, inst, side, contracts, stop, mode, td, cl_id):
        self.placed.append((side, contracts, stop, mode, td, cl_id))
        if self.place_error:
            if self.place_lands:
                self.algos = [stop_row(algoId="landed")]
            raise self.place_error
        self.algos = [stop_row(algoId="new1")]
        return "new1"

    async def pos_mode(self, uid):
        return "net_mode"

    async def close_position(self, uid, inst, mode, side, expected_contracts=None, expected_position_id=None):
        if self.close_error:
            raise self.close_error
        self.closed.append(inst)
        self.position = []

    async def position_history(self, uid, inst):
        return [{"instId": INST, "posId": "p1", "direction": "long", "cTime": str(int(time.time() * 1000)),
                 "closeAvgPx": "94", "realizedPnl": "-1.2"}]


class WatchdogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.store.set(1, lang="en", connected=1, mode="live")
        self.store.add_position(1, strategy="manual", inst=INST, side="long", mode="live", notional=200.0, contracts=2.0,
                                entry=100.0, stop=95.0, tp=None, reason="x", exchange_pos_id="p1")
        self.okx, self.md, self.msgs = Fake(), MD(), []
        patcher = mock.patch.object(engine, "okx", self.okx)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def notify(self, uid, text):
        self.msgs.append(text)

    async def cycle(self):
        await engine.manage_positions(self.store, self.md, self.notify, self.store.user(1), True)

    def assert_untouched(self):
        self.assertEqual((self.okx.placed, self.okx.closed), ([], []))
        self.assertEqual(len(self.store.open_positions(1)), 1)
        self.assertEqual(self.msgs, [])

    async def test_valid_stop_is_a_no_op(self):
        for rows in ([stop_row()], [stop_row(sz="1"), stop_row(algoId="a2", sz="1")],
                     [stop_row(sz="", closeFraction="1")], [stop_row(ordType="move_order_stop", slTriggerPx="")]):
            self.okx.algos = rows
            await self.cycle()
            self.assert_untouched()

    async def test_missing_stop_is_restored_once_at_the_tracked_trail_stop(self):
        self.store.set_trail_stop(self.store.open_positions(1)[0]["id"], 97.04)
        await self.cycle()
        await self.cycle()
        self.assertEqual(len(self.okx.placed), 1)
        self.assertEqual(self.okx.placed[0][:5], ("long", 2.0, 97.0, "net_mode", "isolated"))
        self.assertEqual(self.store.open_positions(1)[0]["sl_ord_id"], "new1")
        self.assertEqual(self.okx.closed, [])
        self.assertEqual(len(self.msgs), 1)
        self.assertIn("restored", self.msgs[0])

    async def test_tp_only_or_wrong_side_or_partial_orders_do_not_count(self):
        self.okx.algos = [stop_row(slTriggerPx="", tpTriggerPx="120"), stop_row(side="buy"), stop_row(sz="1")]
        await self.cycle()
        self.assertEqual(len(self.okx.placed), 1)

    async def test_breached_stop_closes_immediately(self):
        self.md.px = 94.0
        await self.cycle()
        self.assertEqual((self.okx.placed, self.okx.closed), ([], [INST]))
        self.assertEqual(self.store.open_positions(1), [])
        self.assertTrue(any("closed the position to protect you" in m for m in self.msgs))

    async def test_invalid_tracked_stop_closes(self):
        self.store._db.execute("UPDATE positions SET stop=0")
        await self.cycle()
        self.assertEqual(self.okx.closed, [INST])

    async def test_rejected_replacement_closes(self):
        self.okx.place_error = okx_client.OkxError("stop_place_rejected 51278")
        await self.cycle()
        self.assertEqual(len(self.okx.placed), 2)
        self.assertEqual(self.okx.placed[0][5], self.okx.placed[1][5])      # same client id
        self.assertEqual(self.okx.closed, [INST])
        self.assertEqual(self.store.open_positions(1), [])

    async def test_lost_response_but_stop_landed_does_not_close(self):
        self.okx.place_error = okx_client.TransientOkxError("timeout")
        self.okx.place_lands = True
        await self.cycle()
        self.assertEqual((len(self.okx.placed), self.okx.closed), (1, []))
        self.assertEqual(self.store.open_positions(1)[0]["sl_ord_id"], "landed")

    async def test_unknown_placement_outcome_does_not_close(self):
        async def place(*a):
            self.okx.algo_error = okx_client.TransientOkxError("timeout")
            raise okx_client.TransientOkxError("timeout")
        self.okx.place_stop = place
        await self.cycle()
        self.assertEqual(self.okx.closed, [])
        self.assertIn("unconfirmed", self.msgs[0])

    async def test_failed_emergency_close_alerts_once_and_retries(self):
        self.md.px = 94.0
        self.okx.close_error = okx_client.OkxError("rejected")
        await self.cycle()
        await self.cycle()
        self.assertEqual(len([m for m in self.msgs if "Urgent" in m]), 1)
        self.okx.close_error = None
        await self.cycle()
        self.assertEqual(self.okx.closed, [INST])

    async def test_algo_query_failure_is_skipped(self):
        self.md.px = 94.0                                  # even a breached price must not close on an unknown state
        for error in (okx_client.TransientOkxError("timeout"), okx_client.OkxError("bad_json")):
            self.okx.algo_error = error
            await self.cycle()
            self.assert_untouched()

    async def test_position_query_failure_is_skipped(self):
        self.okx.position_error = okx_client.TransientOkxError("timeout")
        await self.cycle()      # a temporary read failure skips live management without aborting the user's cycle
        self.okx.position_error = None
        self.assert_untouched()

    async def test_position_gone_on_the_fresh_read_is_left_to_reconciliation(self):
        async def algos(uid, inst):
            self.okx.position = []                          # the stop triggered between the two reads
            return []
        first = list(self.okx.position)
        self.okx.pending_algo_orders = algos
        self.okx.position = first
        await self.cycle()
        self.assert_untouched()


class StopOrderCommandTests(unittest.IsolatedAsyncioTestCase):
    def test_stop_args_are_reduce_only(self):
        net = okx_client.build_stop_args(INST, "long", 2.0, 95.0, "net_mode", "isolated", "c1")
        self.assertIn("--reduceOnly", net)
        self.assertEqual(net[net.index("--side") + 1], "sell")
        hedge = okx_client.build_stop_args(INST, "short", 2.0, 105.0, "long_short_mode", "isolated", "c1")
        self.assertEqual((hedge[hedge.index("--side") + 1], hedge[hedge.index("--posSide") + 1]), ("buy", "short"))

    async def test_rejection_and_bad_payload_raise(self):
        with mock.patch.object(okx_client, "run_okx", mock.AsyncMock(return_value=[{"sCode": "51000", "algoId": ""}])):
            with self.assertRaises(okx_client.OkxError):
                await okx_client.place_stop(1, INST, "long", 1, 95, "net_mode", "isolated", "c")
        with mock.patch.object(okx_client, "run_okx", mock.AsyncMock(return_value={})):
            with self.assertRaises(okx_client.OkxError):
                await okx_client.pending_algo_orders(1, INST)


class ApiKeyPermissionTests(unittest.IsolatedAsyncioTestCase):
    async def link(self, perm, previous_key=True):
        uid = 9001
        bot.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        bot.store.set(uid, lang="en")
        okx_client.remove_api_key(uid)
        if previous_key:
            okx_client.save_api_key(uid, "oldkey", "s", "p")
        replies = []

        async def run_okx(tg_id, module, action, *args, **kw):
            return [{"perm": perm, "posMode": "net_mode"}] if (module, action) == ("account", "config") else []

        async def reply(update, text, *a, **kw):
            replies.append(text)

        update = SimpleNamespace(effective_user=SimpleNamespace(id=uid),
                                 effective_message=SimpleNamespace(delete=mock.AsyncMock()))
        with mock.patch.object(okx_client, "run_okx", run_okx), mock.patch.object(bot, "reply", reply):
            await bot.do_apikey_input(update, SimpleNamespace(user_data={}), "newkey\nsecret\npass")
        stored = okx_client.read_api_key_file(uid) or b""
        return replies[-1], stored, bot.store.user(uid)["connected"]

    async def test_withdraw_read_only_and_unknown_are_rejected_and_keep_the_old_key(self):
        for perm, words in (("read_only,trade,withdraw", "«Withdraw»"), ("Read_Only, WITHDRAW", "«Withdraw»"),
                            ("read_only", "read-only"), ("", "could not be reached"), (None, "could not be reached")):
            text, stored, connected = await self.link(perm)
            self.assertIn(words, text, perm)
            self.assertIn(b"oldkey", stored)
            self.assertNotIn(b"newkey", stored)
            self.assertFalse(connected)

    async def test_rejected_first_key_leaves_nothing_stored(self):
        _, stored, _ = await self.link("read_only,trade,withdraw", previous_key=False)
        self.assertEqual(stored, b"")

    async def test_read_and_trade_is_accepted(self):
        _, stored, connected = await self.link("read_only,trade")
        self.assertIn(b"newkey", stored)
        self.assertTrue(connected)


class ShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_waits_for_the_cycle_in_flight(self):
        events, started = [], asyncio.Event()

        async def tick(store, notify):
            started.set()
            await asyncio.sleep(0.05)
            events.append("cycle done")

        stop = asyncio.Event()
        with mock.patch.object(engine, "tick", tick), mock.patch.object(ws_feed, "ACTIVE", None):
            task = asyncio.create_task(engine.run_loop(None, None, interval=60, stop=stop))
            bot._engine = (task, stop)
            await started.wait()
            await asyncio.wait_for(bot._post_stop(None), 1)
        self.assertEqual(events, ["cycle done"])
        self.assertTrue(task.done() and not task.cancelled())


class WebsocketLogTests(unittest.TestCase):
    def test_identical_errors_warn_once_new_errors_still_surface(self):
        feed = ws_feed.Feed([INST])
        with self.assertLogs("ws_feed", "INFO") as logs:
            for message in ("OSError: down", "OSError: down", "OSError: refused"):
                feed._note_error(message)
            feed._note_recovered()
        self.assertEqual([r.levelname for r in logs.records], ["WARNING", "WARNING", "INFO"])


if __name__ == "__main__":
    unittest.main()
