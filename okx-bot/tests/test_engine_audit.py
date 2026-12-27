"""Faults found by reading engine.py end to end (2026-12-27). Each test failed before its fix."""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import engine, gridbot, okx_client
from marketdata import Candle
from store import Store
from test_engine import BTC, HOUR, FakeMD, Notes, breakout_series, make_user

ETH = "ETH-USDT-SWAP"


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "a.sqlite3")
        self.md, self.notes = FakeMD(), Notes()
        self.now = int(time.time() * 1000)
        self.md.c[(BTC, "1D")] = breakout_series(self.now)
        self.md.px.update({BTC: 110.0, ETH: 100.0})

    def add(self, inst=ETH, mode="paper", strategy="manual", notional=20.0, entry=100.0, stop=95.0, **kw):
        return self.store.add_position(1, strategy=strategy, inst=inst, side=kw.pop("side", "long"), mode=mode, notional=notional,
                                       contracts=kw.pop("contracts", None), entry=entry, stop=stop, tp=None,
                                       reason=kw.pop("reason", "t"))

    def lose(self, pnl):
        self.store.close_position(self.add(), 95.0, pnl, "stop loss", exit_ts_ms=self.now - 1000)

    def card(self):
        return engine.open_from_card(self.store, self.md, self.notes, 1, BTC, "long", 110.0, 2.0)


class CardGates(Base):
    def setUp(self):
        super().setUp()
        make_user(self.store, strategy="manual")

    async def test_card_respects_the_daily_loss_cap(self):
        self.lose(-6.0)
        self.store.set(1, equity_mode="paper", day_ts=engine._today(self.now), day_start_equity=100.0, peak_equity=100.0)
        self.assertEqual(await self.card(), "blocked")
        self.assertEqual(self.store.open_positions(1), [])

    async def test_card_never_overwrites_an_unconfirmed_order(self):
        self.store.meta_set("pending_order:1", json.dumps({"inst": ETH, "cl_ord_id": "x"}))
        self.store.meta_set("trade_halt:1", f"{ETH}:pending_order_reconciliation")
        self.assertEqual(await self.card(), "blocked")
        self.assertEqual(self.store.open_positions(1), [])


class LedgersAreSeparate(Base):
    async def test_paper_leftovers_do_not_block_a_live_entry_budget(self):
        make_user(self.store, strategy="manual", mode="live")
        self.store.set(1, connected=1)
        for inst in (BTC, ETH, "SOL-USDT-SWAP"):
            self.add(inst=inst, mode="paper")
        seen = {}

        async def fake_open(store, md, notify, u, strat, sig, live, open_pos, **kw):
            seen["open"] = list(open_pos)
            return True

        with patch.object(engine, "_open", fake_open), patch.object(engine.config, "live_allowed", lambda uid: True):
            self.assertEqual(await self.card(), "ok")
        self.assertEqual(seen["open"], [])


class StandalonePatientIsGuarded(Base):
    async def test_kill_switch_runs_even_when_new_buys_are_gated(self):
        make_user(self.store, strategy="patient")
        self.lose(-16.0)
        self.add(inst=ETH)
        self.store.set(1, equity_mode="paper", day_ts=engine._today(self.now), day_start_equity=100.0, peak_equity=100.0)
        decision = engine.regime.choose([], 0, 0, 0, 0)          # unknown market: Patient buys are gated
        decision.btc_bias = None
        self.md.candles = AsyncMock(return_value=[])
        await engine.process_user(self.store, self.md, self.notes, self.store.user(1), {}, decision, self.now)
        self.assertEqual(self.store.user(1)["paused"], 1)


class LostLoginKeepsPaperManaged(Base):
    async def test_paper_stop_still_fills_when_the_exchange_query_fails(self):
        make_user(self.store)
        self.add(mode="live", inst=BTC, contracts=1.0)
        paper = self.add(mode="paper")
        self.store._db.execute("UPDATE positions SET opened_ts=?, last_check_ts=? WHERE id=?",
                               (self.now - 5 * HOUR, self.now - 5 * HOUR, paper))
        hour = (self.now // HOUR) * HOUR
        self.md.c[(ETH, "1H")] = [Candle(hour - 2 * HOUR, 100, 101, 90, 92, 1.0)]
        with patch.object(engine.okx, "open_positions", AsyncMock(side_effect=okx_client.OkxError("login expired"))):
            with self.assertRaises(okx_client.OkxError):
                await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), True)
        self.assertEqual([p["mode"] for p in self.store.open_positions(1)], ["live"])


class GridValue(Base):
    def grid(self, mode="paper"):
        lo, hi, stop = gridbot.levels(100.0, 0.1)
        algo = "paper" if mode == "paper" else "g1"
        return self.add(strategy="grid", side="short", mode=mode, notional=200.0, entry=100.0, stop=stop,
                        reason=gridbot.grid_tag(algo, lo, hi, 20))

    def flat_bars(self, price):
        hour = (self.now // HOUR) * HOUR
        self.md.c[(ETH, "1H")] = [Candle(hour, price, price, price, price, 1.0)]
        self.md.px[ETH] = price

    async def test_paper_grid_is_not_valued_as_a_full_short(self):
        make_user(self.store)
        self.grid()
        self.store._db.execute("UPDATE positions SET opened_ts=?", (self.now - HOUR,))
        self.flat_bars(100.0)
        equity, _ = await engine._equity(self.store, self.md, 1, 100.0, "paper")
        frac, _ = gridbot.simulate_short(self.md.c[(ETH, "1H")], 100.0, *gridbot.levels(100.0, 0.1)[:2], 20)
        self.assertAlmostEqual(equity, 100.0 + frac * 200.0)

    async def test_live_grid_uses_the_exchange_figure(self):
        make_user(self.store, mode="live")
        self.grid("live")
        self.md.px[ETH] = 80.0                                   # a full short would read +40 USDT
        with patch.object(engine.okx, "grid_details", AsyncMock(return_value={"state": "running", "pnl": 1.5})):
            equity, _ = await engine._equity(self.store, self.md, 1, 100.0, "live")
        self.assertAlmostEqual(equity, 101.5)


class GridCreateOutcome(Base):
    async def run_open(self, rows):
        make_user(self.store, amount=1000.0, strategy="grid", mode="live")
        sig = engine.Signal("grid", ETH, "short", 100.0, 113.3, None, "grid:0.1:20", self.now)
        lo, hi, _ = gridbot.levels(100.0, 0.1)
        rows = [{**r, "minPx": str(lo), "maxPx": str(hi)} for r in rows]
        with patch.object(engine.okx, "open_positions", AsyncMock(return_value=[])), \
             patch.object(engine.okx, "usdt_balance", AsyncMock(return_value={"available": 10_000.0})), \
             patch.object(engine.okx, "grid_create", AsyncMock(side_effect=okx_client.TransientOkxError("timeout"))), \
             patch.object(engine.okx, "grid_orders", AsyncMock(return_value=rows)):
            return await engine._open_grid(self.store, self.md, self.notes, self.store.user(1), engine.REGISTRY["grid"], sig,
                                           True, [], 1000.0, 100.0)

    async def test_grid_created_behind_a_timeout_is_adopted(self):
        self.md.grid_min_investment = AsyncMock(return_value=1.0)
        self.assertTrue(await self.run_open([{"instId": ETH, "algoId": "g9", "gridNum": "20"}]))
        self.assertIn("grid:g9:", self.store.open_positions(1)[0]["reason_open"])

    async def test_grid_timeout_with_nothing_on_okx_is_reported_as_unconfirmed(self):
        self.md.grid_min_investment = AsyncMock(return_value=1.0)
        self.assertFalse(await self.run_open([]))
        self.assertEqual(self.store.open_positions(1), [])


class FailedKillIsRetried(Base):
    async def test_close_that_failed_is_retried_next_cycle(self):
        make_user(self.store)
        self.lose(-16.0)
        self.add(inst=ETH)
        self.store.set(1, equity_mode="paper", day_ts=engine._today(self.now), day_start_equity=100.0, peak_equity=100.0)
        price = self.md.px.pop(ETH)                              # first attempt: no price, the close fails
        u = self.store.user(1)
        await engine._kill_positions(self.store, self.md, self.notes, u, "paper")
        self.store.set(1, paused=1)
        self.assertEqual(len(self.store.open_positions(1)), 1)
        self.md.px[ETH] = price
        self.md.c[(ETH, "1H")] = []
        await engine.manage_card_trades(self.store, self.md, self.notes, set())
        self.assertEqual(self.store.open_positions(1), [])


class PanicPaperGrid(GridValue):
    async def test_panic_books_the_grid_replay_not_a_full_short(self):
        import bot
        make_user(self.store)
        self.grid()
        self.store._db.execute("UPDATE positions SET opened_ts=?", (self.now - HOUR,))
        self.flat_bars(100.0)
        expected = await engine._grid_stop_pnl(self.md, 1, self.store.open_positions(1)[0], False, 100.0)
        update = type("U", (), {"effective_user": type("E", (), {"id": 1})()})()
        with patch.object(bot, "store", self.store), patch.object(bot, "reply", AsyncMock()), \
             patch.object(bot.marketdata, "last_price", self.md.last_price), patch.object(bot.marketdata, "candles", self.md.candles):
            await bot.cmd_panic(update, None)
        self.assertAlmostEqual(self.store.closed_positions(1)[0]["pnl"], expected)


class Digest(Base):
    async def test_counts_only_the_current_ledger_and_includes_spot_sales(self):
        make_user(self.store)
        self.add(mode="live", inst=BTC)
        self.store.meta_set("patient:1:paper", json.dumps({"lots": [], "next_id": 2, "last_buy": {}, "realized": 3.0, "closed": [
            {"inst": "BTC-USDT", "profit": 3.0, "cost": 10.0, "buy_ts": self.now - HOUR, "sell_ts": self.now}]}))
        day = self.now - self.now % 86_400_000 + 19 * HOUR
        with patch.object(engine, "t", lambda lang, key, **kw: json.dumps(kw)):
            await engine.send_digests(self.store, self.notes, [self.store.user(1)], day)
        out = json.loads(self.notes.msgs[0][1])
        self.assertEqual((out["n_open"], out["today"], out["n_today"], out["total"]), (0, "+3.00", 1, "+3.00"))


if __name__ == "__main__":
    unittest.main()
