import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
from marketdata import Candle
from backtest.sim import FEE_SIDE, metrics, run
from strategies.base import Signal, Strategy, chandelier_hit, rsi
from strategies.momentum import TimeSeriesMomentum

DAY = 86_400_000


def c(i, o, h, l, cl):
    return Candle(i * DAY, o, h, l, cl, 1e6)


class OneShot(Strategy):
    """Goes long once on bar 2 with a stop 10% below; exits on the close of bar 5."""
    id = "oneshot"
    instruments = ("X-USDT-SWAP",)
    risk_per_trade = 0.01

    def signal_from(self, inst, cs):
        if len(cs) == 3:
            return Signal(self.id, inst, "long", cs[-1].c, cs[-1].c * 0.9, None, "t", cs[-1].ts)
        return None

    def exit_for(self, side, entry_ts, entry, cs):
        return (len(cs) == 6, "time")


class SimTests(unittest.TestCase):
    def test_fills_next_open_and_exit_next_open(self):
        cs = [c(i, 100 + i, 101 + i, 99 + i, 100.5 + i) for i in range(10)]
        r = run([OneShot()], {"X-USDT-SWAP": cs})
        self.assertEqual(len(r.trades), 1)
        t = r.trades[0]
        self.assertEqual(t.entry, cs[3].o)          # signal on bar 2's close -> bar 3's open
        self.assertEqual(t.exit, cs[6].o)           # exit decided on bar 5's close -> bar 6's open
        self.assertGreater(t.costs, 2 * FEE_SIDE * t.notional * 0.99)

    def test_gate_can_reduce_risk_without_changing_signal_or_fill(self):
        cs = [c(i, 100 + i, 101 + i, 99 + i, 100.5 + i) for i in range(10)]
        baseline = run([OneShot()], {"X-USDT-SWAP": cs})
        scaled = run([OneShot()], {"X-USDT-SWAP": cs},
                     gate=lambda strat, sig, ts: (True, 0.5))
        self.assertEqual(len(baseline.trades), 1)
        self.assertEqual(len(scaled.trades), 1)
        self.assertEqual(scaled.trades[0].entry, baseline.trades[0].entry)
        self.assertAlmostEqual(scaled.trades[0].notional / baseline.trades[0].notional, 0.5, places=6)

    def test_gap_through_stop_fills_at_open(self):
        cs = [c(i, 100, 101, 99, 100) for i in range(4)] + [c(4, 80, 81, 70, 75)] + [c(i, 75, 76, 74, 75) for i in range(5, 9)]
        r = run([OneShot()], {"X-USDT-SWAP": cs})
        t = r.trades[0]
        self.assertEqual(t.exit, 80)                 # gapped below the 90 stop: filled at the open, not at the stop
        self.assertIn("stop", t.reason)

    def test_open_trade_closed_at_window_end(self):
        class Hold(OneShot):
            def exit_for(self, *a):
                return False, ""
        cs = [c(i, 100 + i, 101 + i, 99 + i, 100.5 + i) for i in range(8)]
        r = run([Hold()], {"X-USDT-SWAP": cs})
        self.assertEqual(len(r.trades), 1)
        self.assertIn("window end", r.trades[0].reason)
        self.assertEqual(metrics(r)["trades"], 1)


class IndicatorTests(unittest.TestCase):
    def test_chandelier(self):
        cs = [c(i, 100 + i, 101 + i, 99 + i, 100 + i) for i in range(30)] + [c(30, 129, 129, 100, 100)]
        self.assertTrue(chandelier_hit("long", 10 * DAY, cs, 2.5))
        self.assertFalse(chandelier_hit("long", 10 * DAY, cs[:-1], 2.5))

    def test_rsi_bounds(self):
        self.assertEqual(rsi([float(x) for x in range(30)], 2), 100.0)
        self.assertLess(rsi([float(30 - x) for x in range(30)], 2), 1.0)


class MomentumTests(unittest.TestCase):
    def test_signal_only_on_switch(self):
        s = TimeSeriesMomentum()
        cs = [c(i, 100, 101, 99, 100 + (i % 2) * 0.1) for i in range(120)]
        p = 100.0
        for i in range(120, 160):
            p *= 1.02
            cs.append(c(i, p / 1.02, p * 1.01, p / 1.03, p))
        hits = [i for i in range(125, 160) if s.signal_from("BTC-USDT-SWAP", cs[:i + 1])]
        self.assertLessEqual(len(hits), 1)


if __name__ == "__main__":
    unittest.main()
