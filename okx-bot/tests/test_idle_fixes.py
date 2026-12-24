import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import engine, marketdata
from store import Store
from test_engine import FakeMD, Notes, BTC, breakout_series, make_user


class HaltTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md = FakeMD()
        self.now = 1_798_000_000.0 - (1_798_000_000 % 86400) + 10 * 3600     # a fixed 10:00 UTC: the 18:00 UTC daily summary must not depend on when CI runs
        self.md.c[(BTC, "1D")] = breakout_series(int(self.now * 1000))
        self.md.px[BTC] = 110.0
        self.notes = Notes()
        make_user(self.store)

    async def test_stale_halt_with_nothing_to_reconcile_clears_itself(self):
        self.store.meta_set("trade_halt:1", f"{BTC}:close_pending")      # no order and no position needs reconciling
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(self.store.meta_get("trade_halt:1"), "")
        self.assertEqual(len(self.store.open_positions(1)), 1)           # and trading went on
        self.assertFalse([m for m in self.notes.msgs if "still unconfirmed" in m[1]])

    async def test_real_halt_blocks_entries_and_tells_the_user_once_a_day(self):
        self.store.meta_set("pending_order:1", '{"inst": "%s"}' % BTC)   # an order still awaits reconciliation
        self.store.meta_set("trade_halt:1", f"{BTC}:pending_order_reconciliation")
        await engine.tick(self.store, self.notes, self.md, self.now)
        await engine.tick(self.store, self.notes, self.md, self.now + 20)
        self.assertEqual(self.store.open_positions(1), [])
        self.assertFalse(self.notes.msgs)                                # a halt that may still heal itself is quiet
        await engine.tick(self.store, self.notes, self.md, self.now + 3700)
        await engine.tick(self.store, self.notes, self.md, self.now + 3720)
        notices = [m for m in self.notes.msgs if "still unconfirmed" in m[1]]
        self.assertEqual(len(notices), 1)
        self.assertIn(BTC, notices[0][1])
        self.assertTrue(self.store.meta_get("trade_halt:1"))


class OpenInterestWarmTests(unittest.IsolatedAsyncioTestCase):
    async def test_samples_without_a_signal_and_does_not_duplicate_within_45s(self):
        calls = []

        async def fake_get(path, params, ttl=30.0):
            calls.append(dict(params))
            return [{"instId": "TEST-USDT-SWAP", "oi": "1000"}, {"instId": "OTHER-USDT-SWAP", "oi": "5"}]

        old = marketdata.get_ok
        marketdata._oi_samples.pop("TEST-USDT-SWAP", None)
        try:
            marketdata.get_ok = fake_get
            self.assertEqual(await marketdata.warm_open_interest(["TEST-USDT-SWAP", "TEST-USDT-SWAP"]), 1)
            self.assertEqual(await marketdata.warm_open_interest(["TEST-USDT-SWAP"]), 0)   # within 45 s
        finally:
            marketdata.get_ok = old
        self.assertEqual(calls, [{"instType": "SWAP"}] * 2)               # one bulk request per warm-up, never one per instrument
        self.assertNotIn("OTHER-USDT-SWAP", marketdata._oi_samples)
        self.assertEqual(len(marketdata._oi_samples["TEST-USDT-SWAP"]), 1)
        # a sample older than ten minutes makes the 10-minute change available
        marketdata._oi_samples["TEST-USDT-SWAP"].appendleft((time.time() - 700, 900.0))
        self.assertAlmostEqual(marketdata.oi_change_10m_pct("TEST-USDT-SWAP", 990.0), 10.0, places=6)

    async def test_failure_returns_zero_and_never_raises(self):
        async def boom(*a, **k):
            raise RuntimeError("network down")
        old = marketdata.get_ok
        try:
            marketdata.get_ok = boom
            self.assertEqual(await marketdata.warm_open_interest(["X-USDT-SWAP"]), 0)
        finally:
            marketdata.get_ok = old


if __name__ == "__main__":
    unittest.main()
