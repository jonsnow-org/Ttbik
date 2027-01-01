"""The wider Auto book: extra sleeves, fixed small risk, more slots, unchanged money caps."""
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import copytrade, engine, labels, marketdata, plan, protections, quant, regime, risk
from marketdata import Candle
from store import Store
from strategies import REGISTRY
from strategies.base import Signal
from strategies.expansion import WIDE_UNIVERSE, wilder_atr
from test_engine import BTC, FakeMD, Notes, breakout_series, make_user

HOUR = 3_600_000
ARB = "ARB-USDT-SWAP"


def hourly(now_ms, last=104.0, n=299):
    end = now_ms // HOUR * HOUR - HOUR
    sign = 1.0 if last >= 100.0 else -1.0
    cs = []
    for i in range(n - 1):
        # Gentle drift on the last 24 bars builds ADX >= 22 while staying inside the 120-bar range
        drift = sign * 0.08 * max(0, i - (n - 26))
        mid = 100.0 + drift
        cs.append(Candle(end - (n - 1 - i) * HOUR, mid, mid + 0.5, mid - 0.5, mid, 1000.0))
    prev_c = cs[-1].c
    return cs + [Candle(end, prev_c, max(last, prev_c) + 0.1, min(last, prev_c) - 0.1, last, 3000.0)]


class RuleTests(unittest.TestCase):
    def test_tested_parameters(self):
        self.assertEqual(len(set(WIDE_UNIVERSE)), 20)
        for wide, base, slots in (("trend_x_wide", "trend_x", 6), ("momentum4h_wide", "momentum4h", 4)):
            w, b = REGISTRY[wide], REGISTRY[base]
            self.assertIsInstance(w, type(b))
            self.assertEqual((w.bar, w.btc_filter), ("4H", True))
            self.assertEqual(w.max_positions, slots)
            self.assertFalse(set(w.instruments) & set(b.instruments))
        self.assertFalse(REGISTRY["momentum4h_wide"].shorts)
        h = REGISTRY["breakout1h"]
        self.assertEqual((h.bar, h.ENTRY_N, h.EMA_N, h.STOP_K, h.TRAIL_K, h.max_positions, len(h.instruments)),
                         ("1H", 120, 200, 4.0, 6.0, 5, 10))

    def test_slots_and_money_caps(self):
        self.assertEqual((risk.AUTO_MAX_OPEN_POSITIONS, risk.MAX_SAME_SIDE_POSITIONS, protections.AUTO_MAX_TRADES_PER_DAY), (16, 10, 8))
        self.assertEqual((risk.RISK_PER_TRADE_PCT, risk.MAX_PORTFOLIO_RISK_PCT, risk.DAILY_LOSS_CAP_PCT, risk.KILL_DRAWDOWN_PCT,
                          risk.MAX_LEVERAGE, risk.MAX_GROSS_EXPOSURE_MULTIPLE), (0.015, 0.03, 0.05, 0.15, 3, 3.0))
        self.assertTrue(risk.order_allowed(ARB, 1, 15, True, "trend_x_wide", auto=True)[0])
        self.assertFalse(risk.order_allowed(ARB, 1, 16, True, "trend_x_wide", auto=True)[0])
        self.assertFalse(risk.order_allowed(ARB, 1, 12, True, "trend")[0])          # single methods keep 12
        book = [{"strategy": "copy"}] * 16
        self.assertEqual(risk.open_count(book, "momentum4h", True), risk.PRO_MAX_OPEN_POSITIONS)
        self.assertEqual(risk.open_count(book[:13], "momentum4h", True), 0)
        self.assertTrue(protections.check([], 7, ARB, 70, 0, "auto")[0])
        self.assertEqual(protections.check([], 8, ARB, 70, 0, "auto"), (False, "prot_frequency"))
        self.assertFalse(protections.check([], 6, ARB, 70, 0)[0])

    def test_fixed_risk_table(self):
        self.assertEqual(set(risk.AUTO_FIXED_RISK), {*risk.SIGNAL_METHODS, "indicators"})
        self.assertEqual(risk.AUTO_FIXED_RISK["trend"], 0.007)
        self.assertEqual(risk.AUTO_FIXED_RISK["breakout4h"], 0.002)
        self.assertEqual(risk.AUTO_FIXED_MIN_CONTRACT_RISK, 0.0075)
        for sid in risk.EXPANSION_METHODS:
            self.assertGreater(risk.AUTO_FIXED_RISK[sid], 0)
            self.assertLessEqual(risk.AUTO_FIXED_RISK[sid], 0.0015)
            self.assertIsNone(risk.lock_rule(sid))
            self.assertIn(sid, plan.PAID_SLEEVES)
            self.assertIn(sid, engine.CLOSED_BAR_STRATEGIES)
            for lang in ("ar", "en"):
                self.assertNotEqual(labels.method(lang, sid), sid)
        self.assertTrue(set(WIDE_UNIVERSE) <= risk.ALLOWED_INSTRUMENTS)

    def test_hourly_entry_and_trail(self):
        h, now = REGISTRY["breakout1h"], 1_800_000_000_000
        cs = hourly(now)
        sig = h.signal_from(BTC, cs)
        self.assertEqual(sig.side, "long")
        self.assertAlmostEqual(sig.entry - sig.stop, 4.0 * wilder_atr(cs)[-1])
        self.assertEqual(h.signal_from(BTC, hourly(now, 96.0)).side, "short")
        self.assertIsNone(h.signal_from(BTC, hourly(now, 100.2)))
        self.assertIsNone(h.signal_from(BTC, cs[-100:]))
        opened = cs[-1].ts + HOUR + 60_000
        up = cs + [Candle(cs[-1].ts + (i + 1) * HOUR, 104 + i, 105.5 + i, 103.5 + i, 105 + i, 1.0) for i in range(10)]
        level = h.trail_level("long", opened, up, 104.0)
        self.assertAlmostEqual(level, 114 - 6 * wilder_atr(up)[-1])
        self.assertFalse(h.exit_for("long", opened, 104.0, up)[0])
        down = up + [Candle(up[-1].ts + HOUR, 114, 114, 95, 96, 1.0)]
        self.assertEqual(h.trail_level("long", opened, down, 104.0), level)       # never loosens
        self.assertTrue(h.exit_for("long", opened, 104.0, down)[0])

    def test_hourly_volatility_is_scaled_to_a_day(self):
        cs = [Candle(i * HOUR, 100, 101, 99, 100 * (1.02 if i % 2 else 1.0), 1.0) for i in range(100)]
        scale, _, _ = quant.entry_scale({"vol_target": True}, inst=BTC, side="long", bar="1H", history=cs, daily={},
                                        open_risks=[], allocation=70, budget=0.1, base_risk_pct=0.001)
        self.assertLess(scale, 1.0)

    def test_expansion_keeps_the_split_and_needs_a_regime(self):
        d = regime.choose(breakout_series(int(time.time() * 1000)), 1, 0, 1)
        e = regime.with_expansion(d, ["breakout1h"])
        self.assertEqual(e.weights, d.weights)
        self.assertEqual(e.strategies[-1], "breakout1h")
        self.assertNotIn("breakout1h", d.strategies)
        unknown = regime.choose([], 0, 0)
        self.assertEqual(regime.with_expansion(unknown, ["breakout1h"]).strategies, [])


class EngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md, self.notes = FakeMD(), Notes()
        self.now = int(time.time() * 1000)
        self.btc = breakout_series(self.now)
        self.md.c[(BTC, "1D")] = self.btc
        self.md.px.update({BTC: 110.0, ARB: 100.0})
        make_user(self.store, amount=70.0, strategy="auto")

    async def run_user(self, sid, inst, entry, stop, side="long"):
        d = regime.with_expansion(regime.choose(self.btc, 0, 0), [sid])
        d.btc_bias = 1
        sig = Signal(sid, inst, side, entry, stop, None, "t", self.now)
        await engine.process_user(self.store, self.md, self.notes, self.store.user(1), {sid: [sig]}, d, self.now)
        return [p for p in self.store.open_positions(1) if p["strategy"] == sid]

    def fill(self, n, side):
        for i in range(n):
            inst = f"X{i}-USDT-SWAP"
            self.md.px[inst] = 100.0
            self.store.add_position(1, strategy="copy", inst=inst, side=side, mode="paper", notional=0.5, contracts=None,
                                    entry=100, stop=95 if side == "long" else 105, tp=None, reason="x",
                                    opened_ts_ms=self.now - 30 * HOUR)

    async def test_auto_opens_an_expansion_trade_at_fixed_risk(self):
        pos = await self.run_user("trend_x_wide", ARB, 100.0, 95.0)
        self.assertEqual(len(pos), 1)
        self.assertAlmostEqual(risk.trade_risk_amount(pos[0]["notional"], 100.0, 95.0), 70.0 * risk.AUTO_FIXED_RISK["trend_x_wide"] * risk.EXISTING_AUTO_RISK_SCALE, places=6)

    async def test_against_the_btc_regime_is_refused(self):
        self.assertEqual(await self.run_user("trend_x_wide", ARB, 100.0, 105.0, "short"), [])

    async def test_thirteenth_slot_is_usable(self):
        self.fill(13, "short")
        self.assertEqual(len(await self.run_user("trend_x_wide", ARB, 100.0, 95.0)), 1)

    async def test_seventeenth_slot_is_refused(self):
        self.fill(16, "short")
        self.assertEqual(await self.run_user("trend_x_wide", ARB, 100.0, 95.0), [])

    async def test_original_methods_use_fixed_risk_in_auto(self):
        sig = Signal("trend", BTC, "long", 110.0, 99.0, None, "t", self.now)
        await engine._open(self.store, self.md, self.notes, self.store.user(1), REGISTRY["trend"], sig, False, [], 0.2,
                           apply_learning=False)
        p = self.store.open_positions(1)[0]
        # this breakout closes far above its 50-day average, so the do-not-chase rule halves the fixed risk
        self.assertAlmostEqual(risk.trade_risk_amount(p["notional"], 110.0, 99.0),
                               70.0 * risk.AUTO_FIXED_RISK["trend"] * risk.EXISTING_AUTO_RISK_SCALE * risk.STRETCH_SCALE, places=6)

    async def test_smallest_contract_floor_on_seventy_usdt(self):
        seen = []
        real = risk.size_trade

        def spy(*a, **k):
            out = real(*a, **k)
            seen.append(out)
            return 0.0, "min_contract_too_risky"

        async def info(uid, md, inst):
            return {"ctVal": 0.025, "minSz": 1.0, "lotSz": 1.0, "tickSz": 0.1}       # 2.5 USDT smallest order

        with patch.object(engine.exchanges, "instrument", info), patch.object(risk, "size_trade", spy):
            u = self.store.user(1)
            for stop in (90.0, 80.0):
                sig = Signal("trend_x_wide", ARB, "long", 100.0, stop, None, "t", self.now + int(stop))
                await engine._open(self.store, self.md, self.notes, u, REGISTRY["trend_x_wide"], sig, True, [], 1.0,
                                   apply_learning=False)
        self.assertEqual(seen, [(2.5, "min_contract"), (0.0, "min_contract_too_risky")])
        self.assertEqual(self.notes.msgs, [])

    async def test_hourly_trail_becomes_the_resting_stop(self):
        cs = hourly(self.now)
        opened = cs[-20].ts + 60_000
        cs = cs[:-20] + [Candle(c.ts, 100 + i, 101 + i, 99.5 + i, 100.5 + i, 1.0) for i, c in enumerate(cs[-20:])]
        self.store.add_position(1, strategy="breakout1h", inst=BTC, side="long", mode="paper", notional=5, contracts=None,
                                entry=100, stop=97, tp=None, reason="x", opened_ts_ms=opened)
        pos = self.store.open_positions(1)[0]
        h = REGISTRY["breakout1h"]
        await engine._ratchet_stop(self.store, self.md, self.notes, self.store.user(1), pos, h, cs, False, 119.5)
        self.assertAlmostEqual(self.store.open_positions(1)[0]["trail_stop"], h.trail_level("long", opened, cs, 100.0))

    async def test_hourly_trail_never_loosens_the_stop(self):
        cs = hourly(self.now, 100.0)
        opened = cs[-3].ts + 60_000
        h = REGISTRY["breakout1h"]
        for side, stop in (("long", 97.5), ("short", 102.5)):
            self.store.add_position(1, strategy="breakout1h", inst=BTC, side=side, mode="paper", notional=5, contracts=None,
                                    entry=100, stop=stop, tp=None, reason="x", opened_ts_ms=opened)
            pos = [p for p in self.store.open_positions(1) if p["side"] == side][0]
            await engine._ratchet_stop(self.store, self.md, self.notes, self.store.user(1), pos, h, cs, False, 100.0)
        self.assertFalse(any(p.get("trail_stop") for p in self.store.open_positions(1)))

    async def test_reallocation_ignores_expansion_sleeves(self):
        d = regime.choose(self.btc, 0, 0)
        d.strategies, d.weights, d.btc_bias = ["grid", "breakout4h"], {"grid": 0.1, "breakout4h": 0.05}, 1
        u = self.store.user(1)
        with patch.object(engine.exchanges, "supports", lambda uid, what: False):
            plain = await engine.auto_decision_for_account(self.store, self.md, d, {}, u, [], False, self.now)
            wide = await engine.auto_decision_for_account(self.store, self.md, regime.with_expansion(d, ["breakout1h"]),
                                                          {}, u, [], False, self.now)
        self.assertEqual(wide.weights, plain.weights)
        self.assertEqual(wide.strategies, [*plain.strategies, "breakout1h"])
        self.assertEqual(wide.why_en.count(regime.EXPANSION_NOTE[1]), 1)

    async def test_candles_are_fetched_once_per_bar(self):
        calls = []
        now = self.now // HOUR * HOUR + 60_000

        async def candles(inst, bar="1D", limit=120):
            calls.append(inst)
            return hourly(now)

        engine._BAR_CACHE.clear()
        with patch.object(marketdata, "candles", candles):
            a = await engine._closed_bars(marketdata, BTC, "1H", now)
            await engine._closed_bars(marketdata, BTC, "1H", now + 60_000)
            self.assertEqual(len(calls), 1)
            await engine._closed_bars(marketdata, BTC, "1H", now + HOUR)
            self.assertEqual(len(calls), 2)
        h = REGISTRY["breakout1h"]
        engine._scan_cached(marketdata, h, BTC, a).risk_scale = 0.5
        self.assertEqual(engine._scan_cached(marketdata, h, BTC, a).risk_scale, 1.0)
        engine._BAR_CACHE.clear()
        engine._SCAN_CACHE.clear()


class CopyFixTests(unittest.IsolatedAsyncioTestCase):
    def test_one_way_long_is_copied_long(self):
        rows = [{"instId": BTC, "posSide": "net", "subPos": s, "openTime": "1000", "markPx": "100", "subPosId": s} for s in ("3", "-3")]
        self.assertEqual([s["side"] for s in copytrade.fresh_signals({"c": rows}, {BTC}, 2000)], ["long", "short"])

    async def test_unreadable_book_is_not_followed_unchecked(self):
        hist = [{"openAvgPx": "100", "closeAvgPx": "103", "posSide": "long", "lever": "3", "closeTime": str(i), "subPosId": str(i)}
                for i in range(20)]

        async def get(path, params, ttl=30.0):
            if path.endswith("public-lead-traders"):
                return [{"ranks": [{"uniqueCode": "BAD"}, {"uniqueCode": "OK"}]}]
            if path.endswith("subpositions-history"):
                return hist
            if params["uniqueCode"] == "BAD":
                raise RuntimeError("okx 50011: rate limit")
            return []

        async def nap(_):
            pass

        old = dict(copytrade._state)
        try:
            with patch.object(copytrade.asyncio, "sleep", nap):
                self.assertEqual(await copytrade.refresh(get), ["OK"])
            self.assertLess(time.time() - copytrade._state["ts"], copytrade.REFRESH_S)
            self.assertGreater(time.time() - copytrade._state["ts"], copytrade.REFRESH_S - 700)
        finally:
            copytrade._state.update(old)


if __name__ == "__main__":
    unittest.main()


class HeldAndManualTests(unittest.TestCase):
    def test_the_wider_methods_are_in_manual_and_auto(self):
        import manual
        import regime
        for sid in ("trend_x_wide", "momentum4h_wide", "breakout1h"):
            self.assertIn(sid, manual.SIGNAL_STRATEGIES)
        self.assertEqual(regime.AUTO_HELD, ())


class ShortLockTests(unittest.TestCase):
    def test_only_shorts_of_signal_methods_lock_profit_late(self):
        for sid in risk.SIGNAL_METHODS:
            if risk.LOCK_RULES.get(sid):
                self.assertIsNone(risk.lock_rule(sid, "long"))
                self.assertEqual(risk.lock_rule(sid, "short"), (2.0, 2.5))
        self.assertEqual(risk.lock_rule("copy", "short"), risk.DEFAULT_LOCK)
        self.assertIsNone(risk.lock_rule("resmom", "short"))
        rule = risk.lock_rule("breakout1h", "short")
        level = lambda mark, stop=104.0: risk.profit_lock_level("short", 100.0, 104.0, mark, stop,
                                                                start_r=rule[0], gap_r=rule[1])
        self.assertIsNone(level(93.0))                          # +1.75R: the first stop stays
        self.assertLess(level(91.0), 100.0)                     # +2.25R: break-even plus costs
        self.assertGreater(level(91.0), 99.5)
        self.assertLess(level(85.0), 96.5)                      # +3.75R: at least 1R locked
