"""Downtrend short entry of the Trend strategy and the small-account minimum-contract rule."""
import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, engine, portfolio_opt, quant, regime, risk
from marketdata import Candle
from store import Store
from strategies import REGISTRY
from strategies.base import atr

DAY, HOUR = 86_400_000, 3_600_000
BTC = "BTC-USDT-SWAP"
TREND = REGISTRY["trend"]


def bar(i, close, low=None, high=None, start=0):
    return Candle(start + i * DAY, close, close + 1 if high is None else high, close - 1 if low is None else low, close, 1000.0)


def drifting(step, n=200, first=1000.0):
    return [bar(i, first + step * i) for i in range(n)]


def downtrend_then(last_close):
    """A long fall, a 25-day bounce-free shelf, then a close under the shelf but above the older 55-day low."""
    cs = drifting(-3.0, 160)                        # 1000 -> 523
    cs += [bar(160 + i, 540.0 - i * 0.2) for i in range(30)]   # 20-day low ~ 533, 55-day low ~ 522
    return cs + [bar(190, last_close)]


class BearEntryTests(unittest.TestCase):
    def test_short_on_20_day_low_inside_a_downtrend(self):
        cs = downtrend_then(530.0)
        self.assertEqual(regime.classify_market(cs).name, "downtrend")
        sig = TREND.signal_from(BTC, cs)
        self.assertIsNotNone(sig)
        self.assertEqual(sig.side, "short")
        self.assertIn("20-day low", sig.reason)
        self.assertAlmostEqual(sig.stop - sig.entry, 2.0 * atr(cs, 20), places=6)
        self.assertEqual(sig.bar_ts, cs[-1].ts)

    def test_no_signal_while_the_20_day_low_holds(self):
        self.assertIsNone(TREND.signal_from(BTC, downtrend_then(535.0)))

    def test_55_day_break_keeps_its_own_reason(self):
        sig = TREND.signal_from(BTC, downtrend_then(500.0))
        self.assertEqual(sig.side, "short")
        self.assertIn("55-day low", sig.reason)

    def test_no_early_short_outside_a_downtrend(self):
        cs = drifting(3.0, 190) + [bar(190, 1500.0)]          # breaks the 20-day low inside a long uptrend
        self.assertNotEqual(regime.classify_market(cs).name, "downtrend")
        self.assertLess(cs[-1].c, min(c.l for c in cs[-21:-1]))
        self.assertGreater(cs[-1].c, min(c.l for c in cs[-56:-1]))
        self.assertIsNone(TREND.signal_from(BTC, cs))

    def test_no_mirrored_early_long(self):
        cs = drifting(3.0, 160, first=100.0)
        cs += [bar(160 + i, 560.0 + i * 0.2) for i in range(30)]   # 20-day high ~ 567, 55-day high ~ 578
        cs += [bar(190, 570.0)]
        self.assertIsNone(TREND.signal_from(BTC, cs))

    def test_too_little_history_to_call_a_downtrend(self):
        cs = downtrend_then(530.0)[-90:]
        self.assertIsNone(TREND.signal_from(BTC, cs))

    def test_exit_and_trail_use_the_same_20_day_channel(self):
        cs = downtrend_then(530.0)
        self.assertEqual(TREND.BEAR_ENTRY_N, TREND.EXIT_N)
        self.assertFalse(TREND.exit_check("short", cs)[0])
        self.assertEqual(TREND.trail_level("short", cs[-1].ts, cs), max(c.h for c in cs[-20:]))


class MinContractBudgetTests(unittest.TestCase):
    # the user's real case: 65 USDT, BTC minimum 4.73 USDT, stop 7.99%, scaled budget 0.17, Trend sleeve 50%
    def size(self, ceiling, **kw):
        return risk.size_trade(32.5, 100.0, 92.01, 0.17 / 32.5, 3, 4.73, min_contract_budget=ceiling, **kw)

    def test_minimum_contract_fits_the_unscaled_sleeve_budget(self):
        notional, why = self.size(32.5 * 0.015)
        self.assertEqual((notional, why), (4.73, "min_contract"))
        self.assertLessEqual(risk.trade_risk_amount(notional, 100.0, 92.01), 32.5 * 0.015)

    def test_without_a_ceiling_nothing_changes(self):
        self.assertEqual(self.size(0.0), (0.0, "min_contract_too_risky"))

    def test_refused_when_portfolio_room_is_smaller_than_the_minimum(self):
        self.assertEqual(self.size(0.30), (0.0, "min_contract_too_risky"))

    def test_ceiling_is_never_above_the_hard_per_trade_cap(self):
        out = risk.size_trade(20.0, 100.0, 92.01, 0.005, 3, 4.73, min_contract_budget=10.0)
        self.assertEqual(out, (0.0, "min_contract_too_risky"))      # 1.5% of 20 = 0.30 < 0.385

    def test_never_enlarges_an_order_above_the_minimum(self):
        a = risk.size_trade(1000.0, 100.0, 92.01, 0.005, 3, 4.73)
        b = risk.size_trade(1000.0, 100.0, 92.01, 0.005, 3, 4.73, min_contract_budget=15.0)
        self.assertEqual(a, b)

    def test_exposure_cap_still_applies(self):
        self.assertEqual(self.size(1.0, max_total_notional=4.0), (0.0, "min_contract_too_big"))


class ClusterRoomTests(unittest.TestCase):
    def test_room_is_what_scale_is_built_on(self):
        risks = [("ETH-USDT-SWAP", "long", 1.0)]
        room = portfolio_opt.cluster_room(BTC, "long", risks, {}, 65.0)   # unknown correlation counts as 1
        self.assertAlmostEqual(room, 65.0 * portfolio_opt.CLUSTER_RISK_PCT - 1.0)
        self.assertAlmostEqual(portfolio_opt.cluster_scale(BTC, "long", 2 * room, risks, {}, 65.0), 0.5)
        self.assertEqual(portfolio_opt.cluster_room(BTC, "long", [("ETH-USDT-SWAP", "long", 9.0)], {}, 65.0), 0.0)

    def test_overlay_reports_the_room(self):
        _, _, info = quant.entry_scale(
            {**quant.OFF, "correlation_limits": True}, inst=BTC, side="long", bar="1D", history=[], daily={},
            open_risks=[("ETH-USDT-SWAP", "long", 1.0)], allocation=65.0, budget=0.2, base_risk_pct=0.015)
        self.assertAlmostEqual(info["cluster_room"], 65.0 * portfolio_opt.CLUSTER_RISK_PCT - 1.0)


class SmallLiveAccountTests(unittest.IsolatedAsyncioTestCase):
    """End to end: a small live account buys the smallest contract when only the soft scales pushed it under."""

    class MD:
        def __init__(self, candles, min_sz):
            self.cs, self.min_sz = candles, min_sz

        async def candles(self, inst, bar="1D", limit=120):
            return self.cs if (inst, bar) == (BTC, "1D") else []

        async def last_price(self, inst):
            return 110.0

        async def instrument(self, inst):
            return {"ctVal": 1.0, "minSz": self.min_sz, "lotSz": 0.001, "tickSz": 0.1}

    def setUp(self):
        self.now = time.time()
        last_ts = int(self.now * 1000) - DAY - HOUR
        base = last_ts - 130 * DAY
        self.cs = [Candle(base + i * DAY, 100, 101, 99, 100, 1000.0) for i in range(130)]
        self.cs.append(Candle(last_ts, 100, 112, 100, 110, 2000.0))
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.store.set(1, consent_ts=1, consent_ver=config.DISCLAIMER_VERSION, amount=20.0, strategy="trend",
                       mode="live", paused=0, lang="en", connected=1)
        self.notes = []
        self._saved = (config.LIVE_ENABLED, set(config.LIVE_ALLOWLIST), engine.okx)
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST = True, {1}
        placed = self.placed = []

        class FakeOkx:
            OkxError = Exception
            contracts_for = staticmethod(engine.okx_client.contracts_for)
            def __init__(self): self.open = []
            async def open_positions(self, uid): return list(self.open)
            async def pos_mode(self, uid): return "net_mode"
            async def usdt_balance(self, uid): return {"available": 100.0, "equity": 100.0}
            async def set_leverage(self, uid, inst, lev, mode): pass
            async def place_market(self, uid, inst, side, contracts, stop, tp, tick, mode, cl_ord_id=None):
                placed.append((inst, side, contracts, stop))
                self.open = [{"instId": inst, "avgPx": "110", "pos": str(contracts), "posSide": "net", "posId": "p1"}]
                return {"ordId": "o1", "state": "filled"}
            async def order_details(self, uid, inst, *, ord_id=None, cl_ord_id=None):
                return {"ordId": "o1", "state": "filled", "accFillSz": self.open[0]["pos"]}

        engine.okx = FakeOkx()
        # these cases are about a trimmed budget meeting the smallest contract, so keep a trim whatever the live setting is
        self._min_scale, regime.MIN_RISK_SCALE = regime.MIN_RISK_SCALE, 0.75

    def tearDown(self):
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST, engine.okx = self._saved
        regime.MIN_RISK_SCALE = self._min_scale

    async def notify(self, uid, text):
        self.notes.append(text)

    def numbers(self, min_sz):
        stop = 110.0 - 2.0 * atr(self.cs, 20)
        base = 20.0 * TREND.risk_per_trade
        scaled = base * regime.classify_market(self.cs).risk_scale
        return risk.trade_risk_amount(min_sz * 110.0, 110.0, stop), scaled, base

    async def test_buys_the_minimum_contract(self):
        min_sz = 0.045
        need, scaled, base = self.numbers(min_sz)
        self.assertTrue(scaled < need <= base, (scaled, need, base))
        await engine.tick(self.store, self.notify, self.MD(self.cs, min_sz), self.now)
        self.assertEqual([p[2] for p in self.placed], [min_sz])

    async def test_still_refuses_a_minimum_above_the_strategy_budget(self):
        min_sz = 0.09
        need, _, base = self.numbers(min_sz)
        self.assertGreater(need, base)
        await engine.tick(self.store, self.notify, self.MD(self.cs, min_sz), self.now)
        self.assertEqual(self.placed, [])
        self.assertTrue(any(f"{base:.2f} USDT" in n for n in self.notes), self.notes)


if __name__ == "__main__":
    unittest.main()
