"""Spot grid: buys a level under the centre, sells it one level up, and leaves when BTC turns down."""
import tempfile
import time
import unittest
from pathlib import Path

import patient
import regime
import risk
from marketdata import Candle
from store import Store
from strategies import REGISTRY
from tests.test_engine import BTC, DAY, HOUR, Notes, make_user


class MD:
    def __init__(self, now_ms, btc_up=True):
        self.px = {c: 100.0 for c in patient.COINS}
        self.hours: dict = {}
        step = 1.0 if btc_up else -1.0
        self.btc = [Candle(now_ms - (150 - i) * DAY, 300 + step * i, 301 + step * i, 299 + step * i, 300 + step * i, 1.0)
                    for i in range(150)]
        self.daily = [Candle(now_ms - (60 - i) * DAY, 100, 102, 98, 100, 1.0) for i in range(60)]     # ATR 4 %

    async def candles(self, inst, bar="1D", limit=120):
        if bar == "1H":
            return self.hours.get(inst, [])
        return self.btc if inst == BTC else self.daily

    async def last_price(self, inst):
        return self.px[inst]

    async def spot_instrument(self, inst):
        return {"base": inst.split("-")[0], "minSz": 0.0001, "lotSz": 0.0001, "tickSz": 0.01}


class GridTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        make_user(self.store)
        self.user = self.store.user(1)
        self.now = int(time.time() * 1000)
        self.md, self.notes = MD(self.now), Notes()

    async def step(self, budget=60.0, at=0):
        await patient.grid_step(self.store, self.md, self.notes, self.user, False, self.now + at, budget)
        return patient.load(self.store, 1, "paper")

    async def test_buys_a_level_and_sells_it_one_level_up(self):
        for i in range(3):                                   # one call per coin sets its centre
            self.assertEqual((await self.step(at=i))["lots"], [])
        self.md.px["BTC-USDT"] = 95.0                        # more than one daily ATR (4) under the centre
        lot = (await self.step(at=10))["lots"][0]
        self.assertEqual((lot["kind"], lot["level"]), ("grid", 1))
        self.assertAlmostEqual(lot["target"], 95.0 * (1 + 4 / 96), delta=0.02)
        self.md.hours["BTC-USDT"] = [Candle(self.now + HOUR, 99, 100, 99, 99.5, 1.0)]
        await patient.settle(self.store, self.md, self.notes, self.user, False, self.now + 2 * HOUR)
        st = patient.load(self.store, 1, "paper")
        self.assertEqual(st["lots"], [])
        self.assertGreater(st["realized"], 0)

    async def test_btc_turning_down_sells_everything_and_stops_buying(self):
        for i in range(3):
            await self.step(at=i)
        self.md.px["BTC-USDT"] = 95.0
        await self.step(at=10)
        self.md.btc = MD(self.now, btc_up=False).btc
        await patient.settle(self.store, self.md, self.notes, self.user, False, self.now + HOUR)
        st = patient.load(self.store, 1, "paper")
        self.assertEqual(st["lots"], [])
        self.assertTrue(any("Spot grid" in m for _, m in self.notes.msgs))
        self.md.px["BTC-USDT"] = 80.0
        self.assertEqual((await self.step(at=100 * HOUR))["lots"], [])

    async def test_a_btc_downturn_never_sells_a_patient_lot(self):
        st = patient.load(self.store, 1, "paper")
        st["lots"].append({"id": 9, "inst": "BTC-USDT", "status": "selling", "buy_ts": self.now, "cost": 5.0, "qty": 0.05,
                           "buy_px": 100.0, "target": 104.0})
        patient.save(self.store, 1, "paper", st)
        self.md.btc = MD(self.now, btc_up=False).btc
        self.md.px["BTC-USDT"] = 50.0
        await patient.settle(self.store, self.md, self.notes, self.user, False, self.now + HOUR)
        self.assertEqual([l["id"] for l in patient.load(self.store, 1, "paper")["lots"]], [9])

    async def test_budget_below_the_minimum_lot_buys_nothing_and_patient_ignores_grid_lots(self):
        self.assertEqual((await self.step(budget=4.0))["lots"], [])
        st = {"lots": [{"inst": "BTC-USDT", "kind": "grid", "cost": 40.0, "buy_px": 100.0}], "last_buy": {}}
        ok, why = patient.should_buy("BTC-USDT", 95.0, [100.0] * 24, st, 70.0, self.now, 0.0)
        self.assertTrue(ok, why)


class AutoCoversEveryMethodTests(unittest.TestCase):
    def test_the_automatic_decision_can_reach_every_method(self):
        """Owner's rule: everything the bot has must be usable by Auto."""
        btc = MD(int(time.time() * 1000)).btc
        d = regime.choose(btc, 1, 1, 1, 1, 1, pro_probation=True, indicator_signals=1, breakout_signals=1,
                          volume_signals=1, momentum_x_signals=1, trend_x_signals=1, breakout_alt_signals=1, deepdip_signals=1, wgrid_signals=1,
                          breakout_fast_signals=1)
        d = regime.with_expansion(d, list(risk.EXPANSION_METHODS))
        state = regime.classify_market(btc).name
        expected = (set(REGISTRY) | {"patient", "spotgrid"}) - set(regime.AUTO_HELD)
        if state != "downtrend":
            expected.discard("grid")                          # the short grid is for confirmed downtrends only
        self.assertEqual(expected - set(d.strategies), set(), state)
        self.assertLessEqual(sum(d.weights.values()), 0.8 + 1e-9)


class NotIdleTests(unittest.TestCase):
    def test_every_auto_method_can_afford_the_smallest_order_on_a_small_account(self):
        """A method with a tiny sleeve and no account floor shows in the split but never trades."""
        for sid in REGISTRY:
            if sid in risk.AUTO_FIXED_RISK:
                self.assertGreaterEqual(risk.AUTO_FIXED_MIN_CONTRACT_RISK, 0.005, sid)
            elif sid not in ("grid", "wgrid"):                    # OKX grid bots have their own minimum-margin rule
                self.assertGreaterEqual(risk.MIN_CONTRACT_ACCOUNT_RISK_PCT.get(sid, 0), 0.005, sid)
        self.assertLessEqual(max(risk.MIN_CONTRACT_ACCOUNT_RISK_PCT.values()), 0.0075)

    def test_the_explanation_names_what_the_market_switched_off(self):
        now = int(time.time() * 1000)
        down = regime.choose(MD(now, btc_up=False).btc, 0, 0)
        self.assertIn("Spot grid is enabled and waits for BTC above its 100-day average", down.why_en)
        up = regime.choose(MD(now).btc, 0, 0)
        self.assertNotIn("holds cash", up.why_en)            # the spot grid works without a signal
        self.assertIn("spotgrid", up.weights)


if __name__ == "__main__":
    unittest.main()
