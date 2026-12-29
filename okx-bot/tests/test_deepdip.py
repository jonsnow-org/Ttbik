import asyncio
import unittest

import engine
import regime
import risk
from marketdata import Candle
from strategies import REGISTRY
from strategies.deepdip import BAR_15M, DEPTH, STOP_K, levels


def flat(n=300, price=100.0, t0=0):
    return [Candle(t0 + i * BAR_15M, price, price + 0.25, price - 0.25, price, 1000.0) for i in range(n)]


class DeepDipTests(unittest.TestCase):
    s = REGISTRY["deepdip"]

    def test_buys_only_an_extreme_drop_of_the_live_price(self):
        cs = flat()
        mean, rng = levels(cs)
        self.assertIsNone(self.s.live_signal("BTC-USDT-SWAP", cs, mean - (DEPTH - 1) * rng))
        sig = self.s.live_signal("BTC-USDT-SWAP", cs, mean - (DEPTH + 1) * rng)
        self.assertEqual((sig.side, sig.tp), ("long", None))
        self.assertAlmostEqual(sig.entry - sig.stop, STOP_K * rng)
        self.assertEqual(sig.bar_ts, cs[-1].ts + BAR_15M)
        self.assertIsNone(self.s.live_signal("BTC-USDT-SWAP", cs, mean + 40 * rng))     # never shorts a spike
        self.assertIsNone(self.s.live_signal("BTC-USDT-SWAP", cs[:100], 50.0))

    def test_leaves_when_back_above_the_average(self):
        cs = flat()
        self.assertEqual(self.s.exit_for("long", 0, 90.0, cs[:-1] + [Candle(cs[-1].ts, 95, 95, 94, 95.0, 1.0)])[0], False)
        self.assertEqual(self.s.exit_for("long", 0, 90.0, cs[:-1] + [Candle(cs[-1].ts, 101, 102, 100, 101.0, 1.0)])[0], True)

    def test_registered_everywhere(self):
        self.assertIn("deepdip", regime.BASE_WEIGHT)
        self.assertIsNone(risk.lock_rule("deepdip"))
        self.assertIn("deepdip", risk.MIN_CONTRACT_ACCOUNT_RISK_PCT)
        self.assertTrue(set(self.s.instruments) <= set(risk.ALLOWED_INSTRUMENTS))

    def test_a_scan_reports_the_crash_from_the_live_price(self):
        now = 400 * BAR_15M

        class MD:
            async def candles(self, inst, bar, limit=120):
                return flat(300, t0=now - 300 * BAR_15M) if bar == "15m" else []

            async def get_ok(self, path, params, ttl=30.0):
                if path == "/api/v5/market/tickers":
                    return [{"instId": "SUI-USDT-SWAP", "last": "80"}, {"instId": "BTC-USDT-SWAP", "last": "100"}]
                return []

        out = asyncio.run(engine.gather_signals(MD(), now + 60_000))
        self.assertEqual([s.inst for s in out["deepdip"]], ["SUI-USDT-SWAP"])


class DeepDipThroughTheEngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_automatic_mode_takes_the_crash(self):
        import tempfile, time
        from pathlib import Path
        from store import Store
        from tests.test_engine import FakeMD, Notes, breakout_series, make_user

        inst = "SUI-USDT-SWAP"
        for mode in engine.AUTO_IDS:
            with self.subTest(mode=mode):
                store, md, notes = Store(Path(tempfile.mkdtemp()) / "t.sqlite3"), FakeMD(), Notes()
                now = int(time.time() * 1000)
                md.c[("BTC-USDT-SWAP", "1D")] = breakout_series(now)
                md.c[(inst, "15m")] = flat(300, t0=now - 300 * BAR_15M - 60_000)
                md.px.update({"BTC-USDT-SWAP": 110.0, inst: 90.0})

                async def get_ok(path, params, ttl=30.0, md=md):
                    return [{"instId": inst, "last": str(md.px[inst])}] if path == "/api/v5/market/tickers" else []
                md.get_ok = get_ok
                make_user(store, amount=1000.0, strategy=mode)
                await engine.tick(store, notes, md, time.time())
                opened = [p for p in store.open_positions(1) if p["strategy"] == "deepdip"]
                self.assertEqual([p["inst"] for p in opened], [inst], notes.msgs)

    async def test_auto_buys_the_crash_with_a_stop_and_sells_the_rebound(self):
        import tempfile, time
        from pathlib import Path
        from store import Store
        from tests.test_engine import FakeMD, Notes, breakout_series, make_user

        inst = "SUI-USDT-SWAP"
        store, md, notes = Store(Path(tempfile.mkdtemp()) / "t.sqlite3"), FakeMD(), Notes()
        now = int(time.time() * 1000)
        md.c[("BTC-USDT-SWAP", "1D")] = breakout_series(now)
        md.c[(inst, "15m")] = flat(300, t0=now - 300 * BAR_15M - 60_000)
        md.px.update({"BTC-USDT-SWAP": 110.0, inst: 90.0})

        async def get_ok(path, params, ttl=30.0):
            return [{"instId": inst, "last": str(md.px[inst])}] if path == "/api/v5/market/tickers" else []
        md.get_ok = get_ok
        make_user(store, amount=1000.0, strategy="auto")
        await engine.tick(store, notes, md, time.time())
        opened = [p for p in store.open_positions(1) if p["strategy"] == "deepdip"]
        self.assertEqual([(p["inst"], p["side"]) for p in opened], [(inst, "long")], notes.msgs)
        self.assertAlmostEqual(opened[0]["stop"], 90.0 - STOP_K * 0.5, places=3)
        lost_at_stop = risk.trade_risk_amount(opened[0]["notional"], opened[0]["entry"], opened[0]["stop"])
        self.assertGreater(lost_at_stop, 1000 * 0.005 * 0.3)                  # sized on the whole amount, not a sleeve
        self.assertLessEqual(lost_at_stop, 1000 * 0.005 + 1e-6)
        await engine.tick(store, notes, md, time.time())
        self.assertEqual(sum(p["strategy"] == "deepdip" for p in store.open_positions(1)), 1)   # one entry per bar, still held
        md.c[(inst, "15m")] = flat(299, t0=now - 299 * BAR_15M + 300_000) + [Candle(now + 300_000, 101, 102, 100, 101.0, 1.0)]
        md.px[inst] = 101.0
        store.set(1, paused=0)
        await engine.tick(store, notes, md, time.time())
        self.assertEqual([p for p in store.open_positions(1) if p["strategy"] == "deepdip"], [])
        self.assertTrue(any("back to the average" in m for _, m in notes.msgs), notes.msgs)
