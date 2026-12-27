"""Two Auto paths: no-leverage (1x perps and grid + Patient spot) and leveraged (up to 3x, grid + Patient spot)."""
import asyncio
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

import config
import engine
import plan
import regime
from store import Store
from test_engine import FakeMD, Notes, breakout_series, make_user, BTC
from test_trade_learning import AutoExecutionIntegrationTests as _T


def decision(grid=1):
    cs = _T.strong_uptrend()
    return regime.choose(cs, 1, 0, 0, grid)


class DecisionPathTests(unittest.IsolatedAsyncioTestCase):
    async def build(self, strategy, amount=1000.0, grid=0):
        store = Store(Path(tempfile.mkdtemp()) / "m.sqlite3")
        d = decision(grid)
        before = dict(d.weights)
        out = await engine.auto_decision_for_account(
            store, None, d, {}, {"tg_id": 5, "amount": amount, "strategy": strategy}, [], False, int(time.time() * 1000))
        self.assertEqual(d.weights, before)                      # shared market decision is never mutated
        return out

    async def test_no_leverage_path_has_patient_and_runs_the_grid_at_one_times(self):
        out = await self.build("auto1x")
        self.assertGreater(out.weights.get("patient", 0.0), 0.0)
        self.assertEqual(engine.grid_leverage({"strategy": "auto1x"}), 1)
        self.assertEqual(engine.grid_leverage({"strategy": "auto"}), engine.gridbot.LEV)

    def test_every_auto_mode_is_paid_for_users_and_free_for_the_owner(self):
        store = Store(Path(tempfile.mkdtemp()) / "p.sqlite3")
        with mock.patch.object(config, "ADMIN_IDS", {99}):
            for mode in ("auto", "auto1x", "auto_smart"):
                self.assertIn(mode, plan.PAID_METHODS)
            self.assertEqual({s for s in ("trend", "manual", "copy", "lottery", "momentum4h", "patient")
                              if s not in plan.PAID_METHODS}, {"trend", "manual"})
            self.assertTrue(plan.locked(store, 5, True))             # a user with real money
            self.assertFalse(plan.locked(store, 5, False))           # paper stays free
            self.assertFalse(plan.locked(store, 99, True))           # the owner is never charged

    async def test_leveraged_path_keeps_patient_too(self):
        out = await self.build("auto")
        self.assertGreater(out.weights.get("patient", 0.0), 0.0)
        self.assertLessEqual(sum(out.weights.values()), 1.0 - regime.CASH_RESERVE + 1e-9)

    async def test_patient_is_left_out_of_either_path_when_the_share_is_below_one_lot(self):
        for mode in ("auto", "auto1x"):
            self.assertNotIn("patient", (await self.build(mode, amount=30.0)).weights, mode)

    def test_is_auto_recognises_both_paths_only(self):
        self.assertTrue(engine.is_auto({"strategy": "auto"}))
        self.assertTrue(engine.is_auto({"strategy": "auto1x"}))
        for sid in ("trend", "copy", "lottery", "momentum4h", "patient", None, ""):
            self.assertFalse(engine.is_auto({"strategy": sid}))


class NoLeveragePositionSizeTests(unittest.IsolatedAsyncioTestCase):
    async def size(self, strategy):
        store = Store(Path(tempfile.mkdtemp()) / "s.sqlite3")
        md, notes, now = FakeMD(), Notes(), time.time()
        md.c[(BTC, "1D")] = breakout_series(int(now * 1000))
        md.px[BTC] = 110.0
        make_user(store, amount=1000.0, strategy=strategy)
        await engine.tick(store, notes, md, now)
        return store.open_positions(1)

    async def test_no_leverage_never_exceeds_one_times_its_sleeve(self):
        pos = await self.size("auto1x")
        for p in pos:
            share = regime.BASE_WEIGHT.get(p["strategy"], 1.0)
            self.assertLessEqual(p["notional"], 1000.0 * share * 1.0 + 1e-6, p)

    async def test_no_leverage_is_never_larger_than_leveraged(self):
        a, b = await self.size("auto1x"), await self.size("auto")
        self.assertLessEqual(sum(p["notional"] for p in a), sum(p["notional"] for p in b) + 1e-6)


if __name__ == "__main__":
    unittest.main()
