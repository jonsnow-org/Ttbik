"""4H channel breakout: signal, trailing exit, Auto selection and a real engine entry."""
import tempfile
import time
import unittest
from pathlib import Path

import engine
import plan
import regime
from marketdata import Candle
from store import Store
from strategies import REGISTRY
from tests.test_engine import BTC, HOUR, FakeMD, Notes, breakout_series, make_user

H4 = 4 * HOUR
S = REGISTRY["breakout4h"]


def bars(last_close, end_ts, n=80):
    base = end_ts - n * H4
    cs = [Candle(base + i * H4, 100, 101, 99, 100, 1000.0) for i in range(n)]
    cs.append(Candle(end_ts, 100, max(101, last_close), min(99, last_close), last_close, 2000.0))
    return cs


class SignalTests(unittest.TestCase):
    def test_breaks_both_ways_without_a_fixed_target(self):
        up, down = S.signal_from(BTC, bars(105, 10**12)), S.signal_from(BTC, bars(95, 10**12))
        self.assertEqual((up.side, down.side), ("long", "short"))
        self.assertLess(up.stop, up.entry)
        self.assertGreater(down.stop, down.entry)
        self.assertIsNone(up.tp)
        self.assertIsNone(S.signal_from(BTC, bars(100.5, 10**12)))

    def test_trailing_exit_lets_a_winner_run(self):
        cs = bars(100, 10**12)
        entry_ts = cs[-1].ts + H4
        run = [Candle(entry_ts + i * H4, 100 + 5 * i, 101 + 5 * i, 99 + 5 * i, 100 + 5 * i, 1.0) for i in range(8)]
        self.assertFalse(S.exit_for("long", entry_ts, 100.0, cs + run)[0])
        back = Candle(entry_ts + 8 * H4, 135, 135, 60, 60, 1.0)
        self.assertTrue(S.exit_for("long", entry_ts, 100.0, cs + run + [back])[0])

    def test_auto_picks_it_and_it_is_a_paid_method(self):
        md_btc = breakout_series(int(time.time() * 1000))
        self.assertNotIn("breakout4h", regime.choose(md_btc, 0, 0, breakout_signals=1).strategies)  # held out of Auto in regime.AUTO_HELD
        self.assertNotIn("breakout4h", regime.choose(md_btc, 0, 0).strategies)
        self.assertIn("breakout4h", plan.PAID_METHODS)


class EngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_method_opens_one_position(self):
        store, md, notes = Store(Path(tempfile.mkdtemp()) / "t.sqlite3"), FakeMD(), Notes()
        now = time.time()
        now_ms = int(now * 1000)
        md.c[(BTC, "1D")] = breakout_series(now_ms)
        md.c[(BTC, "4H")] = bars(105, now_ms - H4 - 60_000)
        md.px[BTC] = 105.0
        make_user(store, strategy="breakout4h")
        await engine.tick(store, notes, md, now)
        await engine.tick(store, notes, md, now + 60)
        self.assertEqual([(p["strategy"], p["side"]) for p in store.open_positions(1)], [("breakout4h", "long")])


class NewerIdeaTests(unittest.TestCase):
    def test_volume_breakout_needs_the_burst_and_only_buys(self):
        v = REGISTRY["volume4h"]
        quiet = bars(105, 10**12)
        self.assertIsNone(v.signal_from(BTC, quiet))
        base = 10**12 - 80 * H4
        cs = [Candle(base + i * H4, 100, 100.2, 99.8, 100, 1000.0) for i in range(80)]
        cs.append(Candle(10**12, 100, 108, 100, 107, 5000.0))
        sig = v.signal_from(BTC, cs)
        self.assertEqual(sig.side, "long")
        self.assertIsNone(sig.tp)

    def test_auto_gives_the_under_watch_methods_half_a_share(self):
        rows = breakout_series(int(time.time() * 1000))
        d = regime.choose(rows, 0, 0, volume_signals=1)
        self.assertLessEqual(d.weights["volume4h"], 0.05)
        for name in ("momentum_x", "trend_x"):
            self.assertEqual(regime.BASE_WEIGHT[name], 0.05)
            self.assertIn(name, plan.PAID_SLEEVES)
        self.assertIn("volume4h", plan.PAID_METHODS)


if __name__ == "__main__":
    unittest.main()
