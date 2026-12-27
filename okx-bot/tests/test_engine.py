import os, sys, tempfile, time, unittest
import json
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, engine, risk, regime
config.DEMO_ENABLED = True      # the suite drives the engine with simulated fills; the bot itself offers no demo mode
from marketdata import Candle
from store import Store

DAY, HOUR = 86_400_000, 3_600_000
BTC = "BTC-USDT-SWAP"


class FakeMD:
    def __init__(self):
        self.c, self.px = {}, {}

    async def candles(self, inst, bar="1D", limit=120):
        return self.c.get((inst, bar), [])

    async def last_price(self, inst):
        return self.px[inst]

    async def instrument(self, inst):
        return {"ctVal": 0.01, "minSz": 0.01, "lotSz": 0.01, "tickSz": 0.1}


def breakout_series(now_ms):
    """130 flat daily bars plus a recent breakout; enough history for the BTC regime classifier."""
    last_ts = now_ms - DAY - HOUR
    base = last_ts - 130 * DAY
    cs = [Candle(base + i * DAY, 100, 101, 99, 100, 1000.0) for i in range(130)]
    cs.append(Candle(last_ts, 100, 112, 100, 110, 2000.0))
    return cs


class Notes:
    def __init__(self):
        self.msgs = []

    async def __call__(self, uid, text):
        self.msgs.append((uid, text))


def make_user(store, uid=1, amount=100.0, strategy="trend", mode="paper"):
    store.set(uid, consent_ts=1, consent_ver=config.DISCLAIMER_VERSION, amount=amount, strategy=strategy, mode=mode, paused=0, lang="en")


class PaperEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md = FakeMD()
        self.now = time.time()
        self.md.c[(BTC, "1D")] = breakout_series(int(self.now * 1000))
        self.md.px[BTC] = 110.0
        self.notes = Notes()
        make_user(self.store)

    async def test_opens_one_sized_position_and_does_not_repeat(self):
        await engine.tick(self.store, self.notes, self.md, self.now)
        pos = self.store.open_positions(1)
        self.assertEqual(len(pos), 1)
        p = pos[0]
        self.assertEqual((p["inst"], p["side"], p["mode"]), (BTC, "long", "paper"))
        dist = (p["entry"] - p["stop"]) / p["entry"]
        market_risk_scale = engine.regime.classify_market(self.md.c[(BTC, "1D")]).risk_scale
        self.assertLessEqual(risk.trade_risk_amount(p["notional"], p["entry"], p["stop"]),
                             100.0 * risk.RISK_PER_TRADE_PCT * market_risk_scale + 1e-8)
        self.assertLessEqual(p["notional"], 300.0)
        self.assertTrue(any("Position opened" in m for _, m in self.notes.msgs))
        await engine.tick(self.store, self.notes, self.md, self.now + 60)      # same bar: no second entry
        self.assertEqual(len(self.store.open_positions(1)), 1)

    async def test_stop_loss_closes_with_expected_loss(self):
        await engine.tick(self.store, self.notes, self.md, self.now)
        p = self.store.open_positions(1)[0]
        first_full_hour = ((p["opened_ts"] + HOUR - 1) // HOUR) * HOUR
        self.md.c[(BTC, "1H")] = [Candle(first_full_hour, 110, 110, p["stop"] - 1, p["stop"], 10.0)]
        await engine.tick(self.store, self.notes, self.md, self.now + 3600)
        self.assertEqual(self.store.open_positions(1), [])
        closed = self.store.closed_positions(1)[0]
        self.assertAlmostEqual(closed["exit_price"], p["stop"])
        expected_loss = risk.trade_risk_amount(p["notional"], p["entry"], p["stop"])
        self.assertAlmostEqual(closed["pnl"], -expected_loss, places=6)
        self.assertTrue(any("closed" in m for _, m in self.notes.msgs))

    async def test_candle_before_entry_does_not_trigger_stop(self):
        await engine.tick(self.store, self.notes, self.md, self.now)
        p = self.store.open_positions(1)[0]
        before = ((p["opened_ts"]) // HOUR) * HOUR - HOUR                      # an hour that ended before entry
        self.md.c[(BTC, "1H")] = [Candle(before, 110, 110, 1, 5, 10.0)]
        await engine.tick(self.store, self.notes, self.md, self.now + 60)
        self.assertEqual(len(self.store.open_positions(1)), 1)

    async def test_daily_loss_cap_blocks_new_entries(self):
        # day started at equity 100, an earlier closed loss of 6 => equity 94 (> 5% down)
        pid = self.store.add_position(1, strategy="trend", inst="ETH-USDT-SWAP", side="long", mode="paper", notional=50, contracts=None,
                                      entry=100, stop=90, tp=None, reason="x")
        self.store.close_position(pid, 88.0, -6.0, "stop loss")
        today = engine._today(int(self.now * 1000))
        self.store.set(1, day_ts=today, day_start_equity=100.0)
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(self.store.open_positions(1), [])
        self.assertTrue(any("Daily loss limit" in m for _, m in self.notes.msgs))

    async def test_kill_switch_pauses_and_notifies(self):
        pid = self.store.add_position(1, strategy="trend", inst="ETH-USDT-SWAP", side="long", mode="paper", notional=50, contracts=None,
                                      entry=100, stop=90, tp=None, reason="x")
        self.store.close_position(pid, 50.0, -16.0, "stop loss")
        self.store.set(1, peak_equity=100.0)
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(self.store.user(1)["paused"], 1)
        self.assertTrue(any("15%" in m for _, m in self.notes.msgs))
        self.assertEqual(self.store.open_positions(1), [])

    async def test_paper_mode_can_simulate_below_the_exchange_minimum(self):
        make_user(self.store, uid=2, amount=10.0)
        async def inst(_):
            return {"ctVal": 1.0, "minSz": 1.0, "lotSz": 1.0, "tickSz": 0.1}
        self.md.instrument = inst
        await engine.tick(self.store, self.notes, self.md, self.now)
        positions = self.store.open_positions(2)
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0]["mode"], "paper")
        self.assertLess(positions[0]["notional"], 110.0)  # paper sizing is not constrained by live OKX lot minima
        self.assertTrue(any(u == 2 and "Position opened" in m for u, m in self.notes.msgs))

    async def test_paused_user_is_ignored(self):
        self.store.set(1, paused=1)
        n = await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual((n, self.store.open_positions(1)), (0, []))

    async def test_auto_mode_records_decision(self):
        self.store.set(1, strategy="auto")
        await engine.tick(self.store, self.notes, self.md, self.now)
        d = self.store.user(1)["last_decision"]
        self.assertIn("|||", d)
        self.assertEqual(len(self.store.open_positions(1)), 1)                # trend signal enables the trend strategy


class LiveGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md = FakeMD()
        self.now = time.time()
        self.md.c[(BTC, "1D")] = breakout_series(int(self.now * 1000))
        self.md.px[BTC] = 110.0
        self.notes = Notes()
        make_user(self.store, mode="live")
        self.store.set(1, connected=1)
        self._saved = (config.LIVE_ENABLED, set(config.LIVE_ALLOWLIST), engine.okx)

    def tearDown(self):
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST, engine.okx = self._saved[0], self._saved[1], self._saved[2]

    async def test_live_blocked_by_default_falls_back_to_paper(self):
        config.LIVE_ENABLED = False
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(self.store.user(1)["mode"], "paper")
        self.assertTrue(any("Trading is not available" in m for _, m in self.notes.msgs))
        self.assertEqual(self.store.open_positions(1)[0]["mode"], "paper")

    async def test_without_demo_mode_nothing_opens_until_the_user_activates(self):
        with patch.object(config, "DEMO_ENABLED", False):
            self.store.set(1, mode="paper")
            await engine.tick(self.store, self.notes, self.md, self.now)
            await engine.tick(self.store, self.notes, self.md, self.now + 60)
        self.assertEqual(self.store.open_positions(1), [])
        self.assertEqual(sum("Demo mode was removed" in m for _, m in self.notes.msgs), 1)

    def test_removing_demo_mode_closes_only_simulated_positions(self):
        for mode, inst in (("paper", BTC), ("live", "ETH-USDT-SWAP")):
            self.store.add_position(1, strategy="trend", inst=inst, side="long", mode=mode, notional=10.0, contracts=None,
                                    entry=100.0, stop=90.0, tp=None, reason="x")
        self.assertEqual(self.store.retire_demo(), 1)
        self.assertEqual([p["mode"] for p in self.store.open_positions(1)], ["live"])

    async def test_live_order_carries_stop_loss_and_uses_exchange_entry(self):
        calls = []

        class FakeOkx:
            OkxError = Exception
            contracts_for = staticmethod(engine.okx_client.contracts_for)
            def __init__(self): self.open = []
            async def open_positions(self, uid): return list(self.open)
            async def pos_mode(self, uid): return "net_mode"
            async def usdt_balance(self, uid): return {"available": 1000.0, "equity": 1000.0}
            async def set_leverage(self, uid, inst, lev, mode): calls.append(("lev", inst, lev))
            async def place_market(self, uid, inst, side, contracts, stop, tp, tick, mode, cl_ord_id=None):
                calls.append(("place", inst, side, contracts, stop, tp, cl_ord_id))
                self.open = [{"instId": inst, "avgPx": "110.4", "pos": str(contracts),
                              "posSide": "net", "posId": "p1"}]
                return {"ordId": "order-1", "state": "filled"}
            async def order_details(self, uid, inst, *, ord_id=None, cl_ord_id=None):
                return {"ordId": "order-1", "state": "filled", "accFillSz": self.open[0]["pos"]}
            async def close_position(self, uid, inst, mode, side, expected_contracts=None): calls.append(("close", inst))
            async def position_history(self, uid, inst):
                return [{"instId": inst, "posId": "p1", "direction": "long",
                         "cTime": str(int(time.time() * 1000)), "closeAvgPx": "108.0",
                         "realizedPnl": "-1.70", "type": "2"}]

        fake = FakeOkx()
        engine.okx = fake
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST = True, {1}
        original_snapshot = engine.ws_feed.snapshot
        engine.ws_feed.snapshot = lambda inst: {
            "bid": 110.0, "ask": 110.2, "mid": 110.1, "microprice": 110.1,
            "spread_bps": 18.165, "obi": 0.0, "age_s": 0.2, "history_s": 180.0,
            "cvd_1m": 0.0, "cvd_5m": 0.0, "cvd_15m": 0.0,
            "taker_buy_ratio_1m": 0.5, "taker_buy_ratio_5m": 0.5, "taker_buy_ratio_15m": 0.5,
            "trades_1m": 60, "trades_5m": 300, "trades_15m": 900,
            "ofi_1m": 0.0, "ofi_5m": 0.0, "ofi_15m": 0.0,
        }
        size_calls = []
        original_size_trade = engine.risk.size_trade
        def capture_size_trade(*args, **kwargs):
            size_calls.append((args, kwargs))
            return original_size_trade(*args, **kwargs)
        try:
            with patch.object(engine, "schedule_forward_paper", return_value=None):
                with patch.object(engine.risk, "size_trade", side_effect=capture_size_trade):
                    with patch.object(engine.execution_guard, "decision", return_value={
                        "risk_scale": 0.50, "samples": 20, "median_bps": 30.0, "p90_bps": 30.0,
                        "reason": "persistent_severe_adverse_slippage",
                    }):
                        await engine.tick(self.store, self.notes, self.md, self.now)
        finally:
            engine.ws_feed.snapshot = original_snapshot
        place = [c for c in calls if c[0] == "place"]
        self.assertEqual(len(place), 1)
        self.assertEqual(place[0][2], "long")
        self.assertLess(place[0][4], 110.0)                                     # a stop loss is always sent
        self.assertIn(("lev", BTC, 3), calls)
        p = self.store.open_positions(1)[0]
        self.assertEqual((p["mode"], p["entry"]), ("live", 110.4))              # real fill price from the exchange
        fills = self.store.research_snapshots("execution_quality", since_ts=0)
        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0]["payload"]["reference_source"], "top_of_book")
        self.assertAlmostEqual(fills[0]["payload"]["reference_price"], 110.2)
        self.assertAlmostEqual(fills[0]["payload"]["slippage_bps"], (110.4 / 110.2 - 1) * 10_000)
        self.assertGreaterEqual(len(size_calls), 1)
        market_risk_scale = regime.classify_market(self.md.c[(BTC, "1D")]).risk_scale
        max_sleeve_risk_fraction = max(s.risk_per_trade for s in engine.REGISTRY.values())
        # Every live candidate in this tick receives the same 50% execution-quality cap.
        # The minimum-contract allowance is also reduced, so it cannot bypass the overlay.
        for size_args, size_kwargs in size_calls:
            self.assertLessEqual(
                size_args[3],
                max_sleeve_risk_fraction * market_risk_scale * 0.50 + 1e-9,
            )
            self.assertLessEqual(
                size_kwargs.get("min_contract_budget", 0.0),
                100.0 * max_sleeve_risk_fraction * 0.50 + 1e-9,
            )
        # The exchange closes it; the next tick books only OKX's settled realized P&L.
        fake.open = []
        first_full_hour = ((p["opened_ts"] + HOUR - 1) // HOUR) * HOUR
        self.md.c[(BTC, "1H")] = [Candle(first_full_hour, 110, 110, p["stop"] - 1, p["stop"], 1.0)]
        await engine.tick(self.store, self.notes, self.md, self.now + 3600)
        self.assertEqual(self.store.open_positions(1), [])
        self.assertAlmostEqual(self.store.closed_positions(1)[0]["pnl"], -1.70)
        self.assertTrue(any("-1.70" in m for _, m in self.notes.msgs))

    async def test_live_partial_market_fill_cancels_remainder_and_tracks_only_filled_size(self):
        calls = []

        class PartialOkx:
            OkxError = RuntimeError
            contracts_for = staticmethod(engine.okx_client.contracts_for)
            def __init__(self):
                self.open_reads = 0
                self.detail_reads = 0
                self.desired = 0.0
                self.filled = 0.0
                self.exposure = []
            async def open_positions(self, uid):
                self.open_reads += 1
                return [] if self.open_reads == 1 else list(self.exposure)
            async def pos_mode(self, uid): return "net_mode"
            async def usdt_balance(self, uid): return {"available": 1000.0, "equity": 1000.0}
            async def set_leverage(self, uid, inst, lev, mode): pass
            async def place_market(self, uid, inst, side, contracts, stop, tp, tick, mode, cl_ord_id=None):
                self.desired = contracts
                self.filled = contracts * 0.4
                self.exposure = [{"instId": inst, "avgPx": "110.5", "pos": str(self.filled),
                                  "posSide": "net", "posId": "partial-p1"}]
                return {"ordId": "partial-order", "state": "partially_filled"}
            async def order_details(self, uid, inst, *, ord_id=None, cl_ord_id=None):
                self.detail_reads += 1
                state = "partially_filled" if self.detail_reads == 1 else "canceled"
                return {"ordId": "partial-order", "state": state,
                        "accFillSz": str(self.filled), "avgPx": "110.5"}
            async def cancel_order(self, uid, inst, *, ord_id=None, cl_ord_id=None):
                calls.append(("cancel", inst, ord_id or cl_ord_id))
                return {"ordId": ord_id or "partial-order", "state": "canceled"}

        fake = PartialOkx()
        engine.okx = fake
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST = True, {1}
        await engine.tick(self.store, self.notes, self.md, self.now)

        self.assertEqual(calls, [("cancel", BTC, "partial-order")])
        positions = self.store.open_positions(1)
        self.assertEqual(len(positions), 1)
        self.assertAlmostEqual(positions[0]["contracts"], fake.filled)
        self.assertAlmostEqual(positions[0]["notional"], fake.filled * 0.01 * 110.5)
        self.assertFalse(self.store.meta_get("pending_order:1"))
        self.assertFalse(self.store.meta_get("trade_halt:1"))

    async def test_live_order_failure_opens_nothing(self):
        class BadOkx:
            OkxError = RuntimeError
            contracts_for = staticmethod(engine.okx_client.contracts_for)
            async def open_positions(self, uid): return []
            async def pos_mode(self, uid): return "net_mode"
            async def usdt_balance(self, uid): return {"available": 1000.0, "equity": 1000.0}
            async def set_leverage(self, uid, *a): pass
            async def place_market(self, *a, **kw): raise RuntimeError("rejected")
            async def order_details(self, *a, **kw): raise RuntimeError("order lookup unavailable")
        engine.okx = BadOkx()
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST = True, {1}
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(self.store.open_positions(1), [])
        self.assertTrue(any("could not be confirmed" in m for _, m in self.notes.msgs))
        self.assertTrue(self.store.meta_get("trade_halt:1"))

    async def test_live_skips_instrument_the_user_already_holds(self):
        calls = []

        class HasPos:
            OkxError = RuntimeError
            contracts_for = staticmethod(engine.okx_client.contracts_for)
            async def open_positions(self, uid): return [{"instId": BTC, "avgPx": "100", "pos": "1"}]
            async def usdt_balance(self, uid): return {"available": 1000.0, "equity": 1000.0}
            async def pos_mode(self, uid): return "net_mode"
            async def set_leverage(self, *a): calls.append("lev")
            async def place_market(self, *a): calls.append("place")
        engine.okx = HasPos()
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST = True, {1}
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(calls, [])                                             # never changed leverage nor placed an order
        self.assertTrue(any("already hold a position" in m for _, m in self.notes.msgs))

    async def test_live_skips_when_balance_cannot_cover_margin(self):
        calls = []

        class Poor:
            OkxError = RuntimeError
            contracts_for = staticmethod(engine.okx_client.contracts_for)
            async def open_positions(self, uid): return []
            async def usdt_balance(self, uid): return {"available": 0.5, "equity": 0.5}
            async def pos_mode(self, uid): return "net_mode"
            async def set_leverage(self, *a): calls.append("lev")
            async def place_market(self, *a): calls.append("place")
        engine.okx = Poor()
        config.LIVE_ENABLED, config.LIVE_ALLOWLIST = True, {1}
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertEqual(calls, [])
        self.assertTrue(any("does not cover the required margin" in m for _, m in self.notes.msgs))



class ClosedBeforeAdoptionTests(unittest.IsolatedAsyncioTestCase):
    async def _recover(self, history_rows):
        store = Store(Path(tempfile.mkdtemp()) / "closed-before-adoption.sqlite3")
        now_ms = int(time.time() * 1000)
        pending = {
            "cl_ord_id": "client-order-closed-1", "strategy": "trend", "inst": BTC,
            "side": "long", "entry": 100.0, "stop": 95.0, "tp": None,
            "reason": "automated trend signal", "ct_val": 0.01,
            "desired_contracts": 2.0, "ord_id": "exchange-order-closed-1",
            "created_ts": now_ms // 1000, "created_ts_ms": now_ms,
        }
        store.meta_set("pending_order:1", json.dumps(pending))
        store.meta_set("trade_halt:1", f"{BTC}:pending_order_reconciliation")

        class SettledOKX:
            async def order_details(self, uid, inst, cl_ord_id=None):
                return {"ordId": "exchange-order-closed-1", "state": "filled", "accFillSz": "2"}
            async def open_positions(self, uid):
                return []
            async def position_history(self, uid, inst):
                return history_rows

        old_okx = engine.okx
        engine.okx = SettledOKX()
        notes = Notes()
        try:
            result = await engine._recover_pending_entry(store, notes, {"tg_id": 1, "lang": "en"})
        finally:
            engine.okx = old_okx
        return store, notes, result, now_ms

    async def test_filled_position_closed_before_adoption_uses_settled_okx_pnl(self):
        now_ms = int(time.time() * 1000)
        row = {
            "instId": BTC, "posId": "position-closed-1", "direction": "long",
            "cTime": str(now_ms), "uTime": str(now_ms + 30_000),
            "openAvgPx": "100.1", "closeAvgPx": "98.0",
            "openMaxPos": "2", "closeTotalPos": "2", "realizedPnl": "-4.5",
        }
        store, notes, recovered, expected_open = await self._recover([row])
        self.assertTrue(recovered)
        self.assertEqual(store.open_positions(1), [])
        closed = store.closed_positions(1, None)
        self.assertEqual(len(closed), 1)
        self.assertAlmostEqual(closed[0]["pnl"], -4.5)
        self.assertEqual(closed[0]["exchange_pos_id"], "position-closed-1")
        self.assertEqual(closed[0]["opened_ts"], int(row["cTime"]))
        self.assertIsNone(store.meta_get("pending_order:1"))
        self.assertEqual(store.meta_get("trade_halt:1"), "")

    async def test_unrelated_manual_position_fails_strict_settlement_fingerprint(self):
        base_ms = int(time.time() * 1000)
        unrelated = [
            {"instId": BTC, "posId": "manual-price", "direction": "long",
             "cTime": str(base_ms), "uTime": str(base_ms + 10_000),
             "openAvgPx": "102.0", "closeAvgPx": "103.0", "openMaxPos": "2",
             "closeTotalPos": "2", "realizedPnl": "1.0"},
            {"instId": BTC, "posId": "manual-time", "direction": "long",
             "cTime": str(base_ms - 5 * 60_000), "uTime": str(base_ms + 10_000),
             "openAvgPx": "100.1", "closeAvgPx": "101.0", "openMaxPos": "2",
             "closeTotalPos": "2", "realizedPnl": "1.0"},
            {"instId": BTC, "direction": "long",
             "cTime": str(base_ms), "uTime": str(base_ms + 10_000),
             "openAvgPx": "100.1", "closeAvgPx": "101.0", "openMaxPos": "2",
             "closeTotalPos": "2", "realizedPnl": "1.0"},
            {"instId": BTC, "posId": "manual-size", "direction": "long",
             "cTime": str(base_ms), "uTime": str(base_ms + 10_000),
             "openAvgPx": "100.1", "closeAvgPx": "101.0", "openMaxPos": "2.02",
             "closeTotalPos": "2.02", "realizedPnl": "1.0"},
        ]
        for row in unrelated:
            store, _, recovered, _ = await self._recover([row])
            self.assertFalse(recovered)
            self.assertTrue(store.meta_get("pending_order:1"))
            self.assertIn("pending_closed_order_reconciliation", store.meta_get("trade_halt:1"))
            self.assertEqual(store.closed_positions(1, None), [])

    async def test_ambiguous_settled_rows_keep_order_pending_and_block_entries(self):
        now_ms = int(time.time() * 1000)
        rows = [
            {"instId": BTC, "posId": "position-a", "direction": "long",
             "cTime": str(now_ms), "uTime": str(now_ms + 10_000),
             "openAvgPx": "100.1", "closeAvgPx": "98", "openMaxPos": "2",
             "closeTotalPos": "2", "realizedPnl": "-4.5"},
            {"instId": BTC, "posId": "position-b", "direction": "long",
             "cTime": str(now_ms + 1_000), "uTime": str(now_ms + 11_000),
             "openAvgPx": "100.1", "closeAvgPx": "98", "openMaxPos": "2",
             "closeTotalPos": "2", "realizedPnl": "-4.5"},
        ]
        store, _, recovered, _ = await self._recover(rows)
        self.assertFalse(recovered)
        self.assertTrue(store.meta_get("pending_order:1"))
        self.assertIn("pending_closed_order_reconciliation", store.meta_get("trade_halt:1"))
        self.assertEqual(store.closed_positions(1, None), [])


class OwnerEntryPauseTests(unittest.IsolatedAsyncioTestCase):
    async def test_pause_keeps_managing_existing_positions_and_blocks_new_ones(self):
        old_pause = config.NEW_ENTRIES_PAUSED
        try:
            config.NEW_ENTRIES_PAUSED = True
            store = Store(Path(tempfile.mkdtemp()) / "paused.sqlite3")
            md = FakeMD()
            now = time.time()
            md.c[(BTC, "1D")] = breakout_series(int(now * 1000))
            md.px[BTC] = 110.0
            md.px["ETH-USDT-SWAP"] = 101.0
            notes = Notes()
            make_user(store, strategy="trend")
            existing_id = store.add_position(
                1, strategy="trend", inst="ETH-USDT-SWAP", side="long",
                mode="paper", notional=20.0, contracts=None,
                entry=100.0, stop=90.0, tp=None, reason="pre-maintenance",
            )
            await engine.tick(store, notes, md, now)
            positions = store.open_positions(1)
            self.assertEqual([p["id"] for p in positions], [existing_id])
            self.assertTrue(any(u == 1 and "Maintenance pause" in m for u, m in notes.msgs))
        finally:
            config.NEW_ENTRIES_PAUSED = old_pause

    async def test_signal_card_cannot_bypass_maintenance_pause(self):
        old_pause = config.NEW_ENTRIES_PAUSED
        try:
            config.NEW_ENTRIES_PAUSED = True
            store = Store(Path(tempfile.mkdtemp()) / "paused-card.sqlite3")
            make_user(store, strategy="trend")
            md = FakeMD()
            notes = Notes()
            result = await engine.open_from_card(
                store, md, notes, 1, BTC, "long", 100.0, 0.02
            )
            self.assertEqual(result, "paused")
            self.assertEqual(store.open_positions(1), [])
        finally:
            config.NEW_ENTRIES_PAUSED = old_pause



class ForwardResearchSnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def test_market_context_is_persisted_without_a_trading_signal(self):
        store = Store(Path(tempfile.mkdtemp()) / "forward.sqlite3")
        class ResearchMD:
            async def derivatives_context(self, inst):
                return {
                    "instrument": inst, "funding_rate": 0.0001,
                    "open_interest": 1000.0, "oi_change_10m_pct": 0.5,
                    "oi_sample_ts": 1_800_000_000, "spread_pct": 0.0002,
                    "bid_depth_10bps_usdt": 5000.0, "ask_depth_10bps_usdt": 6000.0,
                    "book_imbalance_10bps": -0.09, "book_timestamp": 1_800_000_000_000,
                    "sampled_at": 1_800_000_000,
                }
            async def candles(self, inst, bar="1D", limit=120):
                return []
            async def last_price(self, inst):
                return 100.0
        result = await engine.sample_research_context(store, ResearchMD(), 1_800_000_000_000)
        self.assertGreater(result["market_context"], 0)
        rows = store.research_snapshots("market_context", since_ts=0, limit=1000)
        self.assertGreater(len(rows), 0)
        self.assertIn("ask_depth_10bps_usdt", rows[0]["payload"])
        self.assertTrue(store.meta_get("research_snapshot_last_completed_ms"))

    async def test_one_shot_flush_waits_for_market_and_paper_observers(self):
        import asyncio

        completed = set()
        old_paper, old_market = engine._FORWARD_PAPER_TASK, engine._RESEARCH_SNAPSHOT_TASK

        async def observer(name):
            await asyncio.sleep(0)
            completed.add(name)

        try:
            engine._FORWARD_PAPER_TASK = asyncio.create_task(observer("paper"))
            engine._RESEARCH_SNAPSHOT_TASK = asyncio.create_task(observer("market"))
            await engine.await_forward_paper()
            self.assertEqual(completed, {"paper", "market"})
        finally:
            engine._FORWARD_PAPER_TASK = old_paper
            engine._RESEARCH_SNAPSHOT_TASK = old_market

    async def test_auto_decision_records_sleeve_weights_and_signal_counts(self):
        store = Store(Path(tempfile.mkdtemp()) / "auto-decision.sqlite3")
        decision = regime.choose(breakout_series(1_800_000_000_000), 1, 0, 0, 0)
        sig = engine.Signal("trend", BTC, "long", 100.0, 95.0, None, "test signal", 1_800_000_000_000)
        engine.record_auto_decision(store, decision, {"trend": [sig], "lottery": []}, 1_800_000_000_000)
        rows = store.research_snapshots("auto_decision", since_ts=0)
        self.assertEqual(len(rows), 1)
        self.assertIn("signal_counts", rows[0]["payload"])
        self.assertIn("weights", rows[0]["payload"])

if __name__ == "__main__":
    unittest.main()


class DigestTests(unittest.IsolatedAsyncioTestCase):
    async def test_digest_once_per_day_after_cutoff(self):
        import engine as eng
        from store import Store as St
        st = St(Path(tempfile.mkdtemp()) / "d.sqlite3")
        st.set(5, consent_ts=1, consent_ver="v", lang="en", amount=20.0, strategy="trend", paused=0)
        sent = []
        async def notify(uid, text): sent.append(text)
        users = [st.user(5)]
        morning = 1_800_000_000 - (1_800_000_000 % 86400) + 3 * 3600          # 03:00 UTC: too early
        await eng.send_digests(st, notify, users, morning * 1000)
        self.assertEqual(sent, [])
        evening = (morning + 16 * 3600) * 1000                                  # 19:00 UTC
        await eng.send_digests(st, notify, users, evening)
        await eng.send_digests(st, notify, users, evening + 60_000)            # same day: not again
        self.assertEqual(len(sent), 1)
        self.assertIn("Daily summary", sent[0])


class LivePublicTests(unittest.TestCase):
    def test_live_allowed_matrix(self):
        saved = (config.LIVE_ENABLED, set(config.LIVE_ALLOWLIST), config.LIVE_ALL_USERS)
        try:
            config.LIVE_ENABLED, config.LIVE_ALLOWLIST, config.LIVE_ALL_USERS = False, {1}, True
            self.assertFalse(config.live_allowed(1))                  # master switch off beats everything
            config.LIVE_ENABLED, config.LIVE_ALL_USERS = True, False
            self.assertTrue(config.live_allowed(1)); self.assertFalse(config.live_allowed(2))
            config.LIVE_ALL_USERS = True
            self.assertTrue(config.live_allowed(2))                   # public: every consented user may choose live
        finally:
            config.LIVE_ENABLED, config.LIVE_ALLOWLIST, config.LIVE_ALL_USERS = saved


class ProMomentumEngineTests(unittest.IsolatedAsyncioTestCase):
    """The 4H pro method: signal on a fresh 4H bar, and the BTC daily regime filter blocks trades against it."""
    H4 = 4 * HOUR

    def _series(self, now_ms):
        from strategies import REGISTRY
        s = REGISTRY["momentum4h"]
        last_ts = now_ms - self.H4 - HOUR                  # last 4H bar closed an hour ago
        cs, p = [], 100.0
        for i in range(300):
            if i >= 200:
                p *= 1.012
            cs.append(Candle(0, p / 1.012 if i >= 200 else p, p * 1.004, p / 1.016, p, 1e6))
        for n in range(150, 300):                          # cut at the first bar where the rule switches on
            part = [Candle(last_ts - (n - 1 - k) * self.H4, c.o, c.h, c.l, c.c, c.vq) for k, c in enumerate(cs[:n])]
            if s.signal_from("ETH-USDT-SWAP", part):
                return part
        raise AssertionError("no signal in the synthetic series")

    def _btc(self, now_ms, up):
        base = now_ms - 200 * DAY - HOUR
        return [Candle(base + i * DAY, 100, 101, 99, 100 + (i * 0.5 if up else -i * 0.3), 1e6) for i in range(200)]

    def setUp(self):
        from strategies import REGISTRY
        self.s = REGISTRY["momentum4h"]
        self.s.ADX_MIN = 0.0                               # this test checks the engine plumbing and the BTC filter, not ADX

    def tearDown(self):
        del self.s.ADX_MIN                                 # back to the class value

    async def _run(self, btc_up, promoted=True):
        store, md, notes = Store(Path(tempfile.mkdtemp()) / "t.sqlite3"), FakeMD(), Notes()
        now = time.time()
        cs = self._series(int(now * 1000))
        md.c[("ETH-USDT-SWAP", "4H")] = cs
        md.c[(BTC, "1D")] = self._btc(int(now * 1000), btc_up)
        md.px["ETH-USDT-SWAP"] = cs[-1].c
        make_user(store, strategy="momentum4h")
        with patch.object(engine.strategy_governor, "is_active", return_value=promoted):
            await engine.tick(store, notes, md, now)
        return store.open_positions(1)

    async def test_long_opens_when_btc_regime_is_up(self):
        pos = await self._run(btc_up=True)
        self.assertEqual([(p["inst"], p["side"], p["strategy"]) for p in pos], [("ETH-USDT-SWAP", "long", "momentum4h")])
        p = pos[0]
        market_risk_scale = regime.classify_market(self._btc(int(time.time() * 1000), True)).risk_scale
        self.assertLessEqual(risk.trade_risk_amount(p["notional"], p["entry"], p["stop"]),
                             100.0 * 0.0075 * market_risk_scale + 1e-8)

    async def test_direct_manual_pro_is_blocked_without_historical_promotion(self):
        self.assertEqual(await self._run(btc_up=True, promoted=False), [])

    async def test_long_blocked_when_btc_regime_is_down(self):
        self.assertEqual(await self._run(btc_up=False), [])


class PatientEquityAccountingTests(unittest.IsolatedAsyncioTestCase):
    async def test_patient_realized_and_unrealized_pnl_are_in_the_matching_ledger(self):
        store = Store(Path(tempfile.mkdtemp()) / "patient-equity.sqlite3")
        md = FakeMD()
        make_user(store, uid=31, amount=100.0)
        now_ms = int(time.time() * 1000)
        patient_state = {
            "lots": [{"id": 1, "inst": "BTC-USDT", "status": "selling",
                      "buy_ts": now_ms - HOUR, "buy_px": 100.0,
                      "cost": 10.0, "qty": 0.1, "target": 101.2}],
            "closed": [{"inst": "ETH-USDT", "profit": 2.0,
                        "cost": 10.0, "buy_ts": now_ms - 2 * HOUR,
                        "sell_ts": now_ms}],
            "realized": 2.0, "next_id": 2, "last_buy": {},
        }
        engine.patient.save(store, 31, "paper", patient_state)
        md.px["BTC-USDT"] = 80.0

        equity, realized = await engine._equity(store, md, 31, 100.0, "paper")
        patient_unrealized = engine.patient.unrealized(patient_state, {"BTC-USDT": 80.0})
        self.assertAlmostEqual(realized, 2.0)
        self.assertAlmostEqual(equity, 100.0 + 2.0 + patient_unrealized)

        live_equity, live_realized = await engine._equity(store, md, 31, 100.0, "live")
        self.assertAlmostEqual(live_equity, 100.0)
        self.assertAlmostEqual(live_realized, 0.0)

        today = engine._today(now_ms)
        baseline = engine._ledger_baseline(store, 31, "paper", equity, 100.0, today)
        self.assertAlmostEqual(baseline["day_start_equity"], equity - 2.0)


class PatientEntryRiskGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "patient-risk.sqlite3")
        self.md = FakeMD()
        self.notes = Notes()
        self.now_ms = int(time.time() * 1000)
        make_user(self.store, uid=61, amount=100.0, strategy="patient", mode="paper")
        today = engine._today(self.now_ms)
        self.store.set(61, equity_mode="paper", day_ts=today,
                       day_start_equity=100.0, peak_equity=100.0)
        self.store.meta_set("patient:61:paper", json.dumps({
            "lots": [{"id": 1, "inst": "BTC-USDT", "status": "selling",
                      "buy_ts": self.now_ms - HOUR, "buy_px": 100.0,
                      "cost": 10.0, "qty": 0.1, "target": 101.2}],
            "closed": [], "realized": 0.0, "next_id": 2, "last_buy": {},
        }))
        self.md.px["BTC-USDT"] = 100.0

    def _book_loss(self, pnl):
        pid = self.store.add_position(
            61, strategy="trend", inst=BTC, side="long", mode="paper",
            notional=20.0, contracts=None, entry=100.0, stop=95.0,
            tp=None, reason="prior managed position",
        )
        self.store.close_position(
            pid, 95.0, pnl, "prior settled position", exit_ts_ms=self.now_ms,
        )

    async def test_daily_loss_cap_blocks_new_patient_buys_but_keeps_existing_lots(self):
        self._book_loss(-6.0)
        allowed, reason = await engine._entry_risk_gate(
            self.store, self.md, self.notes, self.store.user(61), "paper", self.now_ms,
        )
        self.assertFalse(allowed)
        self.assertEqual(reason, "daily_cap")
        self.assertEqual(self.store.user(61)["paused"], 0)
        self.assertEqual(len(engine.patient.load(self.store, 61, "paper")["lots"]), 1)
        self.assertTrue(any("Daily loss limit" in message for _, message in self.notes.msgs))

    async def test_peak_drawdown_closes_perps_but_keeps_patient_spot_lots(self):
        self._book_loss(-16.0)
        self.md.px[BTC] = 100.0
        self.store.add_position(
            61, strategy="trend", inst=BTC, side="long", mode="paper",
            notional=20.0, contracts=None, entry=100.0, stop=95.0,
            tp=None, reason="pre-existing perpetual exposure",
        )
        allowed, reason = await engine._entry_risk_gate(
            self.store, self.md, self.notes, self.store.user(61), "paper", self.now_ms,
        )
        self.assertFalse(allowed)
        self.assertEqual(reason, "kill_switch")
        self.assertEqual(self.store.user(61)["paused"], 1)
        self.assertEqual(self.store.open_positions(61), [])
        self.assertEqual(len(engine.patient.load(self.store, 61, "paper")["lots"]), 1)
        self.assertTrue(any("15%" in message for _, message in self.notes.msgs))


class LostLoginTests(unittest.IsolatedAsyncioTestCase):
    """A user whose stored OKX login can no longer be read is told once, not failed silently every tick."""
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.md = FakeMD()
        self.now = time.time()
        self.md.c[(BTC, "1D")] = breakout_series(int(self.now * 1000))
        self.md.px[BTC] = 110.0
        self.notes = Notes()
        make_user(self.store, uid=7)
        pass
        self._orig = engine.process_user

        async def boom(*a, **k):
            raise engine.okx_client.OkxError("Error: Encryption/decryption failed: Decryption failed Error: No credentials found.")
        engine.process_user = boom

    def tearDown(self):
        engine.process_user = self._orig
        pass

    async def test_lost_login_is_announced_once(self):
        await engine.tick(self.store, self.notes, self.md, self.now)
        await engine.tick(self.store, self.notes, self.md, self.now)
        relink = [m for u, m in self.notes.msgs if u == 7 and "relink" in m.lower()]
        self.assertEqual(len(relink), 1)

    async def test_other_errors_send_nothing(self):
        async def other(*a, **k):
            raise engine.okx_client.OkxError("timeout")
        engine.process_user = other
        await engine.tick(self.store, self.notes, self.md, self.now)
        self.assertFalse([m for u, m in self.notes.msgs if u == 7 and "relink" in m.lower()])


class PendingOrderRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "pending.sqlite3")
        self.notes = Notes()
        self.pending = {
            "cl_ord_id": "client-order-1", "ord_id": "exchange-order-1",
            "strategy": "trend", "inst": BTC, "side": "long",
            "entry": 100.0, "stop": 95.0, "tp": None,
            "reason": "recovered test", "ct_val": 0.01,
            "desired_contracts": 1.0, "created_ts": int(time.time()),
        }
        self.store.meta_set("pending_order:1", __import__("json").dumps(self.pending))
        self.store.meta_set("trade_halt:1", "BTC pending")

    async def test_active_partial_fill_remains_pending_and_halted(self):
        class Fake:
            def __init__(self): self.detail_reads = 0; self.cancel_calls = 0
            async def order_details(self, *a, **k):
                self.detail_reads += 1
                return {"state": "partially_filled", "accFillSz": "0.4", "ordId": "exchange-order-1"}
            async def cancel_order(self, *a, **k): self.cancel_calls += 1
            async def open_positions(self, uid):
                raise AssertionError("active partial order must not be finalized")
        fake = Fake()
        old = engine.okx
        try:
            engine.okx = fake
            self.assertFalse(await engine._recover_pending_entry(
                self.store, self.notes, {"tg_id": 1, "lang": "en"}
            ))
        finally:
            engine.okx = old
        self.assertEqual((fake.detail_reads, fake.cancel_calls), (2, 1))
        self.assertTrue(self.store.meta_get("pending_order:1"))
        self.assertTrue(self.store.meta_get("trade_halt:1"))
        self.assertEqual(self.store.open_positions(1), [])

    async def test_canceled_partial_fill_recovers_only_matching_exposure(self):
        class Fake:
            async def order_details(self, *a, **k):
                return {"state": "canceled", "accFillSz": "0.4", "ordId": "exchange-order-1"}
            async def open_positions(self, uid):
                return [{"instId": BTC, "posSide": "net", "pos": "0.4",
                         "avgPx": "101.0", "posId": "position-1"}]
        old = engine.okx
        try:
            engine.okx = Fake()
            self.assertTrue(await engine._recover_pending_entry(
                self.store, self.notes, {"tg_id": 1, "lang": "en"}
            ))
        finally:
            engine.okx = old
        positions = self.store.open_positions(1)
        self.assertEqual(len(positions), 1)
        self.assertAlmostEqual(positions[0]["contracts"], 0.4)
        self.assertEqual(positions[0]["exchange_pos_id"], "position-1")
        self.assertFalse(self.store.meta_get("pending_order:1"))

    async def test_partial_fill_mismatch_stays_pending_for_manual_reconciliation(self):
        class Fake:
            async def order_details(self, *a, **k):
                return {"state": "canceled", "accFillSz": "0.4", "ordId": "exchange-order-1"}
            async def open_positions(self, uid):
                return [{"instId": BTC, "posSide": "net", "pos": "0.5",
                         "avgPx": "101.0", "posId": "position-1"}]
        old = engine.okx
        try:
            engine.okx = Fake()
            self.assertFalse(await engine._recover_pending_entry(
                self.store, self.notes, {"tg_id": 1, "lang": "en"}
            ))
        finally:
            engine.okx = old
        self.assertTrue(self.store.meta_get("pending_order:1"))
        self.assertIn("pending_position_size_mismatch", self.store.meta_get("trade_halt:1"))
        self.assertEqual(self.store.open_positions(1), [])

class ExchangeHistoryMatchingTests(unittest.TestCase):
    def setUp(self):
        self.opened = 1_800_000_000_000
        self.pos = {"inst": BTC, "side": "long", "opened_ts": self.opened,
                    "exchange_pos_id": "pos-expected"}

    def _row(self, pos_id, offset=0, pnl="-1.25"):
        return {"instId": BTC, "posId": pos_id, "direction": "long",
                "cTime": str(self.opened + offset), "closeAvgPx": "105.0",
                "realizedPnl": pnl}

    def test_persisted_position_id_requires_exact_history_identity(self):
        self.assertIsNone(engine._history_row_for_position([self._row("")], self.pos))
        self.assertIsNone(engine._history_row_for_position([self._row("other")], self.pos))
        row = engine._history_row_for_position([self._row("pos-expected")], self.pos)
        self.assertEqual(row["_bot_realized_pnl"], -1.25)

    def test_legacy_timestamp_fallback_requires_one_candidate(self):
        legacy = {**self.pos, "exchange_pos_id": None}
        one = engine._history_row_for_position([self._row("old-1")], legacy)
        self.assertEqual(one["_bot_realized_pnl"], -1.25)
        self.assertIsNone(engine._history_row_for_position(
            [self._row("old-1", 1), self._row("old-2", 2)], legacy
        ))

    def test_duplicate_rows_for_exact_position_id_are_not_guessed(self):
        rows = [self._row("pos-expected", 0), self._row("pos-expected", 1, "-2.0")]
        self.assertIsNone(engine._history_row_for_position(rows, self.pos))

class PausedReconnectNoticeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "paused-reconnect.sqlite3")
        self.notes = Notes()
        make_user(self.store, uid=77, mode="live")
        self.store.set(77, paused=1, connected=1)
        pass
        self._old_okx = engine.okx

    def tearDown(self):
        engine.okx = self._old_okx
        pass

    async def test_paused_live_card_position_notifies_on_lost_okx_login(self):
        self.store.add_position(
            77, strategy="trend", inst=BTC, side="long", mode="live",
            notional=20.0, contracts=0.2, entry=100.0, stop=95.0,
            tp=None, reason="paused-card-position",
        )

        class LostCredentials:
            async def open_positions(self, uid):
                raise engine.okx_client.OkxError("No credentials found")

        engine.okx = LostCredentials()
        await engine.manage_card_trades(self.store, FakeMD(), self.notes, set())
        await engine.manage_card_trades(self.store, FakeMD(), self.notes, set())
        relink = [m for uid, m in self.notes.msgs if uid == 77 and "relink" in m.lower()]
        self.assertEqual(len(relink), 1)

    async def test_paused_pending_only_order_notifies_on_lost_okx_login(self):
        import json
        pending = {
            "cl_ord_id": "paused-client-order", "ord_id": None,
            "strategy": "trend", "inst": BTC, "side": "long",
            "entry": 100.0, "stop": 95.0, "tp": None,
            "reason": "paused-pending-order", "ct_val": 0.01,
            "desired_contracts": 1.0, "created_ts": int(time.time()),
        }
        self.store.meta_set("pending_order:77", json.dumps(pending))
        self.store.meta_set("trade_halt:77", "BTC pending")

        class LostCredentials:
            async def order_details(self, *a, **k):
                raise engine.okx_client.OkxError("Decryption failed: No credentials found")

        engine.okx = LostCredentials()
        await engine.manage_card_trades(self.store, FakeMD(), self.notes, set())
        relink = [m for uid, m in self.notes.msgs if uid == 77 and "relink" in m.lower()]
        self.assertEqual(len(relink), 1)