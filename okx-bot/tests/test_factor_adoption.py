"""Automatic factor adoption, the paper sizing fix behind it, and the bot-decides Auto mode."""
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import engine
import factor_adoption
import forward_factors
import forward_paper
import risk
from marketdata import Candle
from store import Store
from test_engine import BTC, FakeMD, Notes, breakout_series, make_user

NOW = 1_800_000_000_000


def books(n, base_pnls, factor_pnls, changed=20, factor="mtf_trend"):
    base = {"closed": [{"trade_id": f"auto_ohlcv:trend:X:{i}", "exit_ts": i, "net_pnl": base_pnls(i)} for i in range(n)]}
    fact = {"closed": [{"trade_id": f"factor_mtf:trend:X:{i}", "exit_ts": i, "net_pnl": factor_pnls(i),
                        "factor_applied": True, "adaptive_factor_scale": 0.5 if i < changed else 1.0} for i in range(n)]}
    return {"factor_baseline": base, factor_adoption.SINGLE[factor]: fact}


def loser_every_third(i):
    return -3.0 if i % 3 == 0 else 2.0


def halved_losers(i):
    return -1.5 if i % 3 == 0 else 2.0


class AdoptionRuleTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "a.sqlite3")

    def verdict(self, b):
        return factor_adoption.evaluate(self.store, b, NOW)

    def test_a_factor_that_beats_the_baseline_is_adopted(self):
        self.assertEqual(self.verdict(books(120, loser_every_third, halved_losers))["adopted"], ["mtf_trend"])
        self.assertEqual(factor_adoption.adopted(self.store, NOW), ["mtf_trend"])

    def test_too_few_trades_adopt_nothing(self):
        self.assertEqual(self.verdict(books(99, loser_every_third, halved_losers))["adopted"], [])

    def test_identical_books_are_not_evidence(self):
        self.assertEqual(self.verdict(books(150, loser_every_third, loser_every_third, changed=0))["adopted"], [])

    def test_less_profit_is_rejected_even_with_less_drawdown(self):
        half = lambda i: loser_every_third(i) / 2
        self.assertEqual(self.verdict(books(120, loser_every_third, half))["adopted"], [])

    def test_recent_deterioration_revokes(self):
        worse_late = lambda i: halved_losers(i) if i < 100 else (-5.0 if i % 3 == 0 else 1.0)
        self.assertEqual(self.verdict(books(150, loser_every_third, worse_late))["adopted"], [])

    def test_books_recorded_before_the_sizing_fix_do_not_count(self):
        b = books(120, loser_every_third, halved_losers)
        for trade in b[factor_adoption.SINGLE["mtf_trend"]]["closed"]:
            del trade["factor_applied"]
        self.assertEqual(self.verdict(b)["factors"]["mtf_trend"]["matched"], 0)

    def test_skipped_trades_count_as_zero_for_the_factor(self):
        b = books(120, loser_every_third, halved_losers)
        book = b[factor_adoption.SINGLE["mtf_trend"]]
        book["closed"] = [t for t in book["closed"] if int(t["exit_ts"]) % 3]
        book["factor_skipped"] = [f"trend:X:{i}" for i in range(0, 120, 3)]
        row = self.verdict(b)["factors"]["mtf_trend"]
        self.assertEqual(row["matched"], 120)
        self.assertTrue(row["adopted"])

    def test_stale_verdict_adopts_nothing(self):
        self.verdict(books(120, loser_every_third, halved_losers))
        self.assertEqual(factor_adoption.adopted(self.store, NOW + factor_adoption.MAX_AGE_MS + 1), [])


class LiveScaleTests(unittest.IsolatedAsyncioTestCase):
    async def test_neutral_until_a_factor_is_adopted_and_never_above_one(self):
        store = Store(Path(tempfile.mkdtemp()) / "l.sqlite3")
        strategy = SimpleNamespace(id="trend", bar="1D", risk_per_trade=0.015)
        signal = SimpleNamespace(inst=BTC, side="long")
        kwargs = dict(open_positions=[], baseline_closed=[], allocation=1000.0, share=0.5)
        self.assertEqual(await factor_adoption.live_scale(store, FakeMD(), strategy, signal, NOW, **kwargs), (1.0, []))
        factor_adoption.evaluate(store, books(120, loser_every_third, halved_losers), NOW)
        scale, names = await factor_adoption.live_scale(store, FakeMD(), strategy, signal, NOW, **kwargs)
        self.assertEqual(names, ["mtf_trend"])
        self.assertTrue(0.0 <= scale <= 1.0)
        other = SimpleNamespace(id="copy", bar="1H", risk_per_trade=0.015)       # no evidence for copy: untouched
        self.assertEqual(await factor_adoption.live_scale(store, FakeMD(), other, signal, NOW, **kwargs), (1.0, []))


class PaperSizingFixTests(unittest.IsolatedAsyncioTestCase):
    async def test_factor_book_position_is_smaller_than_baseline(self):
        store = Store(Path(tempfile.mkdtemp()) / "f.sqlite3")
        md, now = FakeMD(), int(time.time() * 1000)
        md.c[(BTC, "1D")] = breakout_series(now)
        md.px[BTC] = 110.0
        signals = {"trend": engine.REGISTRY["trend"].scan({BTC: md.c[(BTC, "1D")]}, now)
                   if hasattr(engine.REGISTRY["trend"], "scan") else (await engine.gather_signals(md, now))["trend"]}
        decision = SimpleNamespace(market_state="uptrend", risk_scale=1.0, btc_bias=1, weights={"trend": 0.5}, strategies=["trend"])
        original = forward_factors.calculate_scales
        forward_factors.calculate_scales = lambda **kw: {name: 0.5 for name in forward_factors.FACTOR_NAMES}
        try:
            sizes = {}
            for name in ("auto_ohlcv", "factor_mtf"):
                book = forward_paper._new_state()["books"][name]
                opened = await forward_paper._open_signals(book, name, signals, decision, md, now, store=store)
                sizes[name] = sum(p["notional"] for p in opened)
        finally:
            forward_factors.calculate_scales = original
        self.assertGreater(sizes["auto_ohlcv"], 0)
        self.assertAlmostEqual(sizes["factor_mtf"], sizes["auto_ohlcv"] * 0.5, places=4)


class SellRuleTests(unittest.TestCase):
    def test_each_strategy_has_its_own_lock(self):
        self.assertIsNone(risk.lock_rule("trend"))                 # daily winners run to their own exit
        self.assertEqual(risk.lock_rule("momentum4h"), (2.0, 2.0))
        self.assertEqual(risk.lock_rule("copy"), risk.DEFAULT_LOCK)
        late = risk.lock_rule("momentum4h")
        self.assertIsNone(risk.profit_lock_level("long", 100, 90, 118, 90, start_r=late[0], gap_r=late[1]))
        self.assertGreater(risk.profit_lock_level("long", 100, 90, 121, 90, start_r=late[0], gap_r=late[1]), 100)

    def test_paper_momentum4h_locks_late_and_keeps_the_initial_stop(self):
        hour = forward_paper.HOUR_MS
        pos = {"strategy": "momentum4h", "side": "long", "entry": 100.0, "stop": 90.0, "tp": None, "opened_ts": 0}
        bars = [Candle(0, 100, 131, 99, 130, 1.0), Candle(hour, 130, 130, 105, 106, 1.0)]
        price, why, _ = forward_paper._stop_exit(pos, bars)
        self.assertEqual(why, "stop loss")
        self.assertGreater(price, 100.0)                  # sold above entry, not at the initial stop
        self.assertEqual(pos["stop"], 90.0)

    def test_factor_books_add_momentum4h_to_a_matched_baseline(self):
        decision = SimpleNamespace(weights={"trend": 0.5}, strategies=["trend"])
        signals = {"trend": [1], "momentum4h": [1]}
        ids = lambda name: [sid for sid, _ in forward_paper._candidate_rows(name, signals, decision)]
        self.assertEqual(ids("factor_mtf"), ["trend", "momentum4h"])
        self.assertEqual(ids("factor_baseline"), ids("factor_mtf"))
        self.assertEqual(ids("auto_ohlcv"), ["trend"])             # the existing baseline book is unchanged


class DecisionTimeTests(unittest.TestCase):
    def test_a_book_fetched_just_after_the_tick_is_not_future_data(self):
        context = {"book_timestamp": NOW + 800, "spread_pct": 0.00001, "bid_depth_10bps_usdt": 5e5, "ask_depth_10bps_usdt": 5e5}
        strategy = SimpleNamespace(max_leverage=3.0)
        self.assertIsNone(forward_factors.l2_depth_scale(context, NOW, 1000.0, 0.5, strategy))          # what happened before
        ts = forward_factors.decision_time(context, NOW)
        self.assertEqual(forward_factors.l2_depth_scale(context, ts, 1000.0, 0.5, strategy), 1.0)

    def test_a_stamp_far_ahead_is_still_rejected(self):
        self.assertEqual(forward_factors.decision_time({"book_timestamp": NOW + 3_600_000}, NOW), NOW)
        self.assertEqual(forward_factors.decision_time({}, NOW), NOW)


class SmartModeTests(unittest.IsolatedAsyncioTestCase):
    def test_leverage_only_in_a_clear_trend(self):
        d = lambda s, c: SimpleNamespace(market_state=s, confidence_pct=c)
        self.assertEqual(engine.smart_mode(d("uptrend", 75)), "auto")
        self.assertEqual(engine.smart_mode(d("downtrend", 60)), "auto")
        for state, conf in (("uptrend", 59), ("sideways", 90), ("transition", 90), ("high_volatility", 90), ("unknown", 0)):
            self.assertEqual(engine.smart_mode(d(state, conf)), "auto1x", (state, conf))

    async def test_engine_keeps_the_users_choice_and_explains_its_pick(self):
        store = Store(Path(tempfile.mkdtemp()) / "s.sqlite3")
        md, notes, now = FakeMD(), Notes(), time.time()
        md.c[(BTC, "1D")] = breakout_series(int(now * 1000))
        md.px[BTC] = 110.0
        make_user(store, amount=1000.0, strategy="auto_smart")
        await engine.tick(store, notes, md, now)
        user = store.user(1)
        self.assertEqual(user["strategy"], "auto_smart")
        self.assertIn("The bot chose", user["last_decision"])


if __name__ == "__main__":
    unittest.main()
