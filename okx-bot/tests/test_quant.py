import json, math, os, random, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, engine, intelligence, okx_client, portfolio_opt, protections, quant, risk, copytrade
from marketdata import Candle, order_flow_imbalance, taker_ratio
from store import Store
from strategies import REGISTRY
from strategies.trend import TrendDonchian

DAY = 86_400_000
BTC = "BTC-USDT-SWAP"


def walk(n, drift=0.0, vol=0.02, seed=1, start=100.0, t0=0):
    rnd, px, out = random.Random(seed), start, []
    for i in range(n):
        o = px
        px = px * math.exp(drift + rnd.gauss(0, vol))
        out.append(Candle(t0 + i * DAY, o, max(o, px) * (1 + vol / 4), min(o, px) * (1 - vol / 4), px, 1000.0))
    return out


class PortfolioMathTests(unittest.TestCase):
    def test_correlated_positions_stack_and_hedges_do_not(self):
        a = portfolio_opt.returns_by_ts(walk(100, seed=2))
        cov = portfolio_opt.ewma_cov({"x": a, "y": dict(a)})
        self.assertAlmostEqual(portfolio_opt.correlation(cov, "x", "y"), 1.0)
        open_risks = [("y", "long", 20.0)]
        self.assertAlmostEqual(portfolio_opt.cluster_scale("x", "long", 10.0, open_risks, cov, 1000.0), 0.25)
        self.assertEqual(portfolio_opt.cluster_scale("x", "short", 10.0, open_risks, cov, 1000.0), 1.0)
        self.assertEqual(portfolio_opt.cluster_scale("x", "long", 10.0, [("y", "long", 30.0)], cov, 1000.0), 0.0)
        self.assertAlmostEqual(portfolio_opt.cluster_scale("x", "long", 10.0, open_risks, {}, 1000.0), 0.25)  # unknown = 1

    def test_vol_target_only_shrinks(self):
        self.assertEqual(portfolio_opt.vol_target_scale(walk(100, vol=0.005)), 1.0)
        self.assertLess(portfolio_opt.vol_target_scale(walk(100, vol=0.15)), 0.6)
        self.assertEqual(portfolio_opt.vol_target_scale(walk(5)), 1.0)

class OverlayTests(unittest.TestCase):
    def test_policy_fails_closed_and_shipped_policy_is_known(self):
        self.assertEqual(quant.load_policy(Path("/nonexistent")), quant.OFF)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "p.json"
            p.write_text('{"vol_target": "yes", "trail_atr_buffer": -1}')
            self.assertEqual(quant.load_policy(p), quant.OFF)
        live = quant.load_policy()
        self.assertTrue(live["vol_target"] and live["correlation_limits"])
        self.assertEqual(quant.trail_buffer(live, "trend"), 1.0)
        self.assertIsNone(quant.trail_buffer(live, "momentum4h"))
        self.assertEqual(set(json.loads(quant.POLICY_PATH.read_text())) - {"_evidence"}, set(quant.OFF))   # no dead switches

    def test_entry_scale_only_shrinks_and_can_veto(self):
        cs = walk(200)
        kw = dict(inst=BTC, side="long", bar="1D", history=cs, daily={}, open_risks=[("y", "long", 30.0)],
                  allocation=1000.0, budget=10.0, base_risk_pct=0.015)
        self.assertEqual(quant.entry_scale(quant.OFF, **kw)[0], 1.0)
        self.assertEqual(quant.entry_scale({**quant.OFF, "correlation_limits": True}, **kw)[:2], (0.0, "correlated_exposure"))
        self.assertLessEqual(quant.entry_scale({**quant.OFF, "vol_target": True}, **kw)[0], 1.0)

    def test_exchange_stop_only_tightens_and_stays_behind_price(self):
        cs = walk(60, drift=0.02, vol=0.005)
        t = TrendDonchian()
        level = quant.exchange_stop_level(t, "long", cs[30].ts, cs, 50.0, 1.0)
        self.assertTrue(50.0 < level < cs[-1].c)
        self.assertLess(level, min(c.l for c in cs[-20:]))
        self.assertIsNone(quant.exchange_stop_level(t, "long", cs[30].ts, cs, level + 1, 1.0))
        self.assertIsNone(quant.exchange_stop_level(t, "long", cs[30].ts, cs, 50.0, None))
        self.assertIsNone(quant.exchange_stop_level(t, "short", cs[30].ts, cs, 50.0, 1.0))


class MicrostructureTests(unittest.TestCase):
    CTX = {"funding_rate": 0.0, "spread_pct": 0.0001, "oi_change_10m_pct": 0.0,
           "ask_depth_10bps_usdt": 50000, "bid_depth_10bps_usdt": 50000}

    def test_adverse_flow_blocks_and_supportive_flow_never_adds_size(self):
        bad = {**self.CTX, "book_imbalance_10bps": -0.9, "order_flow_imbalance": -0.9, "taker_buy_ratio": 0.2}
        self.assertEqual(intelligence.evaluate_derivatives_signal("long", bad), (False, 0.0, "adverse_order_flow"))
        good = {**self.CTX, "book_imbalance_10bps": 0.9, "order_flow_imbalance": 0.9, "taker_buy_ratio": 0.8}
        self.assertEqual(intelligence.evaluate_derivatives_signal("long", good), (True, 1.0, "ok"))
        self.assertEqual(intelligence.evaluate_derivatives_signal("long", self.CTX), (True, 1.0, "ok"))
        mild = intelligence.evaluate_derivatives_signal("long", {**self.CTX, "book_imbalance_10bps": -0.4})
        self.assertTrue(mild[0] and 0.5 <= mild[1] < 1.0)

    def test_ofi_and_taker_ratio(self):
        self.assertEqual(order_flow_imbalance([(100, 1, 101, 1), (100, 5, 101, 1)]), 1.0)
        self.assertEqual(order_flow_imbalance([(100, 1, 101, 1), (99, 1, 100, 3)]), -1.0)
        self.assertIsNone(order_flow_imbalance([(100, 1, 101, 1)]))
        self.assertEqual(taker_ratio([{"side": "buy", "sz": "3"}, {"side": "sell", "sz": "1"}]), 0.75)
        self.assertIsNone(taker_ratio([]))


class CopyRankingTests(unittest.TestCase):
    def hist(self, rets, lever="3"):
        return [{"posSide": "long", "openAvgPx": "100", "closeAvgPx": str(100 * (1 + r)), "lever": lever, "closeTime": str(i)}
                for i, r in enumerate(rets)]

    def test_steady_beats_one_lucky_shot_and_high_leverage_is_dropped(self):
        steady, lucky = [0.02] * 20, [-0.01] * 19 + [1.0]
        histories = {"lucky": self.hist(lucky), "steady": self.hist(steady), "gambler": self.hist(steady, "100")}
        self.assertEqual([c for c, _, _ in copytrade.select_traders(histories)], ["steady", "lucky"])
        self.assertEqual(copytrade.select_traders(histories, by_quality=False)[0][0], "lucky")


class StopOrderTests(unittest.IsolatedAsyncioTestCase):
    ROW = {"algoId": "9", "instId": BTC, "side": "sell", "posSide": "net", "sz": "2", "slTriggerPx": "90", "state": "live"}

    def setUp(self):
        self.real = okx_client.run_okx
        self.addCleanup(setattr, okx_client, "run_okx", self.real)

    def fake(self, rows, accept=True):
        calls = []

        async def run(tg, module, action, *args, demo=False):
            calls.append((module, action, args))
            if args[0] == "amend":
                if not accept:
                    raise okx_client.OkxError("rejected")
                rows[0]["slTriggerPx"] = args[args.index("--newSlTriggerPx") + 1]
                return [{"sCode": "0"}]
            return [dict(r) for r in rows]

        okx_client.run_okx = run
        return calls

    async def test_amends_in_place_and_reads_back(self):
        calls = self.fake([dict(self.ROW)])
        self.assertEqual(await okx_client.tighten_stop(1, BTC, "long", 2.0, 95.0, "net_mode"), 95.0)
        self.assertEqual([c[2][0] for c in calls], ["orders", "amend", "orders"])

    async def test_never_loosens_and_never_guesses(self):
        calls = self.fake([dict(self.ROW)])
        self.assertEqual(await okx_client.tighten_stop(1, BTC, "long", 2.0, 80.0, "net_mode"), 90.0)
        self.assertEqual(len(calls), 1)
        for rows in ([], [dict(self.ROW), dict(self.ROW, algoId="8")], [dict(self.ROW, sz="5")], [dict(self.ROW, side="buy")]):
            calls = self.fake(rows)
            with self.assertRaises(okx_client.OkxError):
                await okx_client.tighten_stop(1, BTC, "long", 2.0, 95.0, "net_mode")
            self.assertNotIn("amend", [c[2][0] for c in calls])

    async def test_refused_amend_raises_and_leaves_the_old_stop(self):
        rows = [dict(self.ROW)]
        self.fake(rows, accept=False)
        with self.assertRaises(okx_client.OkxError):
            await okx_client.tighten_stop(1, BTC, "long", 2.0, 95.0, "net_mode")
        self.assertEqual(rows[0]["slTriggerPx"], "90")

    async def test_allowlist_blocks_placing_or_cancelling_algo_orders(self):
        for sub in ("place", "cancel", "trail"):
            with self.assertRaisesRegex(okx_client.OkxError, "command_not_allowed"):
                await okx_client.run_okx(1, "swap", "algo", sub)

def closed(store, uid, mode, pnl, strategy="trend", inst="ETH-USDT-SWAP"):
    pid = store.add_position(uid, strategy=strategy, inst=inst, side="long", mode=mode, notional=100, contracts=None,
                             entry=100, stop=90, tp=None, reason="t")
    store.close_position(pid, 100, pnl, "test")


class MD:
    def __init__(self):
        self.c, self.px = {}, {}

    async def candles(self, inst, bar="1D", limit=120):
        return self.c.get((inst, bar), [])

    async def last_price(self, inst):
        return self.px.get(inst, 100.0)

    async def instrument(self, inst):
        return {"ctVal": 0.01, "minSz": 0.01, "lotSz": 0.01, "tickSz": 0.1}


class Notes:
    def __init__(self):
        self.msgs = []

    async def __call__(self, uid, text):
        self.msgs.append(text)


class LedgerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "l.sqlite3")
        self.store.set(1, consent_ts=1, consent_ver=config.DISCLAIMER_VERSION, amount=1000.0, strategy="trend",
                       mode="paper", paused=0, lang="en")

    async def test_equity_and_history_are_per_ledger(self):
        closed(self.store, 1, "paper", -400)
        closed(self.store, 1, "live", 25)
        self.assertEqual((await engine._equity(self.store, MD(), 1, 1000.0, "live"))[0], 1025.0)
        self.assertEqual((await engine._equity(self.store, MD(), 1, 1000.0, "paper"))[0], 600.0)
        self.assertEqual(len(self.store.closed_positions(1, None)), 2)
        self.assertEqual(len(self.store.closed_positions(1, None, mode="live")), 1)

    def test_paper_peak_does_not_trip_the_live_kill_switch_after_upgrade(self):
        closed(self.store, 1, "paper", 500)                       # paper profits had pushed the stored peak to 1500
        closed(self.store, 1, "live", -20)
        self.store.set(1, mode="live", peak_equity=1500.0, day_ts="2000-01-01", day_start_equity=1500.0)
        u = engine._sync_baseline(self.store, self.store.user(1), "live", 980.0, 1000.0, engine._today(int(time.time() * 1000)))
        self.assertEqual(u["peak_equity"], 1000.0)
        self.assertFalse(risk.kill_switch(u["peak_equity"], 980.0))
        self.assertEqual(u["day_start_equity"], 1000.0)          # today's live loss still counts against the daily cap

    def test_single_ledger_users_keep_their_exact_baseline(self):
        closed(self.store, 1, "live", -20)
        self.store.set(1, mode="live", peak_equity=1200.0)
        u = engine._sync_baseline(self.store, self.store.user(1), "live", 980.0, 1000.0, "2026-01-01")
        self.assertEqual(u["peak_equity"], 1200.0)

    def test_switching_modes_stashes_and_restores_and_budget_changes_follow(self):
        today = time.strftime("%Y-%m-%d", time.gmtime())
        u = engine._sync_baseline(self.store, self.store.user(1), "paper", 1000.0, 1000.0, today)
        self.store.set(1, peak_equity=1300.0, day_ts=today, day_start_equity=1250.0)
        engine._sync_baseline(self.store, self.store.user(1), "live", 1000.0, 1000.0, today)
        self.assertEqual(self.store.user(1)["peak_equity"], 1000.0)
        self.store.adjust_allocation(1, 1500.0)
        u = engine._sync_baseline(self.store, self.store.user(1), "paper", 1600.0, 1500.0, today)
        self.assertEqual(u["peak_equity"], 1800.0)
        self.assertEqual(u["day_start_equity"], 1750.0)

    async def test_live_positions_stay_guarded_while_the_user_is_in_paper_mode(self):
        self.store.set(1, connected=1)
        self.store.add_position(1, strategy="trend", inst=BTC, side="long", mode="live", notional=2000, contracts=1,
                                entry=100, stop=50, tp=None, reason="t")
        md, closes = MD(), []
        md.px[BTC] = 90.0                                             # -200 USDT on a 1000 budget

        async def fake_close(store, notify, L, pos, reason):
            closes.append(reason)
            return True

        real = engine._close_live_managed
        engine._close_live_managed = fake_close
        self.addCleanup(setattr, engine, "_close_live_managed", real)
        await engine._guard_background_live(self.store, md, Notes(), self.store.user(1), 1000.0, "2026-01-01")
        self.assertEqual(closes, ["kill switch"])
        self.assertTrue(self.store.user(1)["paused"])

    async def test_drawdown_breaker_uses_the_whole_budget_not_the_sleeve(self):
        closed(self.store, 1, "paper", -50, inst="SOL-USDT-SWAP")    # 5% of 1000, but 10% of a 500 sleeve
        rows = self.store.closed_positions(1, 200, mode="paper")
        for r in rows:
            r["reason_close"] = "test"
        now = int(time.time() * 1000)
        self.assertEqual(protections.check(rows, 0, BTC, 500.0, now)[1], "prot_drawdown")
        self.assertEqual(protections.check(rows, 0, BTC, 1000.0, now), (True, "ok"))
        md = MD()
        from strategies.base import Signal
        ok = await engine._open(self.store, md, Notes(), self.store.user(1), REGISTRY["trend"],
                                Signal("trend", BTC, "long", 100, 90, None, "t", 1), False, [], 0.5)
        self.assertTrue(ok)


class TrailEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "r.sqlite3")
        self.store.set(1, amount=1000.0, lang="en")
        self.cs = walk(60, drift=0.02, vol=0.005)
        self.pid = self.store.add_position(1, strategy="trend", inst=BTC, side="long", mode="live", notional=100, contracts=2,
                                           entry=100, stop=60, tp=None, reason="t")
        self.real = engine.okx
        self.addCleanup(setattr, engine, "okx", self.real)

    def fake(self, error=None):
        calls = []

        class Fake:
            async def pos_mode(self, uid):
                return "net_mode"

            async def tighten_stop(self, uid, inst, side, contracts, stop, mode):
                calls.append(stop)
                if error:
                    raise okx_client.OkxError(error)
                return stop

        engine.okx = Fake()
        return calls

    async def ratchet(self, live=True):
        pos = self.store.open_positions(1)[0]
        pos["opened_ts"] = self.cs[30].ts
        notes = Notes()
        await engine._ratchet_stop(self.store, MD(), notes, self.store.user(1), pos, REGISTRY["trend"], self.cs, live)
        return notes, self.store.open_positions(1)[0]

    async def test_success_records_the_tighter_stop_and_keeps_the_initial_one(self):
        calls = self.fake()
        _, pos = await self.ratchet()
        self.assertEqual(pos["trail_stop"], calls[0])
        self.assertGreater(pos["trail_stop"], 60)
        self.assertEqual(pos["stop"], 60)

    async def test_failure_keeps_the_old_stop_backs_off_and_warns_once_when_missing(self):
        calls = self.fake("stop_order_missing")
        notes, pos = await self.ratchet()
        self.assertIsNone(pos["trail_stop"])
        self.assertEqual(len(notes.msgs), 1)
        await self.ratchet()
        self.assertEqual(len(calls), 1)

    async def test_paper_positions_never_touch_the_exchange(self):
        calls = self.fake()
        _, pos = await self.ratchet(live=False)
        self.assertEqual(calls, [])
        self.assertGreater(pos["trail_stop"], 60)


class EngineOverlayWiringTests(unittest.IsolatedAsyncioTestCase):
    async def test_overlay_really_runs_with_the_shipped_policy(self):
        """A swallowed NameError here once left every entry unscaled: assert the diagnostics come back."""
        from strategies.base import Signal
        md = MD()
        cs = walk(300, vol=0.08)
        md.c[(BTC, "1D")] = cs
        sig = Signal("trend", BTC, "long", cs[-1].c, cs[-1].c * 0.9, None, "t", cs[-1].ts)
        with self.assertNoLogs("engine", level="ERROR"):
            scale, why, info = await engine._overlay(md, REGISTRY["trend"], sig, [], 1000.0, 15.0)
        self.assertLess(scale, 1.0)          # vol targeting on an 8%-a-day series
        self.assertIn("vol_scale", info)


if __name__ == "__main__":
    unittest.main()
