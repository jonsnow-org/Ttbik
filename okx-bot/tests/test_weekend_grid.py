import datetime as dt
import tempfile
import unittest
from pathlib import Path

import engine
import gridbot
import okx_client
import plan
from marketdata import Candle
from store import Store
from strategies import REGISTRY
from tests.test_engine import FakeMD, Notes, breakout_series, make_user

H = 3_600_000
FRIDAY = int(dt.datetime(2027, 1, 8, 21, tzinfo=dt.timezone.utc).timestamp() * 1000)


def hours(end_ms, n=288, price=100.0):
    return [Candle(end_ms - (n - i) * H, price, price * 1.01, price * 0.99, price, 1.0) for i in range(n)]


class WeekendGridTests(unittest.TestCase):
    s = REGISTRY["wgrid"]

    def test_signals_only_at_the_friday_close(self):
        sig = self.s.signal_from("XAG-USDT-SWAP", hours(FRIDAY))
        self.assertEqual(sig.reason, "grid:0.03000:6")
        self.assertAlmostEqual(sig.stop, 100 * (1 - 0.03 * 2.5))
        self.assertIsNone(self.s.signal_from("XAG-USDT-SWAP", hours(FRIDAY + H)))
        self.assertIsNone(self.s.signal_from("XAG-USDT-SWAP", hours(FRIDAY, 200)))

    def test_neutral_replay_earns_in_a_range_and_stops_on_a_break(self):
        lo, hi, down, up = gridbot.weekend_levels(100.0, 0.03)
        wave = [Candle(i * H, 100, 102, 98, 100, 1.0) for i in range(10)]
        pnl, status = gridbot.simulate_neutral(wave, 100.0, lo, hi, 6)
        self.assertEqual(status, "running")
        self.assertGreater(pnl, 0)
        crash = [Candle(0, 100, 100, down - 1, down - 1, 1.0)]
        self.assertEqual(gridbot.simulate_neutral(crash, 100.0, lo, hi, 6)[1], "stop")

    def test_exchange_order_has_a_stop_on_each_side(self):
        args = okx_client.build_grid_args("XAG-USDT-SWAP", 97, 103, 6, 3.0, 2, 89.5, 0.01, 110.5)
        self.assertEqual(args[args.index("--direction") + 1], "neutral")
        self.assertEqual((args[args.index("--slTriggerPx") + 1], args[args.index("--tpTriggerPx") + 1]), ("89.5", "110.5"))
        self.assertNotIn("--tpTriggerPx", okx_client.build_grid_args("BTC-USDT-SWAP", 97, 103, 6, 3.0, 2, 106.0, 0.1))

    def test_paid_and_not_opened_to_copying(self):
        self.assertIn("wgrid", plan.PAID_SLEEVES)
        self.assertIn("QQQ-USDT-SWAP", engine.WEEKEND_ONLY)


class WeekendGridThroughTheEngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_automatic_mode_opens_and_times_out_the_grid(self):
        from unittest import mock
        inst = "XAG-USDT-SWAP"
        now = (FRIDAY + 5 * 60_000) / 1000
        for mode in engine.AUTO_IDS:
            with self.subTest(mode=mode), mock.patch("time.time", return_value=now):
                store, md, notes = Store(Path(tempfile.mkdtemp()) / "t.sqlite3"), FakeMD(), Notes()
                md.c[("BTC-USDT-SWAP", "1D")] = breakout_series(int(now * 1000))
                md.c[(inst, "1H")] = hours(FRIDAY)
                md.px.update({"BTC-USDT-SWAP": 110.0, inst: 100.0})
                make_user(store, amount=1000.0, strategy=mode)
                await engine.tick(store, notes, md, now)
                opened = [p for p in store.open_positions(1) if p["strategy"] == "wgrid"]
                self.assertEqual([p["inst"] for p in opened], [inst], notes.msgs)
                with mock.patch("time.time", return_value=now + 49 * 3600):
                    md.c[(inst, "1H")] = hours(FRIDAY + 49 * H)
                    await engine.tick(store, notes, md, now + 49 * 3600)
                self.assertEqual([p for p in store.open_positions(1) if p["strategy"] == "wgrid"], [], notes.msgs)
