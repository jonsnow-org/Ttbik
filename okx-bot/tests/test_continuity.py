"""Continuous operation: nothing heals only by hand, and one stuck item never stops the rest."""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, copytrade, engine
from store import Store
from test_engine import FakeMD, Notes, BTC, breakout_series, make_user

ETH = "ETH-USDT-SWAP"


class FakeOkx:
    """Exchange double: no positions unless given, orders unknown unless given."""
    contracts_for = staticmethod(engine.okx_client.contracts_for)

    def __init__(self, positions=(), history=(), details=None, place_error=None):
        self.positions, self.history, self.details, self.place_error = list(positions), list(history), details, place_error
        self.placed = []

    async def open_positions(self, uid): return list(self.positions)
    async def position_history(self, uid, inst): return [dict(r) for r in self.history]
    async def pos_mode(self, uid): return "net_mode"
    async def usdt_balance(self, uid): return {"available": 1000.0, "equity": 1000.0}
    async def set_leverage(self, uid, *a): pass
    async def pending_algo_orders(self, uid, inst):
        return [{"instId": inst, "side": "sell", "sz": "100", "slTriggerPx": "90", "algoId": "a1", "reduceOnly": "true", "posSide": "net"}]

    async def place_market(self, uid, inst, *a, **k):
        self.placed.append(inst)
        raise self.place_error

    async def order_details(self, *a, **k):
        if self.details is None:
            raise engine.okx_client.OkxError("Error: Order does not exist")
        return dict(self.details)


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md = FakeMD()
        self.now = time.time()
        self.md.c[(BTC, "1D")] = breakout_series(int(self.now * 1000))
        self.md.px[BTC] = 110.0
        self.md.px[ETH] = 100.0
        self.notes = Notes()
        self.old = (engine.okx, config.LIVE_ENABLED, config.LIVE_ALLOWLIST)
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST = True, {1}
        make_user(self.store, mode="live")
        self.store.set(1, connected=1)

    def tearDown(self):
        engine.okx, config.LIVE_ENABLED, config.LIVE_ALLOWLIST = self.old

    def pending(self, age):
        self.store.meta_set("pending_order:1", json.dumps({
            "cl_ord_id": "c1", "ord_id": None, "strategy": "trend", "inst": BTC, "side": "long", "entry": 100.0, "stop": 95.0,
            "tp": None, "reason": "t", "ct_val": 0.01, "desired_contracts": 1.0,
            "created_ts": int(time.time() - age), "created_ts_ms": int((time.time() - age) * 1000)}))
        self.store.meta_set("trade_halt:1", BTC + ":pending_order_reconciliation")

    def position(self, inst=ETH, contracts=10.0, pos_id="p1", opened_ms=None):
        return self.store.add_position(1, strategy="trend", inst=inst, side="long", mode="live", notional=10.0, contracts=contracts,
                                       entry=100.0, stop=90.0, tp=None, reason="t", exchange_pos_id=pos_id, opened_ts_ms=opened_ms)

    async def recover(self):
        return await engine._recover_pending_entry(self.store, self.notes, self.store.user(1))


class PendingOrderTests(Base):
    async def test_order_unknown_to_okx_is_dropped_after_the_grace_period(self):
        engine.okx = FakeOkx()
        self.pending(age=30)
        self.assertFalse(await self.recover())                      # may still be in flight
        self.assertTrue(self.store.meta_get("trade_halt:1"))
        self.pending(age=600)
        self.assertTrue(await self.recover())
        self.assertFalse(self.store.meta_get("pending_order:1"))
        self.assertEqual(self.store.meta_get("trade_halt:1"), "")

    async def test_exchange_rejection_opens_nothing_and_halts_nothing(self):
        engine.okx = FakeOkx(place_error=engine.okx_client.OkxError("Error: [51008] Order failed. Insufficient USDT margin"))
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(engine.okx.placed, [BTC])
        self.assertFalse(self.store.meta_get("pending_order:1"))
        self.assertFalse(self.store.meta_get("trade_halt:1"))
        self.assertEqual(self.store.open_positions(1), [])

    async def test_filled_and_closed_order_without_history_is_booked_at_the_stop(self):
        engine.okx = FakeOkx(details={"state": "filled", "accFillSz": "1", "ordId": "o1", "avgPx": "100"})
        self.pending(age=600)
        self.assertFalse(await self.recover())
        self.pending(age=2000)
        self.assertTrue(await self.recover())
        closed = self.store.closed_positions(1, mode="live")
        self.assertEqual(len(closed), 1)
        self.assertLess(closed[0]["pnl"], 0)
        self.assertEqual(self.store.meta_get("trade_halt:1"), "")

    async def test_lasting_size_mismatch_books_only_our_fill(self):
        engine.okx = FakeOkx(positions=[{"instId": BTC, "posSide": "net", "pos": "1.5", "avgPx": "100", "posId": "x"}],
                             details={"state": "filled", "accFillSz": "1", "ordId": "o1"})
        self.pending(age=60)
        self.assertFalse(await self.recover())
        self.assertFalse(await self.recover())
        self.assertEqual(len(self.notes.msgs), 1)                   # told once, not on every retry
        self.pending(age=1000)
        self.assertTrue(await self.recover())
        self.assertEqual(self.store.open_positions(1)[0]["contracts"], 1.0)
        self.assertEqual(self.store.meta_get("trade_halt:1"), "")

    async def test_kill_switch_still_works_during_a_halt(self):
        engine.okx = FakeOkx(details={"state": "live", "accFillSz": "0"})
        engine.okx.cancel_order = None
        self.pending(age=10)
        self.store.set(1, peak_equity=200.0, equity_mode="live")
        await engine.process_user(self.store, self.md, self.notes, self.store.user(1), {}, engine.regime.choose([], 0, 0),
                                  int(self.now * 1000))
        self.assertEqual(self.store.user(1)["paused"], 1)


class PositionReconcileTests(Base):
    async def test_missing_settlement_is_quiet_and_does_not_stop_other_instruments(self):
        self.position()
        engine.okx = FakeOkx(place_error=engine.okx_client.OkxError("Error: [51008] no margin"))
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(engine.okx.placed, [BTC])                  # the BTC signal was still acted on
        self.assertFalse(self.store.meta_get("trade_halt:1"))
        self.assertFalse([m for m in self.notes.msgs if "settlement" in m[1]])
        self.assertEqual(self.store.open_positions(1)[0]["reconcile_status"], "pending")

    async def test_partial_close_at_okx_is_followed(self):
        self.position()
        engine.okx = FakeOkx(positions=[{"instId": ETH, "posSide": "net", "pos": "4", "posId": "p1"}])
        await engine.manage_positions(self.store, self.md, self.notes, self.store.user(1), True)
        pos = self.store.open_positions(1)[0]
        self.assertEqual((pos["contracts"], pos["reconcile_status"]), (4.0, "ok"))
        self.assertAlmostEqual(pos["notional"], 4.0)
        self.assertFalse(self.store.meta_get("trade_halt:1"))

    def test_reused_position_id_still_settles_the_right_lifetime(self):
        opened = int(self.now * 1000)
        row = lambda ctime, utime, pnl: {"instId": ETH, "posId": "p1", "direction": "long", "cTime": str(ctime),
                                         "uTime": str(utime), "closeAvgPx": "101", "realizedPnl": pnl}
        rows = [row(opened - 90_000_000, opened - 80_000_000, "5"), row(opened + 1000, opened + 5000, "-1")]
        pos = {"inst": ETH, "side": "long", "opened_ts": opened, "exchange_pos_id": "p1"}
        self.assertEqual(engine._history_row_for_position(rows, pos)["_bot_realized_pnl"], -1.0)
        self.assertIsNone(engine._history_row_for_position(rows[:1], pos))      # only the old lifetime: not ours


class StarvationAndCopyTests(Base):
    async def test_one_refused_instrument_does_not_block_the_next_signal(self):
        seen = []

        async def fake_open(store, md, notify, u, strat, sig, *a, **kwargs):
            seen.append(sig.inst)
            if sig.inst == BTC:
                raise engine.okx_client.OkxError("Error: [59102] leverage refused")
            return False

        engine.okx = FakeOkx()
        old, engine._open = engine._open, fake_open
        try:
            sigs = {"trend": [engine.Signal("trend", i, "long", 100, 90, None, "t", int(self.now * 1000)) for i in (BTC, ETH)]}
            decision = engine.regime.choose(breakout_series(int(self.now * 1000)), 2, 0)
            decision.btc_bias = 1
            await engine.process_user(self.store, self.md, self.notes, self.store.user(1), sigs, decision, int(self.now * 1000))
        finally:
            engine._open = old
        self.assertEqual(seen, [BTC, ETH])

    async def test_refresh_replaces_leaders_who_hide_positions_and_drops_gone_ones(self):
        hist = [{"openAvgPx": "100", "closeAvgPx": "103", "posSide": "long", "lever": "3", "closeTime": str(i), "subPosId": str(i)}
                for i in range(20)]

        async def get(path, params, ttl=30.0):
            if path.endswith("public-lead-traders"):
                return [{"ranks": [{"uniqueCode": c} for c in ("HIDDEN", "OPEN", "GONE")]}]
            if path.endswith("subpositions-history"):
                return hist
            if params["uniqueCode"] == "GONE":
                raise RuntimeError("okx 59269: This futures lead trader doesn't exist")
            return [{"instId": "" if params["uniqueCode"] == "HIDDEN" else BTC, "subPosId": "1"}]

        old = dict(copytrade._state)
        try:
            codes = await copytrade.refresh(get)
            self.assertNotIn("HIDDEN", codes)
            self.assertIn("OPEN", codes)
            await copytrade.current_positions(get, ["GONE"])
            self.assertNotIn("GONE", copytrade._state["codes"])
        finally:
            copytrade._state.update(old)


if __name__ == "__main__":
    unittest.main()
