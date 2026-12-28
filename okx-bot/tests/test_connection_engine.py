import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, engine, okx_client
from store import Store
from test_engine import FakeMD, Notes, make_user, breakout_series

BTC = "BTC-USDT-SWAP"


class EngineConnectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Path(tempfile.mkdtemp()) / "t.sqlite3"
        self.store = Store(self.db)
        self.md = FakeMD()
        self.now = time.time()
        self.md.c[(BTC, "1D")] = breakout_series(int(self.now * 1000))
        self.md.px[BTC] = 110.0
        self.notes = Notes()
        make_user(self.store, uid=7, mode="live")
        self.store.set(7, connected=1)
        self._orig = engine.process_user
        okx_client._health.clear()

    def tearDown(self):
        engine.process_user = self._orig

    def relink_msgs(self):
        return [m for u, m in self.notes.msgs if u == 7 and "link" in m.lower() and "lost" in m.lower()]

    def fail_with(self, exc):
        async def boom(*a, **k):
            raise exc
        engine.process_user = boom

    async def test_lost_login_alert_is_not_repeated_after_restart_five_minutes_later(self):
        self.fail_with(okx_client.OkxError("Error: No credentials found."))
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(len(self.relink_msgs()), 1)
        # simulate a redeploy: new process (fresh in-memory state) and a fresh Store on the same database, 5 minutes later
        okx_client._health.clear()
        self.store = Store(self.db)
        real = time.time
        time.time = lambda: real() + 300
        try:
            await engine.tick(self.store, self.notes, self.md, self.now)
            await engine.tick(self.store, self.notes, self.md, self.now)
        finally:
            time.time = real
        self.assertEqual(len(self.relink_msgs()), 1)

    async def test_transient_refresh_failure_with_login_hint_sends_no_relink_alert(self):
        self.fail_with(okx_client.TransientOkxError("Error: Token refresh failed.\nHint: Run `okx auth login` to re-authenticate."))
        for _ in range(3):
            await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(self.relink_msgs(), [])
        self.assertEqual(self.store.user(7)["connected"], 1)

    async def test_long_outage_is_mentioned_once_and_recovery_is_confirmed_once(self):
        async def down(*a, **k):
            okx_client._mark(7, "transient")
        engine.process_user = down
        okx_client._health[7] = {"kind": "transient", "transient_since": time.time() - 3600}
        async def down2(*a, **k):
            pass
        engine.process_user = down2
        await engine.tick(self.store, self.notes, self.md, self.now)
        await engine.tick(self.store, self.notes, self.md, self.now)
        outage = [m for u, m in self.notes.msgs if "temporarily unreachable" in m]
        self.assertEqual(len(outage), 1)

        async def up(*a, **k):
            okx_client._mark(7, "ok")
        engine.process_user = up
        await engine.tick(self.store, self.notes, self.md, self.now)
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(len([m for u, m in self.notes.msgs if "connection to OKX is back" in m]), 1)

    async def test_recovery_after_lost_login_is_confirmed_and_next_loss_alerts_again(self):
        self.fail_with(okx_client.OkxError("Error: No credentials found."))
        await engine.tick(self.store, self.notes, self.md, self.now)

        async def up(*a, **k):
            okx_client._mark(7, "ok")
        engine.process_user = up
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(len([m for u, m in self.notes.msgs if "link is back" in m]), 1)
        self.fail_with(okx_client.OkxError("Error: No credentials found."))
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(len(self.relink_msgs()), 2)
