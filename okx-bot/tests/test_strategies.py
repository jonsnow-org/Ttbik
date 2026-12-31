import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import regime, risk
from marketdata import Candle
from strategies import REGISTRY
from strategies.base import adx, atr, ema

DAY = 86_400_000


def flat(n, price=100.0, rng=1.0, vq=1000.0, start=0):
    return [Candle(start + i * DAY, price, price + rng, price - rng, price, vq) for i in range(n)]


def trending(n, start_price=100.0, step=1.5):
    out, p = [], start_price
    for i in range(n):
        out.append(Candle(i * DAY, p, p + step * 1.2, p - 0.2, p + step, 1000.0))
        p += step
    return out


class TrendTests(unittest.TestCase):
    s = REGISTRY["trend"]

    def test_no_signal_when_flat(self):
        self.assertIsNone(self.s.signal_from("BTC-USDT-SWAP", flat(100)))

    def test_long_breakout(self):
        cs = flat(80) + [Candle(80 * DAY, 100, 112, 100, 110, 2000.0)]
        sig = self.s.signal_from("BTC-USDT-SWAP", cs)
        self.assertIsNotNone(sig)
        self.assertEqual(sig.side, "long")
        self.assertLess(sig.stop, sig.entry)
        self.assertAlmostEqual(sig.entry - sig.stop, 2.0 * atr(cs, 20), places=6)
        self.assertEqual(sig.bar_ts, cs[-1].ts)

    def test_short_breakout(self):
        cs = flat(80) + [Candle(80 * DAY, 100, 100, 88, 90, 2000.0)]
        sig = self.s.signal_from("BTC-USDT-SWAP", cs)
        self.assertEqual(sig.side, "short")
        self.assertGreater(sig.stop, sig.entry)

    def test_not_enough_history(self):
        self.assertIsNone(self.s.signal_from("BTC-USDT-SWAP", flat(30)))

    def test_exit_on_opposite_channel(self):
        cs = flat(40) + [Candle(40 * DAY, 100, 100, 90, 92, 1000.0)]
        self.assertEqual(self.s.exit_check("long", cs)[0], True)
        self.assertEqual(self.s.exit_check("short", cs)[0], False)
        self.assertEqual(self.s.exit_check("long", flat(40))[0], False)


class LotteryTests(unittest.TestCase):
    s = REGISTRY["lottery"]

    def _series(self, last_close, last_vol):
        cs = flat(30, price=100.0, rng=1.0, vq=1000.0)
        cs.append(Candle(30 * DAY, 100, last_close + 1, 99, last_close, last_vol))
        return cs

    def test_signal_needs_high_and_volume(self):
        self.assertIsNotNone(self.s.signal_from("PEPE-USDT-SWAP", self._series(110, 3000.0)))
        self.assertIsNone(self.s.signal_from("PEPE-USDT-SWAP", self._series(110, 1100.0)))     # no volume
        self.assertIsNone(self.s.signal_from("PEPE-USDT-SWAP", self._series(99, 3000.0)))      # no new high

    def test_stop_is_8_percent(self):
        sig = self.s.signal_from("PEPE-USDT-SWAP", self._series(110, 3000.0))
        self.assertAlmostEqual(sig.stop, 110 * 0.92)
        self.assertEqual(sig.side, "long")

    def test_exit_below_ema10(self):
        cs = trending(40) + [Candle(40 * DAY, 100, 100, 50, 60, 1000.0)]
        self.assertTrue(self.s.exit_check("long", cs)[0])


class RegimeTests(unittest.TestCase):
    def test_strong_trend_enables_trend(self):
        d = regime.choose(trending(120), 0, 0)
        self.assertIn("trend", d.strategies)
        self.assertGreaterEqual(d.adx, 25)

    def test_flat_market_keeps_spot_methods_available(self):
        d = regime.choose(flat(120), 0, 0)
        self.assertEqual(set(d.strategies), {"patient", "spotgrid"})
        self.assertIn("الشبكة الفورية", d.why_ar)

    def test_lottery_only_when_btc_above_ema50(self):
        up = trending(120)
        self.assertIn("lottery", regime.choose(up, 0, 2).strategies)
        down = list(reversed([Candle(i * DAY, c.c, c.h, c.l, c.o, c.vq) for i, c in enumerate(up)]))
        down = [Candle(i * DAY, c.o, c.h, c.l, c.c, c.vq) for i, c in enumerate(down)]
        self.assertNotIn("lottery", regime.choose(down, 0, 2).strategies)

    def test_fresh_trend_signal_enables_trend_even_in_range(self):
        self.assertIn("trend", regime.choose(flat(120), 1, 0).strategies)


class SizingTests(unittest.TestCase):
    def test_normal_sizing_loses_exactly_risk_at_stop(self):
        n, why = risk.size_trade(100, 100, 96, 0.015, 3, min_notional=0.5)
        self.assertEqual(why, "ok")
        self.assertAlmostEqual(risk.trade_risk_amount(n, 100, 96), 1.5)

    def test_leverage_cap_applies(self):
        n, _ = risk.size_trade(100, 100, 99.9, 0.015, 3, min_notional=0.5)
        self.assertAlmostEqual(n, 300.0)

    def test_min_contract_is_refused_when_it_exceeds_strategy_budget(self):
        n, why = risk.size_trade(10, 60000, 56400, 0.015, 3, min_notional=6.0)
        self.assertEqual((n, why), (0.0, "min_contract_too_risky"))

    def test_min_contract_refused_if_too_risky(self):
        n, why = risk.size_trade(10, 60000, 54000, 0.015, 3, min_notional=6.0)     # 10% stop: loss 0.6 > 0.5
        self.assertEqual((n, why), (0.0, "min_contract_too_risky"))

    def test_open_exposure_counts(self):
        n, why = risk.size_trade(100, 100, 96, 0.015, 3, min_notional=0.5, open_notional=300)
        self.assertEqual((n, why), (0.0, "no_exposure_left"))


class IndicatorTests(unittest.TestCase):
    def test_ema_and_adx_basics(self):
        self.assertAlmostEqual(ema([1, 1, 1, 1], 3), 1.0)
        self.assertIsNone(adx(flat(10), 14))
        self.assertGreater(adx(trending(80), 14), 25)
        self.assertLess(adx(flat(80), 14), 25)


if __name__ == "__main__":
    unittest.main()


class BtcBiasTests(unittest.TestCase):
    def test_bias_and_filter(self):
        up = [Candle(i * DAY, 100, 101, 99, 100 + i, 1.0) for i in range(150)]
        down = [Candle(i * DAY, 100, 101, 99, 300 - i, 1.0) for i in range(150)]
        self.assertEqual(regime.btc_bias(up), 1)
        self.assertEqual(regime.btc_bias(down), -1)
        self.assertIsNone(regime.btc_bias(up[:50]))
        pro, trend = REGISTRY["momentum4h"], REGISTRY["trend"]
        self.assertTrue(regime.bias_allows(pro, "long", 1))
        self.assertFalse(regime.bias_allows(pro, "long", -1))
        self.assertTrue(regime.bias_allows(pro, "short", -1))
        self.assertFalse(regime.bias_allows(pro, "short", None))     # unknown regime: no new trade
        self.assertTrue(regime.bias_allows(trend, "long", -1))       # unfiltered methods are unchanged


class LiveSwitchTests(unittest.TestCase):
    def setUp(self):
        import config
        self.c = config
        self.saved = (config.LIVE_ENABLED, config.LIVE_ALL_USERS, set(config.LIVE_ALLOWLIST))

    def tearDown(self):
        self.c.LIVE_ENABLED, self.c.LIVE_ALL_USERS, self.c.LIVE_ALLOWLIST = self.saved

    def test_gates(self):
        c = self.c
        c.LIVE_ENABLED, c.LIVE_ALL_USERS, c.LIVE_ALLOWLIST = False, True, {1}
        self.assertFalse(c.live_allowed(1))                 # master switch off: nobody
        c.LIVE_ENABLED, c.LIVE_ALL_USERS = True, False
        self.assertTrue(c.live_allowed(1))
        self.assertFalse(c.live_allowed(2))                 # allowlist only
        c.LIVE_ALL_USERS = True
        self.assertTrue(c.live_allowed(2))                  # everyone may opt in
