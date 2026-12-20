import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, engine, protections as pr
from marketdata import Candle
from store import Store
from strategies import REGISTRY

M15 = 900_000


def series(n=120, breakout=True):
    cs, p = [], 100.0
    for i in range(n - 1):
        o, p = p, p + (0.15 if i % 2 == 0 else -0.14)
        cs.append(Candle(i * M15, o, max(o, p) + 0.2, min(o, p) - 0.2, p, 1e5))
    last = cs[-1].c
    cs.append(Candle((n - 1) * M15, last, last * 1.012, last, last * 1.011 if breakout else last, 5e5))
    return cs


class FakeMD:
    def __init__(self, cs): self.cs = cs
    async def candles(self, inst, bar, n=100): return self.cs
    async def last_price(self, inst): return self.cs[-1].c
    async def instrument(self, inst): return {"ctVal": 1.0, "minSz": 0.01, "lotSz": 0.01, "tickSz": 0.01}


class FastTests(unittest.IsolatedAsyncioTestCase):
    def test_breakout_on_volume_gives_long_with_stop_target_and_flat_gives_none(self):
        f = REGISTRY["fast"]
        s = f.signal_from("BTC-USDT-SWAP", series())
        self.assertEqual(s.side, "long"); self.assertLess(s.stop, s.entry); self.assertGreater(s.tp, s.entry)
        self.assertAlmostEqual((s.tp - s.entry) / (s.entry - s.stop), 2.0, places=3)
        self.assertIsNone(f.signal_from("BTC-USDT-SWAP", series(breakout=False)))

    def test_experimental_flags(self):
        f = REGISTRY["fast"]
        self.assertTrue(f.admin_live_only); self.assertEqual(f.max_positions, 1); self.assertEqual(f.bar_ms, M15)

    async def test_signal_freshness_uses_the_strategy_bar(self):
        cs = series()
        md = FakeMD(cs)
        now_fresh = cs[-1].ts + M15 + 60_000
        self.assertEqual(len((await engine.gather_signals(md, now_fresh))["fast"]), 6)      # 6 instruments share the fake candles
        self.assertEqual((await engine.gather_signals(md, cs[-1].ts + 3 * 3_600_000))["fast"], [])   # hours old: ignored

    async def test_non_admin_runs_fast_as_paper_even_in_live_mode(self):
        st = Store(Path(tempfile.mkdtemp()) / "s.sqlite3")
        saved = (config.LIVE_ENABLED, config.LIVE_PUBLIC, set(config.ADMIN_IDS))
        config.LIVE_ENABLED, config.LIVE_PUBLIC, config.ADMIN_IDS = True, True, {1}
        try:
            for uid in (1, 2):
                st.set(uid, consent_ts=1, consent_ver=config.DISCLAIMER_VERSION, amount=100.0, strategy="fast", paused=0, mode="paper", connected=0)
            cs = series(); md = FakeMD(cs)
            sigs = await engine.gather_signals(md, cs[-1].ts + M15 + 60_000)
            sent = []
            async def notify(uid, text): sent.append(text)
            u2 = st.user(2); u2["mode"] = "live"; u2["connected"] = 1; st.set(2, mode="live", connected=1)
            calls = []
            orig = (engine.okx.place_market, engine.okx.open_positions, engine.okx.usdt_balance)
            async def fake_place(*a, **k): calls.append(a)
            async def fake_pos(uid): return []
            async def fake_bal(uid): return {"available": 1000.0, "equity": 1000.0}
            engine.okx.place_market, engine.okx.open_positions, engine.okx.usdt_balance = fake_place, fake_pos, fake_bal
            try:
                await engine.process_user(st, md, notify, st.user(2), sigs, None, cs[-1].ts + M15 + 60_000)
            finally:
                engine.okx.place_market, engine.okx.open_positions, engine.okx.usdt_balance = orig
            self.assertEqual(calls, [])                                           # never a real order for a non-admin on the experimental method
            self.assertTrue(all(p["mode"] == "paper" for p in st.open_positions(2)))
        finally:
            config.LIVE_ENABLED, config.LIVE_PUBLIC, config.ADMIN_IDS = saved

    def test_fast_protection_profile_is_tighter_in_time(self):
        H = pr.HOUR; NOW = 10_000 * H
        stops = [{"inst": "ETH-USDT-SWAP", "exit_ts": NOW - h * H / 4, "pnl": -1, "reason_close": "stop loss"} for h in (1, 2, 3)]
        self.assertEqual(pr.check(stops, 0, "BTC-USDT-SWAP", 100, NOW, "fast"), (False, "prot_stoploss"))
        self.assertEqual(pr.check(stops, 0, "BTC-USDT-SWAP", 100, NOW + 4 * H, "fast"), (True, "ok"))
        done = [{"inst": "BTC-USDT-SWAP", "exit_ts": NOW - 2 * H, "pnl": 1, "reason_close": "take profit"}]
        self.assertTrue(pr.check(done, 0, "BTC-USDT-SWAP", 100, NOW, "fast")[0])      # 30 min cooldown only
        self.assertFalse(pr.check(done, 0, "BTC-USDT-SWAP", 100, NOW, "slow")[0])      # 24 h cooldown for slow methods


if __name__ == "__main__":
    unittest.main()
