"""Automatic vs manual modes, and the risk level."""
import tempfile
import time
import unittest
from pathlib import Path

import engine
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
        self.assertAlmostEqual(high.open_positions(1)[0]["notional"], base.open_positions(1)[0]["notional"] * 1.5, places=3)


if __name__ == "__main__":
    unittest.main()
