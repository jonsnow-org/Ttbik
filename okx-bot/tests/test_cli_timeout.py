"""A CLI timeout must stay a timeout: never ProcessLookupError, never a lost finished answer, never a retried write."""
import asyncio, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import okx_client as okx


async def _stall(seconds):
    """Block the event loop, as CPU/IO starvation on the small host does."""
    time.sleep(seconds)


class ExecTimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_finished_cli_answer_survives_a_late_timeout(self):
        # the CLI finishes quickly, but the loop only resumes after the timeout: the answer must be kept
        real_exec = okx._exec_now
        rc, out, err = await _run_with_stall(["sh", "-c", "sleep 0.05; echo '[{\"ok\":1}]'"], timeout=0.1, stall=0.6)
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), '[{"ok":1}]')
        self.assertIs(okx._exec_now, real_exec)

    async def test_hung_cli_timeout_is_okx_timeout_even_if_process_already_exited(self):
        # parent exits but a grandchild holds stdout open: communicate cannot finish, and the parent is already reaped
        with self.assertRaises(okx.OkxError) as cm:
            await okx._exec_now(["sh", "-c", "sleep 3 & exit 0"], 1, 0.3, None)
        self.assertEqual(str(cm.exception), "timeout")

    async def test_hung_cli_is_killed_and_reported_as_timeout(self):
        started = time.monotonic()
        with self.assertRaises(okx.OkxError) as cm:
            await okx._exec_now(["sh", "-c", "sleep 5"], 1, 0.3, None)
        self.assertEqual(str(cm.exception), "timeout")
        self.assertLess(time.monotonic() - started, 3)

    async def test_stalled_loop_after_exit_never_raises_process_lookup_error(self):
        try:
            await _run_with_stall(["sh", "-c", "sleep 0.05; echo '[]'"], timeout=0.1, stall=0.5)
        except ProcessLookupError:
            self.fail("ProcessLookupError escaped the timeout handler")
        except okx.OkxError as e:
            self.assertEqual(str(e), "timeout")


async def _run_with_stall(args, timeout, stall):
    task = asyncio.ensure_future(okx._exec_now(args, 1, timeout, None))
    await asyncio.sleep(0)          # let the subprocess start
    await asyncio.sleep(0.01)
    _stall_sync(stall)
    return await task


def _stall_sync(seconds):
    time.sleep(seconds)


class RetryPolicyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.orig = okx._exec
        self.sleep = okx.asyncio.sleep

        async def fast(_):
            await self.sleep(0)
        okx.asyncio.sleep = fast
        okx._health.clear()

    def tearDown(self):
        okx._exec = self.orig
        okx.asyncio.sleep = self.sleep

    async def test_read_timeout_is_retried(self):
        calls = []

        async def fake(args, tg_id, timeout=45.0, env_extra=None):
            calls.append(args)
            if len(calls) == 1:
                raise okx.OkxError("timeout")
            return 0, "[]", ""
        okx._exec = fake
        self.assertEqual(await okx.run_okx(21, "account", "positions"), [])
        self.assertEqual(len(calls), 2)

    async def test_write_timeout_is_never_retried(self):
        for module, action, extra in (("swap", "place", ()), ("swap", "close", ()), ("swap", "cancel", ()),
                                      ("spot", "place", ()), ("swap", "algo", ("place",))):
            calls = []

            async def fake(args, tg_id, timeout=45.0, env_extra=None):
                calls.append(args)
                raise okx.OkxError("timeout")
            okx._exec = fake
            with self.assertRaises(okx.OkxError):
                await okx.run_okx(22, module, action, *extra)
            self.assertEqual(len(calls), 1, (module, action, extra))


class ManagePositionsTimeoutTests(unittest.IsolatedAsyncioTestCase):
    """A transient failure reading OKX positions must not abort the user's cycle, and paper positions keep being managed."""

    def setUp(self):
        import config, engine
        from store import Store
        from test_engine import FakeMD, Notes, make_user
        self.config, self.engine = config, engine
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md, self.notes = FakeMD(), Notes()
        make_user(self.store, mode="live")
        self.store.set(1, connected=1)
        self.old = (engine.okx, config.LIVE_ENABLED, config.LIVE_ALLOWLIST)
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST = True, {1}

    def tearDown(self):
        self.engine.okx, self.config.LIVE_ENABLED, self.config.LIVE_ALLOWLIST = self.old

    def _positions(self):
        live = self.store.add_position(1, strategy="trend", inst="ETH-USDT-SWAP", side="long", mode="live", notional=10.0,
                                       contracts=1.0, entry=100.0, stop=90.0, tp=None, reason="t", exchange_pos_id="p1")
        paper = self.store.add_position(1, strategy="trend", inst="BTC-USDT-SWAP", side="long", mode="paper", notional=10.0,
                                        contracts=1.0, entry=100.0, stop=50.0, tp=None, reason="t")
        return live, paper

    async def _run(self, exc):
        engine = self.engine
        calls = []

        class Failing:
            async def open_positions(self, uid):
                raise exc

        async def fake_price(inst):
            calls.append(inst)
            return 100.0
        engine.okx = Failing()
        self.md.last_price = fake_price
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), True)
        return calls

    async def test_transient_positions_timeout_does_not_fail_the_cycle_and_paper_positions_continue(self):
        self._positions()
        calls = await self._run(okx.TransientOkxError("timeout"))
        self.assertIn("BTC-USDT-SWAP", calls)          # the paper position was still managed
        rows = self.store.db.execute("select detail from audit where event='manage_error'").fetchall() if hasattr(self.store, "db") else None
        if rows is not None:
            self.assertTrue(any("positions" in str(r[0]) for r in rows))

    async def test_non_transient_positions_error_still_propagates(self):
        self._positions()
        with self.assertRaises(okx.OkxError):
            await self._run(okx.OkxError("Error: No credentials found."))

    async def test_process_user_continues_after_transient_positions_timeout(self):
        self._positions()
        engine = self.engine

        class Failing:
            async def open_positions(self, uid):
                raise okx.TransientOkxError("timeout")
        engine.okx = Failing()
        reached = []
        orig = engine.patient.has_lots

        def spy(*a, **k):
            reached.append(1)
            return orig(*a, **k)
        engine.patient.has_lots = spy
        try:
            await engine.process_user(self.store, self.md, self.notes, self.store.user(1), {}, engine.regime.choose([], 0, 0),
                                      int(time.time() * 1000))
        finally:
            engine.patient.has_lots = orig
        self.assertTrue(reached)       # process_user went on past manage_positions
