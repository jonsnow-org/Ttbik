"""Automatic vs manual modes, and the risk level."""
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

import engine
import regime
from marketdata import Candle
import factor_adoption
import risk
from store import Store
from test_engine import BTC, FakeMD, Notes, breakout_series, make_user


class LevelRuleTests(unittest.TestCase):
    def test_raise_needs_clear_trend_winning_history_and_small_drawdown(self):
        wins = [1.0] * 20
        level = lambda state, conf, pnls: risk.auto_level_for_account(state, conf, 1000.0, pnls)
        self.assertEqual(level("uptrend", 80, wins), 1.5)
        self.assertEqual(level("uptrend", 80, wins[:19]), 1.0)                # not enough evidence yet
        self.assertEqual(level("uptrend", 50, wins), 1.0)
        self.assertEqual(level("sideways", 90, wins), 1.0)
        self.assertEqual(level("uptrend", 80, [100.0] * 20 + [-200.0]), 1.0)  # well below the best balance
        self.assertEqual(level("uptrend", 80, [-1.0] * 20), 1.0)

    def test_user_level_accepts_only_the_offered_values(self):
        for stored, used in ((None, 1.0), (1.5, 1.5), (2.0, 2.0), (9.0, 1.0)):
            self.assertEqual(engine.user_level({"risk_level": stored}), used)


class ModeTests(unittest.IsolatedAsyncioTestCase):
    async def run_tick(self, **fields):
        store = Store(Path(tempfile.mkdtemp()) / "m.sqlite3")
        md, notes, now = FakeMD(), Notes(), time.time()
        md.c[(BTC, "1D")] = breakout_series(int(now * 1000))
        md.px[BTC] = 110.0
        level = fields.pop("risk_level", None)
        make_user(store, amount=1000.0, **fields)
        if level:
            store.set(1, risk_level=level)
        await engine.tick(store, notes, md, now)
        return store, md, notes

    async def test_manual_mode_never_opens_by_itself(self):
        store, _, _ = await self.run_tick(strategy="manual")
        self.assertEqual(store.open_positions(1), [])
        self.assertEqual([u["tg_id"] for u in store.feed_users(store.user(1)["consent_ver"])], [1])

    async def test_automatic_users_get_no_cards_and_cannot_tap_old_ones(self):
        store, md, notes = await self.run_tick(strategy="trend")
        self.assertEqual(store.feed_users(store.user(1)["consent_ver"]), [])
        result = await engine.open_from_card(store, md, notes, 1, BTC, "long", 110.0, 2.0)
        self.assertEqual(result, "auto_mode")

    async def test_chosen_level_scales_the_position(self):
        base, _, _ = await self.run_tick(strategy="trend")
        high, _, _ = await self.run_tick(strategy="trend", risk_level=1.5)
        self.assertEqual(len(base.open_positions(1)), 1)
        # The hard 1.5% per-trade limit still caps a raised level: the base size is already MIN_RISK_SCALE of it.
        gain = min(1.5, 1.0 / regime.MIN_RISK_SCALE)
        self.assertAlmostEqual(high.open_positions(1)[0]["notional"], base.open_positions(1)[0]["notional"] * gain, places=3)



HOUR = 3_600_000


class SwitchingTests(unittest.IsolatedAsyncioTestCase):
    async def test_switching_between_every_method_keeps_the_open_position_and_never_errors(self):
        store = Store(Path(tempfile.mkdtemp()) / "w.sqlite3")
        md, notes, now = FakeMD(), Notes(), time.time()
        md.c[(BTC, "1D")] = breakout_series(int(now * 1000))
        md.px[BTC] = 110.0
        make_user(store, amount=1000.0, strategy="trend")
        await engine.tick(store, notes, md, now)
        opened = store.open_positions(1)
        self.assertEqual(len(opened), 1)
        for sid in ("auto", "manual", "auto_smart", "patient", "copy", "lottery", "momentum4h", "auto1x", "trend"):
            store.set(1, strategy=sid)
            await engine.tick(store, notes, md, now + 60)
            held = [p for p in store.open_positions(1) if p["id"] == opened[0]["id"]]
            self.assertEqual(len(held), 1, sid)                      # switching never closes or duplicates it
            self.assertEqual(len([p for p in store.open_positions(1) if p["inst"] == BTC]), 1, sid)
        errors = [r for r in store._db.execute("SELECT * FROM audit WHERE event IN ('tick_error','open_error')").fetchall()]
        self.assertEqual(errors, [])
        md.px[BTC] = 1.0                                             # the stop still works after all the switching
        next_hour = (int(now * 1000) // HOUR + 1) * HOUR             # paper stops are read from hourly candles
        md.c[(BTC, "1H")] = [Candle(next_hour, 2.0, 2.0, 1.0, 1.0, 10.0)]
        store.set(1, strategy="manual")
        await engine.tick(store, notes, md, now + 120)
        self.assertEqual(store.open_positions(1), [])



class ProtectionLineTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_shows_how_much_of_each_limit_is_used(self):
        import bot
        bot.store = Store(Path(tempfile.mkdtemp()) / "g.sqlite3")
        now = time.time()
        make_user(bot.store, amount=100.0, strategy="trend")
        self.assertIsNone(await bot.protection_usage(bot.store.user(1), now))          # no baseline yet
        bot.store.set(1, equity_mode="paper", peak_equity=110.0, day_start_equity=102.0,
                      day_ts=engine._today(int(now * 1000)))
        day, drawdown = await bot.protection_usage(bot.store.user(1), now)
        self.assertAlmostEqual(day, 0.02)
        self.assertAlmostEqual(drawdown, 10 / 110)



class PositionCountTests(unittest.TestCase):
    def test_small_positions_no_longer_fill_every_slot_after_three(self):
        import risk
        self.assertEqual(risk.order_allowed("BTC-USDT-SWAP", 1, 3, True, "copy"), (True, "ok"))
        self.assertEqual(risk.order_allowed("BTC-USDT-SWAP", 1, 12, True, "copy"), (False, "too_many_positions"))
        self.assertEqual(risk.order_allowed("BTC-USDT-SWAP", 1, 5, True, "momentum4h"), (False, "too_many_positions"))
        self.assertEqual(risk.MAX_PORTFOLIO_RISK_PCT, 0.03)          # the money limit is unchanged



class AutoModesKeepEveryMethodTests(unittest.IsolatedAsyncioTestCase):
    async def sleeves(self, mode, state):
        btc = regime.MarketState(state, 30.0, 1, True, 3.0, 8.0, 0.9, 80.0)
        with mock.patch.object(regime, "classify_market", return_value=btc):
            decision = regime.choose([], 1, 1, 1, 1, 1)
        store = Store(Path(tempfile.mkdtemp()) / "s.sqlite3")
        make_user(store, amount=10_000.0, strategy=mode)
        out = await engine.auto_decision_for_account(store, FakeMD(), decision, {}, store.user(1), [], False)
        return set(out.weights)

    async def test_every_auto_path_offers_every_method_the_market_allows(self):
        shared = {"trend", "copy", "momentum4h"}
        for mode in ("auto", "auto1x"):
            self.assertEqual(await self.sleeves(mode, "uptrend"), shared | {"lottery", "patient", "spotgrid"}, mode)
        self.assertEqual(await self.sleeves("auto", "downtrend"), shared | {"grid", "patient", "spotgrid"})
        self.assertEqual(await self.sleeves("auto1x", "downtrend"), shared | {"grid", "patient", "spotgrid"})


if __name__ == "__main__":
    unittest.main()
