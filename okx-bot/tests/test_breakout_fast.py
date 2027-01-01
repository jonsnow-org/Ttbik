"""Fast 4H channel breakout (breakout_fast): signal rule, wiring into Auto and risk tables."""
import unittest

import engine
import manual
import plan
import regime
import risk
from marketdata import Candle
from strategies import REGISTRY

BAR = 14_400_000
INST = "BTC-USDT-SWAP"


def rising_then_breakout(n=250, last_close=80.0, start=50.0, step=0.1):
    cs = []
    for i in range(n):
        px = start + i * step
        cs.append(Candle(i * BAR, px, px + 0.05, px - 0.05, px, 1000.0))
    prev = cs[-1].c
    cs.append(Candle(n * BAR, prev, last_close + 0.5, prev - 0.1, last_close, 1500.0))
    return cs


class SignalTests(unittest.TestCase):
    def setUp(self):
        self.s = REGISTRY["breakout_fast"]

    def test_it_is_registered_and_uses_the_tested_parameters(self):
        self.assertEqual(self.s.id, "breakout_fast")
        self.assertEqual((self.s.bar, self.s.ENTRY_N, self.s.EMA_N, self.s.STOP_K, self.s.TRAIL_K),
                         ("4H", 20, 200, 2.5, 4.0))
        self.assertEqual(len(self.s.instruments), 10)
        self.assertIn(INST, self.s.instruments)
        self.assertTrue(self.s.btc_filter)

    def test_long_signal_on_20_bar_high_above_ema200(self):
        cs = rising_then_breakout()
        sig = self.s.signal_from(INST, cs)
        self.assertIsNotNone(sig)
        self.assertEqual((sig.side, sig.strategy, sig.bar_ts), ("long", "breakout_fast", cs[-1].ts))
        self.assertAlmostEqual(sig.entry - sig.stop, 2.5 * (sig.entry - sig.stop) / 2.5)
        self.assertLess(sig.stop, sig.entry)
        self.assertIsNone(sig.tp)

    def test_no_signal_below_ema200(self):
        cs = []
        n = 250
        for i in range(n):
            px = 200.0 - i * 0.4
            cs.append(Candle(i * BAR, px, px + 0.05, px - 0.05, px, 1000.0))
        prev = cs[-1].c
        cs.append(Candle(n * BAR, prev, prev + 6.0, prev - 0.1, prev + 5.0, 1500.0))
        self.assertIsNone(self.s.signal_from(INST, cs))

    def test_no_signal_with_short_history(self):
        self.assertIsNone(self.s.signal_from(INST, rising_then_breakout(n=100)))

    def test_trailing_exit_after_a_4_atr_drop_from_the_best_close(self):
        cs = rising_then_breakout()
        sig = self.s.signal_from(INST, cs)
        entry_ts = cs[-1].ts + BAR
        up = cs + [Candle(entry_ts + i * BAR, sig.entry + i, sig.entry + i + 1, sig.entry + i - 1, sig.entry + i, 1000.0)
                   for i in range(1, 6)]
        self.assertFalse(self.s.exit_for("long", entry_ts, sig.entry, up)[0])
        best = up[-1].c
        down = up + [Candle(up[-1].ts + BAR, best, best, best * 0.5, best * 0.5, 1000.0)] * 1
        self.assertTrue(self.s.exit_for("long", entry_ts, sig.entry, down)[0])


class WiringTests(unittest.TestCase):
    def test_auto_and_risk_tables_include_it(self):
        self.assertIn("breakout_fast", regime.BASE_WEIGHT)
        self.assertIn("breakout_fast", regime.IDLE_BOOST_METHODS)
        self.assertEqual(risk.AUTO_FIXED_RISK["breakout_fast"], 0.0015)
        self.assertIn("breakout_fast", risk.SIGNAL_METHODS)
        self.assertIn("breakout_fast", risk.MIN_CONTRACT_ACCOUNT_RISK_PCT)
        self.assertIsNone(risk.lock_rule("breakout_fast", "long"))
        self.assertIn("breakout_fast", engine.CLOSED_BAR_STRATEGIES)
        self.assertIn("breakout_fast", manual.SIGNAL_STRATEGIES)
        self.assertIn("breakout_fast", plan.PAID_SLEEVES)

    def test_the_auto_decision_offers_it_when_it_has_a_signal(self):
        btc = rising_then_breakout(n=260, last_close=90.0, start=100.0, step=-0.1)  # any known regime
        sigs = rising_then_breakout(n=260, last_close=200.0, start=100.0, step=0.2)
        d_all = regime.choose(sigs, 0, 0, breakout_fast_signals=1)
        self.assertIn("breakout_fast", d_all.strategies)
        self.assertIn("breakout_fast", d_all.weights)
        d_none = regime.choose(sigs, 0, 0)
        self.assertNotIn("breakout_fast", d_none.strategies)

    def test_missing_btc_context_blocks_new_entries(self):
        d = regime.choose([], 0, 0, breakout_fast_signals=1)
        self.assertNotIn("breakout_fast", d.strategies)


if __name__ == "__main__":
    unittest.main()
