import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "x")

import engine, regime, risk
from store import Store
from strategies.base import Signal
from test_engine import FakeMD, Notes, make_user
from test_grid import downtrend

BTC = "BTC-USDT-SWAP"


def dt(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts / 1000, timezone.utc).strftime("%Y-%m-%d")


class SmallAccountCopyFloor(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md = FakeMD(); self.notes = Notes()
        self.md.c[(BTC, "1D")] = downtrend()
        self._okx = engine.okx
        placed = self.placed = []

        class FakeOkx:
            OkxError = Exception
            contracts_for = staticmethod(engine.okx_client.contracts_for)
            async def open_positions(self, uid): return []
            async def pos_mode(self, uid): return "net_mode"
            async def usdt_balance(self, uid): return {"available": 1000.0, "equity": 1000.0}
            async def set_leverage(self, uid, inst, lev, mode): pass
            async def place_market(self, *a, **k):
                placed.append(a); raise RuntimeError("stop before exchange")
            def __getattr__(self, name):
                async def f(*a, **k): raise RuntimeError(name)
                return f
        engine.okx = FakeOkx()

    def tearDown(self):
        engine.okx = self._okx

    async def open_copy(self, amount, share, stop, ct=0.01, min_sz=1.0, price=1500.0):
        make_user(self.store, amount=amount, strategy="auto", mode="live")
        self.md.px[BTC] = price
        async def inst(_):
            return {"ctVal": ct, "minSz": min_sz, "lotSz": min_sz, "tickSz": 0.1}
        self.md.instrument = inst
        sig = Signal("copy", BTC, "long", price, stop, None, "copy:x", int(time.time() * 1000))
        u = self.store.user(1)
        try:
            await engine._open(self.store, self.md, self.notes, u, engine.REGISTRY["copy"], sig, True,
                               self.store.open_positions(1), share, 1.0)
        except RuntimeError:
            pass
        return [r["detail"] for r in self.store.recent_audit(1, 20)]
        return [r["detail"] for r in self.store.recent_audit(1, 20)]

    async def test_min_contract_allowed_within_account_floor(self):
        # 13 USDT sleeve -> 1.5% x 0.8 = 0.156; the minimum contract risks ~0.22,
        # and the account-floor allowance after the exchange/strategy scaling is 0.39 USDT.
        audit = await self.open_copy(65.0, 0.20, 1480.0)
        self.assertTrue(any("limit 0.39" in (d or "") for d in audit), audit)

    async def test_min_contract_above_account_floor_is_refused(self):
        audit = await self.open_copy(65.0, 0.30, 1441.0)      # risk ~0.61 > 0.4875
        self.assertTrue(any("min_contract_too_risky" in (d or "") for d in audit), audit)

    def test_ceiling_still_applies_without_override(self):
        n, why = risk.size_trade(20.0, 100.0, 92.01, 0.005, 3, 4.73, min_contract_budget=10.0)
        self.assertEqual((n, why), (0.0, "min_contract_too_risky"))


class GridSleeveForSmallAccounts(unittest.IsolatedAsyncioTestCase):
    async def test_small_account_drops_grid_and_reallocates(self):
        store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        md = FakeMD(); md.c[(BTC, "1D")] = downtrend()
        d = regime.choose(md.c[(BTC, "1D")], 0, 0, 1, 1)
        self.assertIn("grid", d.strategies)
        sig = engine.REGISTRY["grid"].signal_from(BTC, md.c[(BTC, "1D")]) if hasattr(engine.REGISTRY["grid"], "signal_from") else None
        sig = sig or engine.REGISTRY["grid"].signal(BTC, md.c[(BTC, "1D")])
        async def quote(*_):
            return 48.6
        md.grid_min_investment = quote
        out = await engine.auto_decision_for_account(store, md, d, {"grid": [sig]}, {"tg_id": 1, "amount": 65.0}, [], True)
        self.assertNotIn("grid", out.strategies)
        self.assertIn("copy", out.strategies)
        self.assertGreater(out.weights["copy"], d.weights["copy"])
        self.assertLessEqual(max(out.weights.values()), regime.MAX_SINGLE + 1e-9)
        self.assertIn("grid", d.strategies)                      # shared decision untouched

    async def test_large_account_keeps_grid(self):
        store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        md = FakeMD(); md.c[(BTC, "1D")] = downtrend()
        d = regime.choose(md.c[(BTC, "1D")], 0, 0, 1, 1)
        g = engine.REGISTRY["grid"]
        sig = (g.signal_from if hasattr(g, "signal_from") else g.signal)(BTC, md.c[(BTC, "1D")])
        async def quote(*_):
            return 5.0
        md.grid_min_investment = quote
        out = await engine.auto_decision_for_account(store, md, d, {"grid": [sig]}, {"tg_id": 1, "amount": 100000.0}, [], True)
        self.assertIn("grid", out.strategies)


class ProtectionAuditDedup(unittest.IsolatedAsyncioTestCase):
    async def test_cooldown_block_logged_once_per_bar(self):
        store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        md = FakeMD(); notes = Notes()
        make_user(store, amount=65.0, strategy="auto")
        md.px[BTC] = 50000.0
        now = int(time.time() * 1000)
        pid = store.add_position(1, strategy="copy", inst=BTC, side="long", mode="paper", notional=10, contracts=None,
                                 entry=50000, stop=46000, tp=None, reason="x")
        store.close_position(pid, 49000, -1.0, "stop loss")
        sig = Signal("copy", BTC, "long", 50000.0, 46000.0, None, "copy:x", now)
        u = store.user(1)
        for _ in range(5):
            await engine._open(store, md, notes, u, engine.REGISTRY["copy"], sig, False, [], 0.3, 1.0)
        rows = [r for r in store.recent_audit(1, 50) if r["event"] == "protection"]
        self.assertEqual(len(rows), 1, rows)


if __name__ == "__main__":
    unittest.main()
