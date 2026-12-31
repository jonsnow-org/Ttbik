import math, os, random, statistics, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "x")

import engine, labels, regime, resmom, risk, strategy_governor
from store import Store
from strategies.base import Signal
from test_engine import FakeMD, Notes, breakout_series, make_user

D = resmom.DAY
BTC = "BTC-USDT-SWAP"


def coin(i):
    return f"C{i:02d}-USDT-SWAP"


def history(n=24, days=200, end=20000, seed=1):
    rng = random.Random(seed)
    mk = [rng.gauss(0, 0.02) for _ in range(days)]
    out = {}
    for i in range(n):
        px, bars = 100.0, []
        for k in range(days):
            px *= math.exp((0.5 + i / n) * mk[k] + (i - n / 2) * 0.0008 + rng.gauss(0, 0.01))
            bars.append(((end - days + 1 + k) * D, px, 1e7 + i * 1e6))
        out[coin(i)] = bars
    return out


class MD(FakeMD):
    def __init__(self, data):
        super().__init__()
        self.data, self.calls, self.fail = data, 0, False

    async def swap_instruments(self):
        return [{"instId": k, "instCategory": "1", "state": "live", "listTime": str(v[0][0])} for k, v in self.data.items()]

    async def daily_utc(self, inst, limit):
        self.calls += 1
        if self.fail:
            raise RuntimeError("down")
        return self.data[inst][-limit:]


class MathTests(unittest.TestCase):
    def test_parameters_are_the_tested_ones(self):
        self.assertEqual((resmom.UNIVERSE, resmom.MARKET, resmom.MIN_AGE_DAYS, resmom.MIN_LIQUIDITY), (40, 20, 90, 2e6))
        self.assertEqual((resmom.BETA_N, resmom.MOM_N, resmom.IVOL_N, resmom.PER_SIDE, resmom.KEEP_WITHIN, resmom.EVERY_DAYS),
                         (60, 28, 30, 4, 8, 7))
        self.assertEqual((risk.RESMOM_RISK, risk.RESMOM_CAP, risk.RESMOM_MIN_CONTRACT_RISK, risk.EXISTING_AUTO_RISK_SCALE),
                         (0.0015, 0.012, 0.005, 0.8))
        self.assertEqual(resmom.STRATEGY.risk_per_trade, risk.RESMOM_RISK)
        self.assertEqual((resmom.stop_distance(0.001), resmom.stop_distance(0.05), resmom.stop_distance(0.5)), (0.03, 3 * 0.05, 0.3))

    def test_hard_limits_unchanged(self):
        self.assertEqual((risk.DAILY_LOSS_CAP_PCT, risk.KILL_DRAWDOWN_PCT, risk.MAX_LEVERAGE, risk.MAX_PORTFOLIO_RISK_PCT),
                         (0.05, 0.15, 3, 0.03))

    def test_score_matches_a_direct_regression(self):
        bars = history(1)[coin(0)]
        n = len(bars)
        s = resmom.Series(bars, bars[0][0] // D, n)
        rng = random.Random(7)
        mk = {k: rng.gauss(0, 0.02) + 0.5 * (s.ret(k) or 0) for k in range(n)}
        r = {k: math.log(bars[k][1] / bars[k - 1][1]) for k in range(1, n)}
        i = n - 1
        res = []
        for k in range(i - 29, i + 1):
            w = range(k - 60, k)
            b = statistics.linear_regression([mk[j] for j in w], [r[j] for j in w]).slope
            res.append(r[k] - b * mk[k])
        self.assertAlmostEqual(resmom.score(s, mk, i), sum(res[-28:]) / statistics.stdev(res), places=9)

    def test_selection_and_hysteresis(self):
        sc = {coin(i): float(100 - i) for i in range(30)}
        first = resmom.select(sc, {})
        self.assertEqual({k for k, v in first.items() if v == "long"}, {coin(i) for i in range(4)})
        self.assertEqual({k for k, v in first.items() if v == "short"}, {coin(i) for i in range(26, 30)})
        nxt = resmom.select(sc, {coin(7): "long", coin(8): "long", coin(22): "short"})
        self.assertEqual({k for k, v in nxt.items() if v == "long"}, {coin(7), coin(0), coin(1), coin(2)})
        self.assertEqual(nxt[coin(22)], "short")
        self.assertEqual(resmom.select({coin(i): 1.0 for i in range(11)}, {}), {})

    def test_universe_rules(self):
        row = lambda c, **k: {"instId": c + "-USDT-SWAP", "instCategory": "1", "state": "live", "listTime": str(100 * D), **k}
        got = resmom.candidates([row("BTC"), row("XAU", instCategory="4"), row("PAXG"), row("TEST1"), row("NEW", listTime=str(150 * D)),
                                 row("OLD", state="suspend"), {"instId": "BTC-USD-SWAP", "instCategory": "1"}], 200)
        self.assertEqual(list(got), [BTC])

    def test_book_respects_age_liquidity_and_lab(self):
        data = history(24)
        data["LAB-USDT-SWAP"] = [(t, c * (1.02 ** k), 9e9) for k, (t, c, _) in enumerate(data[coin(23)])]
        data["YOUNG-USDT-SWAP"] = [(t, c * (1.02 ** k), 9e9) for k, (t, c, _) in enumerate(data[coin(1)][-80:])]
        data["THIN-USDT-SWAP"] = [(t, c * (1.02 ** k), 1e6) for k, (t, c, _) in enumerate(data[coin(2)])]
        b = resmom._compute(data, 20000, {})
        names = {t["inst"] for t in b["targets"]}
        self.assertEqual((len(names), b["scored"]), (8, 24))
        self.assertFalse(names & {"LAB-USDT-SWAP", "YOUNG-USDT-SWAP", "THIN-USDT-SWAP"})

    def test_schedule(self):
        wed = 20445 + (6 - 20445) % 7
        self.assertEqual(time.gmtime(wed * 86400).tm_wday, 2)
        self.assertEqual(resmom.rebalance_day((wed + 1) * D), wed)
        self.assertEqual(resmom.rebalance_day((wed + 7) * D + 5), wed)
        self.assertEqual(resmom.rebalance_day((wed + 8) * D), wed + 7)

    def test_leverage_keeps_liquidation_beyond_the_stop(self):
        self.assertEqual([resmom.leverage_for(d, 3) for d in (0.05, 0.2, 0.4, 0.5)], [3, 2, 1, 1])
        self.assertEqual(resmom.leverage_for(0.05, 1), 1)

    def test_only_this_method_is_exempt(self):
        self.assertEqual(strategy_governor.OWNER_EXEMPT, {"resmom": "owner decision Dec 30 2026"})
        self.assertFalse(strategy_governor.owner_exempt("momentum4h"))
        self.assertNotEqual(labels.method("ar", "resmom"), "resmom")
        self.assertNotEqual(labels.reason("ar", resmom.CLOSE_REASON), resmom.CLOSE_REASON)


class RefreshTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.day = 20000 - (20000 - resmom.PHASE) % 7
        self.md = MD(history(20, 200, self.day + 2))
        p = patch.object(resmom, "FETCH_GAP_S", 0)
        p.start()
        self.addCleanup(p.stop)

    async def test_weekly_build_then_daily_update(self):
        now = (self.day + 2) * D + 120_000
        b = await resmom.refresh(self.store, self.md, now)
        self.assertEqual((b["day"], b["vol_day"], self.md.calls), (self.day, self.day + 1, 20))
        self.assertEqual(len(resmom.signals(resmom.book(self.store), now)), 8)
        await resmom.refresh(self.store, self.md, now)
        self.assertEqual(self.md.calls, 20)
        later = now + D
        self.assertEqual(resmom.signals(resmom.book(self.store), later), [])
        b2 = await resmom.refresh(self.store, self.md, later)
        self.assertEqual(self.md.calls, 28)
        self.assertEqual([t["inst"] for t in b2["targets"]], [t["inst"] for t in b["targets"]])

    async def test_failed_data_keeps_the_old_book_and_opens_nothing(self):
        old = {"day": self.day - 7, "vol_day": self.day - 1, "targets": []}
        resmom.save(self.store, old)
        self.md.fail = True
        now = (self.day + 1) * D + 120_000
        with self.assertRaises(RuntimeError):
            await resmom.refresh(self.store, self.md, now)
        self.assertEqual(resmom.book(self.store), old)

    async def test_test_doubles_start_nothing(self):
        resmom._task = None
        resmom.schedule(self.store, FakeMD(), (self.day + 1) * D + 120_000)
        self.assertIsNone(resmom._task)


class EngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md, self.notes = FakeMD(), Notes()
        self.now = int(time.time() * 1000)
        self.day = resmom.rebalance_day(self.now)
        self.d = regime.choose(breakout_series(self.now), 0, 0)
        self.d.strategies, self.d.weights = [], {}
        make_user(self.store, amount=70.0, strategy="auto")
        self.targets = [{"inst": coin(i), "side": "long" if i < 4 else "short", "close": 100.0, "dist": 0.1, "cost": 0.002}
                        for i in range(8)]
        self.md.px.update({t["inst"]: 100.0 for t in self.targets})
        self.save()

    def save(self, targets=None):
        resmom.save(self.store, {"day": self.day, "vol_day": resmom.last_closed_day(self.now),
                                 "targets": self.targets if targets is None else targets})

    async def run_user(self):
        await engine.process_user(self.store, self.md, self.notes, self.store.user(1), {}, self.d, self.now)
        return resmom.mine(self.store.open_positions(1))

    def add(self, inst, strategy="resmom", side="long", notional=1.0, opened=None):
        self.md.px[inst] = 100.0
        return self.store.add_position(1, strategy=strategy, inst=inst, side=side, mode="paper", notional=notional, contracts=None,
                                       entry=100, stop=90 if side == "long" else 110, tp=None, reason="x",
                                       opened_ts_ms=opened or self.now - 30 * 3_600_000)

    async def test_dedicated_resmom_sleeve_is_processed_before_other_auto_methods(self):
        events = []
        self.d.strategies, self.d.weights = ["trend"], {"trend": 0.5}
        sig = Signal("trend", BTC, "long", 100.0, 90.0, None, "test", self.now)

        async def reserve_resmom(*args, **kwargs):
            events.append("resmom")

        async def open_regular(*args, **kwargs):
            events.append("trend")
            return False

        async def noop(*args, **kwargs):
            return

        with patch.object(engine, "_open_resmom", reserve_resmom):
            with patch.object(engine, "_open", open_regular):
                with patch.object(engine.patient, "buy_step", noop):
                    with patch.object(engine.patient, "grid_step", noop):
                        await engine.process_user(
                            self.store, self.md, self.notes, self.store.user(1), {"trend": [sig]}, self.d, self.now,
                        )
        self.assertEqual(events, ["resmom", "trend"])

    async def test_auto_opens_the_whole_book_at_tested_risk(self):
        pos = await self.run_user()
        self.assertEqual(len(pos), 8)
        for p in pos:
            self.assertAlmostEqual(risk.trade_risk_amount(p["notional"], p["entry"], p["stop"], 0.002), 70 * 0.0015, places=6)
        self.assertEqual(len(await self.run_user()), 8)

    async def test_stop_is_anchored_to_the_entry(self):
        self.md.px[coin(0)] = 120.0
        p = [p for p in await self.run_user() if p["inst"] == coin(0)][0]
        self.assertAlmostEqual(p["stop"], 108.0)

    async def test_not_outside_auto_or_okx(self):
        make_user(self.store, amount=70.0, strategy="trend")
        self.assertEqual(await self.run_user(), [])
        make_user(self.store, amount=70.0, strategy="auto")
        with patch.object(engine.exchanges, "of", lambda uid: "binance"):
            self.assertEqual(await self.run_user(), [])

    async def test_kill_switch_still_applies(self):
        with patch.object(risk, "kill_switch", lambda *a: True):
            self.assertEqual(await self.run_user(), [])
        self.assertTrue(self.store.user(1)["paused"])

    async def test_daily_loss_cap_blocks(self):
        with patch.object(risk, "daily_loss_exceeded", lambda *a: True):
            self.assertEqual(await self.run_user(), [])

    async def test_sleeve_cap(self):
        self.add("OLD-USDT-SWAP", notional=8.0, opened=self.now)      # 0.81 of 0.84 used
        pos = await self.run_user()
        self.assertLessEqual(risk.portfolio_risk_used(pos), 70 * 0.012 + 1e-3)

    async def test_shared_portfolio_cap(self):
        self.add(BTC, "trend", notional=21.0)
        self.assertEqual(await self.run_user(), [])

    async def test_own_slots(self):
        for i in range(20):
            self.add(f"X{i}-USDT-SWAP", "copy", notional=0.1)
        self.assertEqual(len(await self.run_user()), 8)
        self.assertEqual(risk.open_count(self.store.open_positions(1), "trend"), 20)

    async def test_busy_coin_and_same_day_reentry(self):
        self.add(coin(0), "copy", notional=0.5)
        pid = self.add(coin(1))
        self.store.close_position(pid, 101, 0.01, "x", exit_ts_ms=self.now)
        names = {p["inst"] for p in await self.run_user()}
        self.assertFalse(names & {coin(0), coin(1)})
        self.assertEqual(len(names), 6)

    async def test_rebalance_exit(self):
        before = self.day * D
        self.add(coin(0), opened=before)
        self.add("GONE-USDT-SWAP", opened=before)
        self.add(coin(5), side="long", opened=before)
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1))
        self.assertEqual([p["inst"] for p in self.store.open_positions(1)], [coin(0)])
        self.assertFalse(resmom.should_exit(None, {"inst": "GONE", "side": "long", "opened_ts": 0}))

    async def test_smallest_contract_on_seventy_usdt(self):
        seen = []
        real = risk.size_trade

        def spy(*a, **k):
            out = real(*a, **k)
            seen.append(out)
            return 0.0, "min_contract_too_risky"

        sig = resmom.signals(resmom.book(self.store), self.now)[0]
        for ct in (0.03, 0.04):                                       # 3 and 4 USDT: 0.306 and 0.408 at risk, limit 0.35
            async def info(uid, md, inst, ct=ct):
                return {"ctVal": ct, "minSz": 1.0, "lotSz": 1.0, "tickSz": 0.1}
            with patch.object(engine.exchanges, "instrument", info), patch.object(risk, "size_trade", spy):
                await engine._open(self.store, self.md, self.notes, self.store.user(1), resmom.STRATEGY, sig, True, [])
        self.assertEqual(seen, [(3.0, "min_contract"), (0.0, "min_contract_too_risky")])
        self.assertEqual(self.notes.msgs, [])

    async def test_existing_auto_methods_run_at_eighty_percent(self):
        self.md.px[BTC] = 100.0
        strat = engine.REGISTRY["trend"]

        async def used(scale, ts):
            with patch.object(risk, "EXISTING_AUTO_RISK_SCALE", scale):
                await engine._open(self.store, self.md, self.notes, self.store.user(1), strat,
                                   Signal("trend", BTC, "long", 100.0, 90.0, None, "t", ts), False, [], 0.5, apply_learning=False)
            p = self.store.open_positions(1)[0]
            self.store.close_position(p["id"], 100, 0.0, "x", exit_ts_ms=self.now - 3 * D)
            return p["notional"]

        full = await used(1.0, 1)
        self.assertAlmostEqual(await used(0.8, 2), 0.8 * full, places=6)
        self.assertEqual(risk.existing_auto_scale("trend", False), 1.0)
        self.assertEqual(risk.existing_auto_scale("manual", True), 1.0)

    async def test_market_gate(self):
        sig = resmom.signals(resmom.book(self.store), self.now)[0]
        ctx = {"funding_rate": 0.0, "spread_pct": 0.0005, "oi_change_10m_pct": None,
               "bid_depth_10bps_usdt": 1000.0, "ask_depth_10bps_usdt": 1000.0}

        async def get(inst):
            return ctx
        self.md.derivatives_context = get
        resmom._gate_wait.clear()
        self.assertEqual(await resmom.entry_gate(self.md, sig, 1.0), "")
        ctx["funding_rate"] = 0.01
        self.assertEqual(await resmom.entry_gate(self.md, sig, 1.0), "long_funding_crowded")
        self.assertEqual(await resmom.entry_gate(self.md, sig, 1.0), "waiting")
        resmom._gate_wait.clear()


if __name__ == "__main__":
    unittest.main()


class ManualModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_weekly_book_reaches_manual_users_once_per_coin(self):
        import tempfile, time as _t
        from pathlib import Path
        from unittest.mock import patch
        import manual, store as st
        now = int(_t.time() * 1000)
        day, today = resmom.rebalance_day(now), resmom.last_closed_day(now)
        state = {"day": day, "vol_day": today, "scored": 40,
                 "targets": [{"inst": "WIF-USDT-SWAP", "side": "short", "score": -2, "close": 1.0, "dist": 0.2, "cost": 0.002}]}
        s = st.Store(Path(tempfile.mkdtemp()) / "t.db")
        resmom.save(s, state)
        sent = []
        async def send(uid, sig):
            sent.append((uid, sig.strategy, sig.inst, sig.side))
        with patch.object(s, "feed_users", return_value=[{"tg_id": 7}]), \
             patch.object(manual, "_patient_signals", return_value=[]):
            await manual.push(s, None, send, {}, 1, now)
            await manual.push(s, None, send, {}, 1, now)
        self.assertEqual(sent, [(7, "resmom", "WIF-USDT-SWAP", "short")])
        self.assertIn(("resmom", "WIF-USDT-SWAP", "short"), manual.LATEST)

    async def test_tapping_the_card_opens_it_under_the_sleeve(self):
        import manual
        from test_engine import FakeMD, Notes, make_user
        now = time.time()
        now_ms = int(now * 1000)
        s = Store(Path(tempfile.mkdtemp()) / "t.db")
        md, notes = FakeMD(), Notes()
        md.px["WIF-USDT-SWAP"] = 1.0
        make_user(s, amount=200.0, strategy="manual")
        resmom.save(s, {"day": resmom.rebalance_day(now_ms), "vol_day": resmom.last_closed_day(now_ms), "scored": 40,
                        "targets": [{"inst": "WIF-USDT-SWAP", "side": "short", "score": -2, "close": 1.0,
                                     "dist": 0.2, "cost": 0.002}]})
        sig = resmom.signals(resmom.book(s), now_ms)[0]
        manual.LATEST[("resmom", sig.inst, "short")] = sig
        with patch.object(manual.config, "DEMO_ENABLED", True, create=True):
            code = await manual.open_signal(s, md, notes, 1, "resmom", sig.inst, "short", now)
        self.assertEqual(code, "ok")
        pos = s.open_positions(1)
        self.assertEqual([(p["strategy"], p["side"]) for p in pos], [("resmom", "short")])
        self.assertAlmostEqual(pos[0]["stop"], 1.2)
