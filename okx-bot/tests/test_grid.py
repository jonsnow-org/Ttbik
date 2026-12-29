import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "x")
import asyncio
import config, engine, gridbot, okx_client, regime, risk
from marketdata import Candle
from store import Store
from test_engine import FakeMD, Notes, make_user

DAY, HOUR = 86_400_000, 3_600_000
BTC = "BTC-USDT-SWAP"


def downtrend(n=120, end_ts=None, start=200.0, step=-0.8, wobble=1.5):
    end_ts = end_ts or int(time.time() * 1000) - HOUR      # last daily bar closed one hour ago
    out = []
    for i in range(n):
        c = start + step * i + (wobble if i % 2 else -wobble)
        out.append(Candle(end_ts - (n - i) * DAY, c + 1, c + 3, c - 3, c, 1000.0))
    return out


def uptrend(n=120):
    return downtrend(n, step=+0.8)


def hourly(prices, start_ts, spread=0.2):
    return [Candle(start_ts + i * HOUR, p, p + spread, p - spread, p, 1.0) for i, p in enumerate(prices)]


class GridPureTests(unittest.TestCase):
    def test_only_in_confirmed_downtrend(self):
        self.assertIsNotNone(gridbot.grid_params(downtrend()))
        self.assertIsNone(gridbot.grid_params(uptrend()))
        self.assertIsNone(gridbot.grid_params(downtrend(30)))          # not enough history
        p = gridbot.grid_params(downtrend())
        self.assertTrue(gridbot.W_MIN <= p["w"] <= gridbot.W_MAX and 4 <= p["n"] <= 40)

    def test_levels_and_tag_roundtrip(self):
        lo, hi, stop = gridbot.levels(100.0, 0.10)
        self.assertAlmostEqual(lo, 92.0); self.assertAlmostEqual(hi, 112.0); self.assertAlmostEqual(stop, 112 * 1.03)
        g = gridbot.parse_tag(gridbot.grid_tag("123", lo, hi, 10))
        self.assertEqual((g["algo"], g["n"]), ("123", 10)); self.assertAlmostEqual(g["lo"], lo); self.assertAlmostEqual(g["hi"], hi)
        self.assertIsNone(gridbot.parse_tag("copy:a:b"))

    def test_short_grid_profits_on_a_falling_market_and_loses_on_a_spike(self):
        lo, hi, n = 92.0, 112.0, 20
        fall = hourly([100 - 0.1 * i for i in range(80)], 0)           # slides to 92: every held cell is bought back lower
        frac, status = gridbot.simulate_short(fall, 100.0, lo, hi, n)
        self.assertGreater(frac, 0.0); self.assertEqual(status, "running")
        spike = hourly([100, 105, 110, 116, 118], 0)                   # through the top and the 3% stop above it
        frac, status = gridbot.simulate_short(spike, 100.0, lo, hi, n)
        self.assertEqual(status, "stop"); self.assertLess(frac, 0.0)
        frac, status = gridbot.simulate_short(hourly([100] * 200, 0), 100.0, lo, hi, n, max_bars=168)
        self.assertEqual(status, "time")

    def test_regime_allocates_a_small_grid_share(self):
        d = regime.choose(downtrend(), 0, 0, 0, 1)
        self.assertIn("grid", d.strategies); self.assertLessEqual(d.weights["grid"], regime.BASE_WEIGHT["grid"])
        self.assertLessEqual(sum(regime.allocate(["trend", "copy", "lottery", "grid"]).values()), 1 - regime.CASH_RESERVE + 1e-9)


class GridClientTests(unittest.TestCase):
    def test_args_and_allowlist(self):
        a = okx_client.build_grid_args(BTC, 42000, 50000.55, 10, 12.345, 2, 51500, 0.1)
        self.assertEqual(a[a.index("--direction") + 1], "short"); self.assertEqual(a[a.index("--algoOrdType") + 1], "contract_grid")
        self.assertIn("--slTriggerPx", a)

        async def go():
            for bad in (("bot", "dca", "create"), ("bot", "grid", "transfer"), ("bot", "grid"), ("asset", "withdraw", "x")):
                with self.assertRaises(okx_client.OkxError):
                    await okx_client.run_okx(1, bad[0], bad[1], *bad[2:])
        asyncio.run(go())


class GridEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md = FakeMD(); self.notes = Notes(); self.now = time.time()
        self.md.c[(BTC, "1D")] = downtrend(); self.md.px[BTC] = self.md.c[(BTC, "1D")][-1].c
        self._saved = (config.LIVE_ENABLED, engine.okx)

    def tearDown(self):
        config.LIVE_ENABLED, engine.okx = self._saved

    def row(self, **kw):
        return self.store.open_positions(1)

    async def test_paper_grid_opens_within_loss_cap_and_closes_on_stop(self):
        make_user(self.store, amount=1000.0, strategy="auto")
        await engine.tick(self.store, self.notes, self.md, self.now)
        grids = [p for p in self.store.open_positions(1) if p["strategy"] == "grid"]
        self.assertEqual(len(grids), 1)
        p = grids[0]
        g = gridbot.parse_tag(p["reason_open"])
        self.assertEqual(g["algo"], "paper")
        loss_at_stop = p["notional"] * (p["stop"] - p["entry"]) / p["entry"]
        self.assertLessEqual(loss_at_stop, risk.MAX_GRID_LOSS_PCT * 1000.0 + 1e-6)          # never risks more than 3% of the amount
        self.assertLessEqual(p["notional"], 1000.0 * regime.BASE_WEIGHT["grid"] * gridbot.LEV + 1e-6)
        # price rips through the stop: the paper grid is closed with a loss
        first = (p["opened_ts"] // HOUR + 1) * HOUR
        self.md.c[(BTC, "1H")] = hourly([p["entry"] * 1.3], first)
        self.md.px[BTC] = p["entry"] * 1.3
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), False)
        self.assertFalse([x for x in self.store.open_positions(1) if x["strategy"] == "grid"])
        self.assertLess(self.store.closed_positions(1, 5)[0]["pnl"], 0)

    async def test_tiny_amount_skips_the_grid_with_a_reason(self):
        make_user(self.store, amount=20.0, strategy="auto")
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertFalse([x for x in self.store.open_positions(1) if x["strategy"] == "grid"])
        # the unexecutable grid sleeve is now excluded from Auto before any order attempt, and the skip is audited
        self.assertNotIn("Short grid", self.store.user(1)["last_decision"].split("Allocation: ")[1].split(" (")[0])
        rows = [r for r in self.store.recent_audit(1, 50) if "grid_too_small" in (r["detail"] or "")]
        self.assertTrue(rows)

    async def test_okx_minimum_investment_blocks_an_undersized_grid(self):
        async def big_min(inst, lo, hi, n, lev):
            return 500.0
        self.md.grid_min_investment = big_min
        make_user(self.store, amount=1000.0, strategy="auto")
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertFalse([x for x in self.store.open_positions(1) if x["strategy"] == "grid"])
        rows = [r for r in self.store.recent_audit(1, 50) if "grid_too_small" in (r["detail"] or "")]
        self.assertTrue(rows)                                                                # OKX minimum x 1.1 headroom excludes the sleeve

    async def test_live_grid_fails_closed_when_exact_minimum_is_unavailable(self):
        calls = []
        class FakeOkx:
            OkxError = Exception
            async def open_positions(self, uid): return []
            async def pos_mode(self, uid): return "net_mode"
            async def usdt_balance(self, uid): return {"available": 5000.0, "equity": 5000.0}
            async def grid_create(self, *args): calls.append("create"); return "A1"
        engine.okx = FakeOkx(); config.LIVE_ENABLED = True
        async def unavailable(inst, lo, hi, n, lev): return None
        self.md.grid_min_investment = unavailable
        make_user(self.store, amount=2000.0, strategy="auto", mode="live"); self.store.set(1, connected=1)
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(calls, [])
        self.assertFalse([p for p in self.store.open_positions(1) if p["strategy"] == "grid"])
        self.assertTrue(any("refused to guess" in msg for _, msg in self.notes.msgs))

    async def test_live_grid_creates_and_stops_on_kill_switch(self):
        calls = []

        class FakeOkx:
            OkxError = Exception
            async def open_positions(self, uid): return []
            async def pos_mode(self, uid): return "net_mode"
            async def usdt_balance(self, uid): return {"available": 5000.0, "equity": 5000.0}
            async def grid_create(self, uid, inst, lo, hi, n, margin, lev, stop, tick):
                calls.append(("create", inst, round(margin, 2), lev, stop > hi)); return "A1"
            async def grid_details(self, uid, algo): return {"state": "running", "pnl": 0.0}
            async def grid_stop(self, uid, inst, algo): calls.append(("stop", inst, algo))
            async def close_position(self, uid, inst, mode, side): calls.append(("close", inst))
        engine.okx = FakeOkx(); config.LIVE_ENABLED = True
        async def exact_min(inst, lo, hi, n, lev):
            return 5.0
        self.md.grid_min_investment = exact_min
        make_user(self.store, amount=2000.0, strategy="auto", mode="live"); self.store.set(1, connected=1)
        await engine.tick(self.store, self.notes, self.md, self.now)
        creates = [c for c in calls if c[0] == "create"]
        self.assertEqual(len(creates), 1); self.assertEqual(creates[0][3], gridbot.LEV); self.assertTrue(creates[0][4])
        self.assertGreaterEqual(creates[0][2], gridbot.MIN_MARGIN_USDT)
        pos = [p for p in self.store.open_positions(1) if p["strategy"] == "grid"][0]
        self.assertEqual(gridbot.parse_tag(pos["reason_open"])["algo"], "A1")
        # a small profit is left running; 2% of the notional is taken
        notional = pos["notional"]
        FakeOkx.grid_details = lambda self, uid, algo: asyncio.sleep(0, {"state": "running", "pnl": notional * 0.01})
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), True)
        self.assertNotIn("stop", [c[0] for c in calls])
        FakeOkx.grid_details = lambda self, uid, algo: asyncio.sleep(0, {"state": "running", "pnl": notional * 0.021})
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), True)
        self.assertEqual([c for c in calls if c[0] == "stop"], [("stop", pos["inst"], "A1")])
        self.assertAlmostEqual(self.store.closed_positions(1, 5)[0]["pnl"], notional * 0.021)
        # exchange reports the bot stopped (its own stop loss): we record the real pnl
        self.store.add_position(1, strategy="grid", inst=pos["inst"], side="short", mode="live", notional=notional,
                                contracts=None, entry=pos["entry"], stop=pos["stop"], tp=None, reason=pos["reason_open"])
        FakeOkx.grid_details = lambda self, uid, algo: asyncio.sleep(0, {"state": "stopped", "pnl": -7.5})
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), True)
        self.assertFalse([x for x in self.store.open_positions(1) if x["strategy"] == "grid"])
        self.assertIn(-7.5, [round(x["pnl"], 2) for x in self.store.closed_positions(1, 5)])

    def test_paper_replay_takes_the_target(self):
        lo, hi, _ = gridbot.levels(100.0, 0.08)
        down = [Candle(i, 100, 104, 96, 100, 0.0) for i in range(12)]          # swings: the grid banks cell after cell
        pnl, why = gridbot.simulate_short(down, 100.0, lo, hi, 10)
        self.assertEqual(why, "target")
        self.assertGreaterEqual(pnl, gridbot.TAKE_PROFIT)


if __name__ == "__main__":
    unittest.main()


class GridKillSwitchPnlTests(unittest.IsolatedAsyncioTestCase):
    async def test_grid_loss_is_booked_not_zero(self):
        import engine, gridbot
        calls = []

        class FakeOkx:
            async def grid_stop(self, uid, inst, algo): calls.append(("stop", algo))
            async def grid_details(self, uid, algo): return {"state": "stopped", "pnl": -2.5}

        saved = engine.okx
        engine.okx = FakeOkx()
        try:
            pos = {"inst": "BTC-USDT-SWAP", "side": "short", "entry": 100.0, "notional": 50.0, "opened_ts": 0,
                   "reason_open": gridbot.grid_tag("A1", 95, 108, 10)}
            pnl = await engine._grid_stop_pnl(None, 1, pos, True, 104.0)
            self.assertEqual(pnl, -2.5)
            self.assertEqual(calls, [("stop", "A1")])
        finally:
            engine.okx = saved

    async def test_failed_stop_raises_so_the_record_stays_open(self):
        import engine, gridbot

        class FakeOkx:
            async def grid_stop(self, uid, inst, algo): raise RuntimeError("okx down")

        saved = engine.okx
        engine.okx = FakeOkx()
        try:
            pos = {"inst": "BTC-USDT-SWAP", "side": "short", "entry": 100.0, "notional": 50.0, "opened_ts": 0,
                   "reason_open": gridbot.grid_tag("A1", 95, 108, 10)}
            with self.assertRaises(RuntimeError):
                await engine._grid_stop_pnl(None, 1, pos, True, 104.0)
        finally:
            engine.okx = saved


class SmallAccountGridTests(unittest.IsolatedAsyncioTestCase):
    """The exchange minimum, not the sleeve share, decides what a small account can run."""

    async def opened(self, amount, minimum):
        store, md = Store(Path(tempfile.mkdtemp()) / "t.sqlite3"), FakeMD()
        md.c[(BTC, "1D")] = downtrend(); md.px[BTC] = md.c[(BTC, "1D")][-1].c

        async def quote(*a, **k):
            return minimum
        md.grid_min_investment = quote
        make_user(store, amount=amount, strategy="auto")
        await engine.tick(store, Notes(), md, time.time())
        return [p for p in store.open_positions(1) if p["strategy"] == "grid"]

    async def test_minimum_grid_opens_and_its_stop_stays_within_two_percent(self):
        grids = await self.opened(70.0, 2.6)
        self.assertEqual(len(grids), 1)
        p = grids[0]
        self.assertEqual(gridbot.parse_tag(p["reason_open"])["n"], gridbot.CELLS)
        self.assertAlmostEqual(p["notional"], 2.6 * 1.1 * gridbot.LEV)
        self.assertLessEqual(p["notional"] * (p["stop"] - p["entry"]) / p["entry"], 70.0 * gridbot.FLOOR_RISK)

    async def test_too_expensive_minimum_is_still_refused(self):
        self.assertEqual(await self.opened(70.0, 9.0), [])
