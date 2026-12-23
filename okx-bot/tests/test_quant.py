import json, math, os, random, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, engine, execution, intelligence, meta_model, okx_client, portfolio_opt, protections, quant, regime, regime_hmm, risk, copytrade
from marketdata import Candle, order_flow_imbalance, taker_ratio
from store import Store
from strategies import REGISTRY
from strategies.meanrev import RegimeMeanReversion
from strategies.trend import TrendDonchian
from strategies import xsec_momentum
from strategies.funding_carry import FundingReversal, funding_z

DAY = 86_400_000
BTC = "BTC-USDT-SWAP"


def walk(n, drift=0.0, vol=0.02, seed=1, start=100.0, t0=0):
    rnd, px, out = random.Random(seed), start, []
    for i in range(n):
        o = px
        px = px * math.exp(drift + rnd.gauss(0, vol))
        out.append(Candle(t0 + i * DAY, o, max(o, px) * (1 + vol / 4), min(o, px) * (1 - vol / 4), px, 1000.0))
    return out


class RegimeModelTests(unittest.TestCase):
    def test_probabilities_are_a_distribution_and_risk_multiplier_is_bounded(self):
        view = regime_hmm.assess(walk(300))
        self.assertAlmostEqual(sum(view["probs"].values()), 1.0, places=9)
        self.assertTrue(0.0 <= view["p_cp"] <= 1.0)
        self.assertTrue(0.35 <= view["risk_mult"] <= 1.0)

    def test_no_lookahead_past_view_ignores_future_bars(self):
        cs = walk(400, seed=3)
        regime_hmm._cache.clear()
        before = regime_hmm.assess(cs[:300])
        regime_hmm._cache.clear()
        again = regime_hmm.assess((cs[:300] + walk(100, vol=0.2, t0=300 * DAY))[:300])
        self.assertEqual(before, again)
        rets = regime_hmm.log_returns([c.c for c in cs])
        self.assertEqual(regime_hmm.bocpd([r * 40 for r in rets[:200]]), regime_hmm.bocpd([r * 40 for r in rets])[:200])

    def test_stress_state_rises_in_a_crash(self):
        calm = walk(280, drift=0.001, vol=0.01, seed=5)
        crash = walk(15, drift=-0.06, vol=0.09, seed=6, start=calm[-1].c, t0=280 * DAY)
        a, b = regime_hmm.assess(calm), regime_hmm.assess(calm + crash)
        self.assertGreater(b["probs"]["stress_vol"], a["probs"]["stress_vol"] + 0.3)
        self.assertLess(b["risk_mult"], a["risk_mult"])

    def test_changepoint_probability_jumps_after_a_variance_break(self):
        rnd = random.Random(9)
        xs = [rnd.gauss(0, 0.5) for _ in range(150)] + [rnd.gauss(0, 4.0) for _ in range(5)]
        p = regime_hmm.bocpd(xs)
        self.assertGreater(max(p[150:]), 0.6)
        self.assertLess(sum(p[80:150]) / 70, 0.3)

    def test_viterbi_and_extreme_inputs_stay_finite(self):
        model = regime_hmm.GaussianHMM().fit([(100.0, 2.0, 1.0, 1.0)] * 30, 3)
        self.assertEqual(len(model.viterbi([(0.0, 0.0, 0.0, 0.0)] * 5)), 5)
        self.assertTrue(all(math.isfinite(v) for row in model.filter([(-50.0, -2.0, -1.0, -1.0)] * 5) for v in row))

    def test_short_history_gives_no_view_and_classifier_stays_compatible(self):
        self.assertIsNone(regime_hmm.assess(walk(50)))
        state = regime.classify_market(walk(200))
        self.assertIsNone(state.probs)
        state = regime.with_probabilities(state, regime_hmm.assess(walk(200)))
        self.assertIn("trend_up", state.probs)

    def test_breadth_is_the_share_above_the_average(self):
        up, down = walk(80, drift=0.02, vol=0.001), walk(80, drift=-0.02, vol=0.001)
        self.assertAlmostEqual(regime_hmm.breadth_series(up, {"a": up, "b": down})[-1], 0.5)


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

    def test_kelly(self):
        self.assertAlmostEqual(portfolio_opt.kelly_fraction(0.5, 2.0), 0.25)
        self.assertEqual(portfolio_opt.kelly_fraction(0.2, 2.0), 0.0)
        self.assertEqual(portfolio_opt.kelly_scale(0.5, 2.0, 0.015), 1.0)
        self.assertLess(portfolio_opt.kelly_scale(0.34, 2.0, 0.015), 1.0)

    def test_hedge_never_grows_the_budget(self):
        base = {"trend": 0.5, "lottery": 0.08}
        out = portfolio_opt.hedge_weights(base, {"trend": [1.0, 0.5] * 20, "lottery": [-1.0, -0.5] * 20})
        self.assertLessEqual(sum(out.values()), sum(base.values()) + 1e-9)
        self.assertGreater(out["trend"] / out["lottery"], base["trend"] / base["lottery"])
        self.assertLessEqual(out["trend"], 0.5)
        self.assertEqual(portfolio_opt.hedge_weights(base, {}), base)


class MetaModelTests(unittest.TestCase):
    def bar(self, i, o, h, l, c):
        return Candle(i * DAY, o, h, l, c, 1.0)

    def test_triple_barrier_paths(self):
        flat = self.bar(0, 100, 101, 99, 100)
        win = [flat, self.bar(1, 100, 101, 99, 100), self.bar(2, 100, 121, 100, 120)]
        self.assertEqual(meta_model.triple_barrier(win, 0, "long", 90, cost=0)[:2], (1, 2.0))
        both = [flat, self.bar(1, 100, 125, 85, 100)]
        self.assertEqual(meta_model.triple_barrier(both, 0, "long", 90, cost=0)[:2], (0, -1.0))
        short = [flat, self.bar(1, 100, 101, 79, 80)]
        self.assertEqual(meta_model.triple_barrier(short, 0, "short", 110, cost=0)[:2], (1, 2.0))
        self.assertIsNone(meta_model.triple_barrier([flat, self.bar(1, 100, 101, 99, 100)], 0, "long", 90))  # not known yet
        self.assertIsNone(meta_model.triple_barrier([flat, self.bar(1, 80, 81, 79, 80)], 0, "long", 90))     # gapped through

    def samples(self, n=600, seed=4):
        rnd, out = random.Random(seed), []
        for i in range(n):
            x = [rnd.gauss(0, 1) for _ in meta_model.FEATURE_NAMES]
            y = 1 if rnd.random() < meta_model.sigmoid(2 * x[0] - 1) else 0
            out.append({"t0": i * DAY, "t1": (i + 3) * DAY, "x": x, "y": y, "r": 2.0 if y else -1.0, "sid": "t"})
        return out

    def test_model_learns_is_calibrated_and_round_trips(self):
        model = meta_model.fit_model(self.samples())
        hi, lo = [0.0] * 12, [0.0] * 12
        hi[0], lo[0] = 2.0, -2.0
        self.assertGreater(meta_model.predict(model, hi)[0], 0.7)
        self.assertLess(meta_model.predict(model, lo)[0], 0.15)
        self.assertLess(meta_model.predict(model, lo)[1], 0.0)
        with tempfile.TemporaryDirectory() as d:
            meta_model.save(model, Path(d) / "w.json")
            self.assertEqual(meta_model.load(Path(d) / "w.json")["w"], model["w"])
            (Path(d) / "w.json").write_text(json.dumps({**model, "w": [1]}))
            self.assertIsNone(meta_model.load(Path(d) / "w.json"))
            self.assertIsNone(meta_model.load(Path(d) / "missing.json"))

    def test_walk_forward_trains_only_on_finished_past_labels(self):
        rows = self.samples(900)
        _, models = meta_model.walk_forward(rows, [500 * DAY, 700 * DAY], embargo_ms=5 * DAY)
        for start, model in models.items():
            self.assertLess(model["trained_through"], start - 5 * DAY)
        poisoned = [dict(s, y=1 - s["y"]) if s["t1"] >= 495 * DAY else s for s in rows]
        _, again = meta_model.walk_forward(poisoned, [500 * DAY], embargo_ms=5 * DAY)
        self.assertEqual(again[500 * DAY]["w"], models[500 * DAY]["w"])

    def test_features_use_only_the_history_given(self):
        cs = walk(200)
        view = regime_hmm.assess(cs)
        x = meta_model.features(cs, "long", view, 0.9)
        self.assertEqual(len(x), len(meta_model.FEATURE_NAMES))
        self.assertIsNone(meta_model.features(cs[:30], "long", view, 0.5))
        self.assertIsNone(meta_model.features(cs, "long", None, 0.5))


class OverlayTests(unittest.TestCase):
    def test_policy_fails_closed_and_shipped_policy_is_known(self):
        self.assertEqual(quant.load_policy(Path("/nonexistent")), quant.OFF)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "p.json"
            p.write_text('{"vol_target": "yes", "trail_atr_buffer": -1}')
            self.assertEqual(quant.load_policy(p), quant.OFF)
        live = quant.load_policy()
        self.assertFalse(live["maker_entries"])
        self.assertFalse(live["meta_filter"] or live["meta_sizing"])
        self.assertEqual(quant.trail_buffer(live, "trend"), 1.0)
        self.assertIsNone(quant.trail_buffer(live, "momentum4h"))

    def test_entry_scale_never_exceeds_one_and_can_veto(self):
        model = {"w": [-5.0] + [0.0] * 12, "mean": [0.0] * 12, "sd": [1.0] * 12, "platt": [1.0, 0.0],
                 "win_r": 2.0, "loss_r": -1.0}
        cs = walk(200)
        view = regime_hmm.assess(cs)
        kw = dict(inst=BTC, side="long", bar="1D", history=cs, view=view, xs_rank=0.5, daily={}, open_risks=[],
                  allocation=1000.0, budget=10.0, base_risk_pct=0.015, model=model)
        self.assertEqual(quant.entry_scale({**quant.OFF, "meta_filter": True}, **kw)[:2], (0.0, "negative_expectancy"))
        scale, _, info = quant.entry_scale(quant.OFF, **kw)         # shadow mode: scored, not applied
        self.assertEqual(scale, 1.0)
        self.assertIn("p_win", info)
        self.assertLessEqual(quant.entry_scale({**quant.OFF, "regime_scaling": True, "vol_target": True}, **kw)[0], 1.0)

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


class SleeveTests(unittest.TestCase):
    def test_regime_mean_reversion_needs_a_range_market(self):
        s = RegimeMeanReversion()
        self.assertTrue(s.regime_allows({"probs": {"range_chop": 0.8, "stress_vol": 0.05}}))
        self.assertFalse(s.regime_allows({"probs": {"range_chop": 0.8, "stress_vol": 0.5}}))
        self.assertFalse(s.regime_allows(None))
        cs = walk(40, vol=0.002) 
        cs.append(Candle(40 * DAY, cs[-1].c, cs[-1].c, cs[-1].c * 0.9, cs[-1].c * 0.9, 1.0))
        sig = s.signal_from(BTC, cs)
        self.assertEqual(sig.side, "long")
        self.assertLess(sig.stop, sig.entry)

    def test_cross_sectional_book_is_dollar_neutral(self):
        universe = {f"c{i}": walk(60, drift=(i - 5) * 0.004, vol=0.01, seed=i) for i in range(10)}
        book = xsec_momentum.targets(universe)
        self.assertEqual(len(book), 4)
        self.assertAlmostEqual(sum(w for _, side, w, _ in book if side == "long"), 0.5)
        self.assertAlmostEqual(sum(w for _, side, w, _ in book if side == "short"), 0.5)
        self.assertEqual(xsec_momentum.targets({"a": universe["c0"]}), [])

    def test_funding_reversal_fades_the_crowd_without_future_data(self):
        series = [0.0001 * (1 + (i % 3) * 0.1) for i in range(90)] + [0.002] * 3
        self.assertGreater(funding_z(series), 2)
        days = {i * DAY: v for i, v in enumerate(series)}
        cs = walk(93, vol=0.01)
        cs[-1] = Candle(cs[-1].ts, cs[-2].c, cs[-2].c, cs[-2].c * 0.97, cs[-2].c * 0.98, 1.0)
        strat = FundingReversal({BTC: {**days, 93 * DAY: -9.0}}, (BTC,))
        self.assertEqual(strat.signal_from(BTC, cs).side, "short")

    def test_unproven_sleeves_are_not_offered_live(self):
        self.assertEqual(set(REGISTRY), {"trend", "lottery", "momentum4h", "copy", "grid"})


class ExecutionTests(unittest.IsolatedAsyncioTestCase):
    def test_passive_price_never_crosses(self):
        self.assertEqual(execution.passive_price("long", 100.0, 100.1, 0.1, 0.9), 100.0)
        self.assertAlmostEqual(execution.passive_price("long", 100.0, 100.5, 0.1, 0.9), 100.1)
        self.assertAlmostEqual(execution.passive_price("short", 100.0, 100.5, 0.1, -0.9), 100.4)
        self.assertIsNone(execution.passive_price("long", 100.0, 100.0, 0.1))
        self.assertAlmostEqual(execution.slippage_bps("short", 100.0, 99.9), 10.0)

    async def run_maker(self, states, fail_place=False):
        calls = []

        class Fake:
            async def order_details(self, uid, inst, cl_ord_id=None):
                return states[min(len([c for c in calls if c == "read"]), len(states) - 1)] if calls.append("read") is None else None

            async def cancel_order(self, uid, inst, cl_ord_id=None):
                calls.append("cancel")

        async def place():
            if fail_place:
                raise RuntimeError("timeout")

        async def nosleep(_):
            pass

        out = await execution.maker_entry(Fake(), 1, BTC, place=place, cl_ord_id="m", timeout_s=4, poll_s=2, sleep=nosleep)
        return out[0], calls

    async def test_state_machine(self):
        self.assertEqual((await self.run_maker([{"state": "filled", "accFillSz": "1"}]))[0], "filled")
        live, gone = {"state": "live", "accFillSz": "0"}, {"state": "canceled", "accFillSz": "0"}
        out, calls = await self.run_maker([live, live, live, live, gone])
        self.assertEqual(out, "unfilled")
        self.assertIn("cancel", calls)
        self.assertEqual((await self.run_maker([{"state": "canceled", "accFillSz": "0.4"}]))[0], "partial")
        self.assertEqual((await self.run_maker([live]))[0], "unknown")
        self.assertEqual((await self.run_maker([None], fail_place=True))[0], "unknown")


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

    def test_post_only_args(self):
        args = okx_client.build_place_args(BTC, "long", 1, 90, None, 0.1, "net_mode", "abc", post_only_px=100.05)
        self.assertEqual(args[args.index("--ordType") + 1], "post_only")
        self.assertEqual(args[args.index("--px") + 1], "100")
        self.assertIn("--slTriggerPx", args)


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
        for inst in quant.BREADTH_UNIVERSE:
            md.c[(inst, "1D")] = cs
        sig = Signal("trend", BTC, "long", cs[-1].c, cs[-1].c * 0.9, None, "t", cs[-1].ts)
        with self.assertNoLogs("engine", level="ERROR"):
            scale, why, info = await engine._overlay(md, REGISTRY["trend"], sig, [], 1000.0, 15.0)
        self.assertLess(scale, 1.0)          # vol targeting on an 8%-a-day series
        self.assertIn("p_win", info)


class MakerEngineTests(unittest.IsolatedAsyncioTestCase):
    """The post-only path inside engine._open against a fake exchange."""

    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "m.sqlite3")
        self.store.set(1, amount=1000.0, lang="en", mode="live", connected=1)
        for name in ("okx",):
            self.addCleanup(setattr, engine, name, getattr(engine, name))
        real = quant.load_policy
        self.addCleanup(setattr, quant, "load_policy", real)
        quant.load_policy = lambda *a: {**quant.OFF, "maker_entries": True}

    def exchange(self, maker_state, has_stop=True):
        log = []

        class Fake:
            is_auth_lost = staticmethod(lambda e: False)
            contracts_for = staticmethod(okx_client.contracts_for)
            position = None

            async def open_positions(self, uid):
                return [self.position] if self.position else []

            async def usdt_balance(self, uid):
                return {"available": 10_000.0}

            async def pos_mode(self, uid):
                return "net_mode"

            async def set_leverage(self, *a):
                pass

            async def place_post_only(self, uid, inst, side, contracts, stop, tp, tick, mode, px, cl):
                log.append(("maker", cl))
                self.sz = contracts

            async def place_market(self, uid, inst, side, contracts, stop, tp, tick, mode, cl_ord_id=None):
                log.append(("market", cl_ord_id))
                self.position = {"instId": inst, "posSide": "net", "pos": str(contracts), "avgPx": "100", "posId": "p"}
                return [{"ordId": "M"}]

            async def order_details(self, uid, inst, ord_id=None, cl_ord_id=None):
                if ord_id == "M":
                    return {"ordId": "M", "state": "filled", "accFillSz": self.position["pos"]}
                if maker_state == "filled":
                    self.position = {"instId": inst, "posSide": "net", "pos": str(self.sz), "avgPx": "99.9", "posId": "p"}
                    return {"ordId": "K", "state": "filled", "accFillSz": str(self.sz)}
                return {"ordId": "K", "state": "canceled", "accFillSz": "0"}

            async def cancel_order(self, *a, **k):
                pass

            async def has_stop_loss(self, *a):
                return has_stop

        engine.okx = Fake()
        return log

    async def open(self):
        from strategies.base import Signal

        class BookMD(MD):
            async def top_of_book(self, inst):
                return {"bid": 99.9, "ask": 100.0, "imbalance": 0.0}

        return await engine._open(self.store, BookMD(), Notes(), self.store.user(1), REGISTRY["trend"],
                                  Signal("trend", BTC, "long", 100, 90, None, "t", 7), True, [])

    async def test_maker_fill_is_booked_without_a_market_order(self):
        log = self.exchange("filled")
        self.assertTrue(await self.open())
        self.assertEqual([k for k, _ in log], ["maker"])
        self.assertEqual(self.store.open_positions(1)[0]["entry"], 99.9)
        self.assertFalse(self.store.meta_get("trade_halt:1"))

    async def test_unfilled_maker_falls_back_under_a_different_client_id(self):
        log = self.exchange("unfilled")
        self.assertTrue(await self.open())
        self.assertEqual([k for k, _ in log], ["maker", "market"])
        self.assertNotEqual(log[0][1], log[1][1])
        self.assertFalse(self.store.meta_get("pending_order:1"))

    async def test_maker_fill_without_a_visible_stop_is_closed(self):
        self.exchange("filled", has_stop=False)
        closes = []

        async def fake_close(store, notify, L, pos, reason):
            closes.append(reason)
            return True

        real = engine._close_live_managed
        engine._close_live_managed = fake_close
        self.addCleanup(setattr, engine, "_close_live_managed", real)
        await self.open()
        self.assertEqual(len(closes), 1)


if __name__ == "__main__":
    unittest.main()
