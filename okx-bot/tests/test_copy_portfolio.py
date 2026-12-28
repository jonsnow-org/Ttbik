import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "x")
import config, copytrade, engine, okx_client, regime
from store import Store
from marketdata import Candle
from test_engine import FakeMD, Notes, make_user, breakout_series, BTC


def hist(n, ret, side="long"):
    return [{"openAvgPx": "100", "closeAvgPx": str(100 * (1 + (ret if side == "long" else -ret))), "posSide": side} for _ in range(n)]


class AllocationTests(unittest.TestCase):
    def test_split_keeps_cash_reserve_and_single_cap(self):
        w = regime.allocate(["trend", "copy", "lottery"])
        self.assertLessEqual(sum(w.values()), 1 - regime.CASH_RESERVE + 1e-9)
        self.assertTrue(all(v <= regime.MAX_SINGLE for v in w.values()))
        self.assertEqual(regime.allocate([]), {})
        self.assertEqual(regime.allocate(["trend"]), {"trend": regime.BASE_WEIGHT["trend"]})

    def test_decision_explains_split_with_copy_sleeve(self):
        btc = [Candle(1_700_000_000_000 + i * 86_400_000, 100+i, 101+i, 99+i, 100+i, 1000)
               for i in range(140)]
        d = regime.choose(btc, 1, 0, 2)
        self.assertEqual(set(d.strategies), {"trend", "copy", "patient", "spotgrid"})
        self.assertGreater(d.weights["patient"], 0.0)
        self.assertIn("%", d.why_ar); self.assertIn("cash", d.why_en)


class CopySelectionTests(unittest.TestCase):
    def test_select_keeps_only_positive_after_cost_with_enough_trades(self):
        h = {"good": hist(20, 0.02), "bad": hist(20, -0.01), "thin": hist(5, 0.05), "tiny_edge": hist(20, 0.001)}
        got = [c for c, _, _ in copytrade.select_traders(h)]
        self.assertEqual(got, ["good"])                      # 0.1% mean does not cover the 0.24% cost
        self.assertAlmostEqual(copytrade.trade_return({"openAvgPx": "100", "closeAvgPx": "90", "posSide": "short"}), 0.1)

    def test_fresh_signals_filters_and_places_our_stop(self):
        now = 10_000_000
        cur = {"c1": [{"instId": "BTC-USDT-SWAP", "posSide": "long", "openTime": str(now - 60_000), "markPx": "100", "subPosId": "9"},
                      {"instId": "BTC-USDT-SWAP", "posSide": "short", "openTime": str(now - copytrade.FRESH_MS - 1), "markPx": "100", "subPosId": "8"},
                      {"instId": "ANTHROPIC-USDT-SWAP", "posSide": "long", "openTime": str(now - 1000), "markPx": "100", "subPosId": "7"}]}
        out = copytrade.fresh_signals(cur, {"BTC-USDT-SWAP"}, now)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["stop"], 100 * (1 - copytrade.STOP_PCT))
        self.assertEqual(copytrade.parse_tag(copytrade.tag("c1", "9")), ("c1", "9"))
        self.assertIsNone(copytrade.parse_tag("20-day closing high"))


class CopyEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md = FakeMD(); self.notes = Notes(); self.now = time.time()
        make_user(self.store, strategy="copy")
        self.md.px["ETH-USDT-SWAP"] = 100.0
        self.md.c[("ETH-USDT-SWAP", "1H")] = []
        pid = self.store.add_position(1, strategy="copy", inst="ETH-USDT-SWAP", side="long", mode="paper", notional=40.0, contracts=None,
                                      entry=100.0, stop=92.0, tp=None, reason=copytrade.tag("c1", "9"))
        self.store._db.execute("UPDATE positions SET opened_ts=? WHERE id=?", (int(self.now * 1000) - 600_000, pid))
        self.store._db.commit()

    async def test_closes_when_lead_closed_but_not_on_failed_lookup(self):
        async def failing(path, params, ttl=0):
            raise RuntimeError("down")
        self.md.get_ok = failing
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), False)
        self.assertEqual(len(self.store.open_positions(1)), 1)           # lookup failed: never close on a guess

        async def lead_flat(path, params, ttl=0):
            return [{"subPosId": "other"}]
        self.md.get_ok = lead_flat
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), False)
        self.assertEqual(len(self.store.open_positions(1)), 0)
        self.assertIn("lead trader closed", [p["reason_close"] for p in self.store.closed_positions(1, 5)])

    async def test_keeps_position_while_lead_still_holds_it(self):
        async def lead_holds(path, params, ttl=0):
            return [{"subPosId": "9"}]
        self.md.get_ok = lead_holds
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), False)
        self.assertEqual(len(self.store.open_positions(1)), 1)


class AutoSplitTests(unittest.IsolatedAsyncioTestCase):
    async def size_for(self, strategy):
        store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        md, now = FakeMD(), time.time()
        md.c[(BTC, "1D")] = breakout_series(int(now * 1000)); md.px[BTC] = 110.0
        make_user(store, amount=100.0, strategy=strategy)
        await engine.tick(store, Notes(), md, now)
        pos = store.open_positions(1)
        return pos[0]["notional"] if pos else 0.0

    async def test_auto_sizes_on_the_sleeve_share_not_the_whole_amount(self):
        solo, auto = await self.size_for("trend"), await self.size_for("auto")
        self.assertGreater(solo, 0); self.assertGreater(auto, 0)
        self.assertLess(auto, solo * 0.6)                                 # trend sleeve is 45% of the amount


class MonetisationTests(unittest.TestCase):
    def test_builder_code_only_when_configured(self):
        saved = config.OKX_AI_BUILDER_CODE
        try:
            config.OKX_AI_BUILDER_CODE = ""
            self.assertNotIn("--aiBuilderCode", okx_client.build_place_args("BTC-USDT-SWAP", "long", 1, 90, None, 0.1, "net_mode"))
            config.OKX_AI_BUILDER_CODE = "abc123"
            a = okx_client.build_place_args("BTC-USDT-SWAP", "long", 1, 90, None, 0.1, "net_mode")
            self.assertEqual(a[a.index("--aiBuilderCode") + 1], "abc123")
        finally:
            config.OKX_AI_BUILDER_CODE = saved

    def test_disclosure_only_when_configured(self):
        import bot
        saved = (config.OKX_AI_BUILDER_CODE, config.OKX_REFERRAL_URL)
        try:
            config.OKX_AI_BUILDER_CODE = config.OKX_REFERRAL_URL = ""
            self.assertNotIn("شفافية", bot.disclaimer_text("ar"))
            config.OKX_REFERRAL_URL = "https://example.test/ref"
            self.assertIn("شفافية", bot.disclaimer_text("ar")); self.assertIn("Transparency", bot.disclaimer_text("en"))
        finally:
            config.OKX_AI_BUILDER_CODE, config.OKX_REFERRAL_URL = saved


if __name__ == "__main__":
    unittest.main()
