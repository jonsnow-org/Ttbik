import os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, engine, funding_arb as F, okx_client, quant, regime
from backtest import research_funding as RF
from store import Store

DAY, H8 = 86_400_000, 8 * 3_600_000
NOW = 1_800_000_000_000 // H8 * H8
SWAP, SPOT = "BTC-USDT-SWAP", "BTC-USDT"
INFO = {"ct_val": 0.01, "lot_sz": 0.01, "min_sz": 0.01, "spot_lot": 0.00000001, "spot_min": 0.00001}
ON = {**quant.OFF, "funding_arb": True, "funding_arb_live": False}


def rates(annual, days=20, now=NOW):
    r = annual / (365 * 3)
    return [(now - i * H8, r) for i in range(days * 3, -1, -1)]


def book(px, size=10_000):
    return {"bids": [[str(px * 0.9999), str(size)]], "asks": [[str(px * 1.0001), str(size)]]}


class MD:
    def __init__(self, annual=0.30):
        self.px = {SPOT: 100.0, SWAP: 100.1}
        self.hist = {SWAP: rates(annual)}
        self.predicted = 0.0001

    async def last_price(self, inst):
        return self.px[inst]

    async def funding_history(self, inst):
        return self.hist[inst]

    async def predicted_funding(self, inst):
        return self.predicted

    async def instrument(self, inst):
        return {"ctVal": 0.01, "minSz": 0.01, "lotSz": 0.01, "tickSz": 0.1}

    async def spot_instrument(self, inst):
        return {"lotSz": 1e-8, "minSz": 0.00001, "tickSz": 0.1}

    async def book(self, inst):
        return book(self.px[inst])


class Notes:
    def __init__(self):
        self.msgs = []

    async def __call__(self, uid, text):
        self.msgs.append(text)


class FakeOKX:
    """In-memory account: market orders fill instantly unless a failure is injected."""
    OkxError = okx_client.OkxError

    def __init__(self, acct="2"):
        self.acct, self.coins, self.short, self.orders, self.sent = acct, {"BTC": 0.0}, 0.0, {}, []
        self.fail: dict = {}                       # (kind, side) -> "reject" | "partial" | "unknown"

    async def account_config(self, uid):
        return {"acctLv": self.acct}

    async def open_positions(self, uid):
        return [{"instId": SWAP, "pos": str(-self.short), "mgnRatio": "150"}] if self.short > 1e-9 else []

    async def usdt_balance(self, uid):
        return {"available": 1000.0, "equity": 1000.0}

    async def pos_mode(self, uid):
        return "net_mode"

    async def set_leverage(self, *a):
        self.lever = a[2]

    async def coin_available(self, uid, coin):
        return self.coins.get(coin, 0.0)

    def _order(self, kind, side, qty, cid):
        self.sent.append((kind, side, qty))
        mode = self.fail.get((kind, side))
        filled = 0.0 if mode == "reject" else qty * (0.5 if mode == "partial" else 1.0)
        row = {"state": "canceled" if mode in ("reject", "partial") else "filled", "accFillSz": str(filled),
               "avgPx": "100" if kind == "spot" else "100.1", "fee": "0", "feeCcy": "USDT"}
        if kind == "spot":
            fee = filled * 0.001 if side == "buy" else 0.0
            self.coins["BTC"] += (filled - fee) if side == "buy" else -filled
            if side == "buy":
                row.update(fee=str(-fee), feeCcy="BTC")
        else:
            self.short += filled if side == "sell" else -filled
        self.orders[cid] = None if mode == "unknown" else row

    async def spot_market(self, uid, inst, side, qty, cid):
        self._order("spot", side, qty, cid)

    async def swap_hedge_order(self, uid, inst, side, contracts, mode, cid, reduce_only=False):
        self._order("swap", side, contracts, cid)

    async def _details(self, cid):
        if cid not in self.orders:
            raise okx_client.OkxError("51603 Order does not exist")
        if self.orders[cid] is None:
            raise okx_client.OkxError("timeout")
        return self.orders[cid]

    async def spot_order_details(self, uid, inst, *, cl_ord_id):
        return await self._details(cl_ord_id)

    async def order_details(self, uid, inst, *, cl_ord_id):
        return await self._details(cl_ord_id)


def new_store(amount=500.0, mode="paper", strategy="auto"):
    store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
    store.set(1, consent_ts=1, consent_ver=config.DISCLAIMER_VERSION, amount=amount, strategy=strategy, mode=mode,
              paused=0, lang="en", connected=1)
    return store


def candidate(annual=0.3):
    return F.Candidate("BTC", annual, 0.001, 100.0, 100.1, dict(INFO))


def sized(capital=100.0):
    return F.delta_match(capital, 100.0, 100.1, 0.01, 0.01, 0.01, 1e-8, 0.00001, 0.001)


class SizingTests(unittest.TestCase):
    def test_legs_match_after_the_coin_fee_and_split_capital_in_half(self):
        s = sized(100.0)
        self.assertAlmostEqual(s.swap_base_qty, s.contracts * 0.01)
        self.assertAlmostEqual(s.spot_net_qty, s.spot_order_qty * 0.999)
        self.assertLessEqual(s.mismatch, 1e-4)
        self.assertLessEqual(s.spot_order_qty * 100.0, 50.0)
        self.assertLessEqual(s.swap_base_qty * 100.1, 50.0)
        self.assertGreater(s.swap_base_qty * 100.1, 48.0)

    def test_respects_contract_lot_and_minimum(self):
        self.assertIsNone(F.delta_match(10.0, 60_000, 60_000, 0.01, 1, 1, 1e-8, 1e-5, 0.001))    # one contract > leg
        s = F.delta_match(2000.0, 100.0, 100.0, 1.0, 1.0, 1.0, 0.001, 0.001, 0.001)
        self.assertEqual(s.contracts, int(s.contracts))
        self.assertGreaterEqual(s.spot_net_qty, s.swap_base_qty - 1e-9)

    def test_coarse_spot_lot_that_cannot_be_matched_is_refused(self):
        self.assertIsNone(F.delta_match(100.0, 100.0, 100.0, 0.01, 0.01, 0.01, 1.0, 1.0, 0.001))

    def test_pair_count_uses_minimum_pair_capital(self):
        self.assertEqual([F.pair_count(x) for x in (0, 19, 20, 50, 500)], [0, 0, 1, 2, 3])


class EconomicsTests(unittest.TestCase):
    def test_annualisation_is_cadence_independent_and_needs_coverage(self):
        self.assertAlmostEqual(F.trailing_annual(rates(0.20), NOW, 7), 0.20, places=6)
        four_hourly = [(NOW - i * 4 * 3_600_000, 0.20 / (365 * 6)) for i in range(100, -1, -1)]
        self.assertAlmostEqual(F.trailing_annual(four_hourly, NOW, 7), 0.20, places=6)
        self.assertIsNone(F.trailing_annual(rates(0.2, days=3), NOW, 14))
        self.assertIsNone(F.trailing_annual(rates(0.2, now=NOW - 3 * DAY), NOW, 7))      # stale

    def test_breakeven_and_entry_rule(self):
        self.assertAlmostEqual(F.roundtrip_cost(), 0.0038)
        self.assertAlmostEqual(F.breakeven_days(0.0038 * 365), 1.0)
        self.assertIsNone(F.entry_yield(rates(0.08), NOW))                  # pays back in 17 days > 14
        self.assertAlmostEqual(F.entry_yield(rates(0.15), NOW), 0.15, places=6)
        self.assertIsNone(F.entry_yield(rates(0.15), NOW, predicted_rate=-0.0001))

    def test_one_negative_print_never_exits_but_a_negative_week_does(self):
        hist = rates(0.2)
        hist[-1] = (NOW, -0.001 / 10)
        self.assertIsNone(F.exit_reason(hist, NOW, NOW - 10 * DAY, 0.0, 0.0))
        self.assertEqual(F.exit_reason(rates(-0.1), NOW, NOW - 10 * DAY, 0.0, 0.0), "funding_negative")
        self.assertIsNone(F.exit_reason(rates(-0.1), NOW, NOW - DAY, 0.0, 0.0))             # minimum hold

    def test_margin_and_basis_guards(self):
        self.assertEqual(F.exit_reason([], NOW, NOW, 0.41, 0.0), "margin_guard")
        self.assertEqual(F.exit_reason([], NOW, NOW, 0.0, -0.03), "basis")

    def test_liquidity_needs_tight_spread_and_depth(self):
        self.assertTrue(F.liquidity_ok(book(100.0), 50.0))
        self.assertFalse(F.liquidity_ok(book(100.0, size=0.1), 50.0))
        self.assertFalse(F.liquidity_ok({"bids": [["99", "1000"]], "asks": [["101", "1000"]]}, 50.0))
        self.assertFalse(F.liquidity_ok({}, 50.0))


class LiveLegTests(unittest.IsolatedAsyncioTestCase):
    async def _open(self, okx):
        store = new_store(mode="live")
        return store, await F.open_live(store, okx, 1, candidate(), sized(), NOW)

    async def test_both_legs_confirmed(self):
        okx = FakeOKX()
        store, pair_id = await self._open(okx)
        pair = store.arb_get(pair_id)
        self.assertEqual(pair["status"], "open")
        self.assertAlmostEqual(pair["spot_qty"], pair["base_qty"], delta=pair["base_qty"] * 0.01)
        self.assertEqual([x[:2] for x in okx.sent], [("spot", "buy"), ("swap", "sell")])
        self.assertEqual(okx.lever, 1)
        self.assertFalse(store.meta_get("trade_halt:1"))

    async def test_rejected_short_sells_the_coin_back(self):
        okx = FakeOKX()
        okx.fail[("swap", "sell")] = "reject"
        store, pair_id = await self._open(okx)
        self.assertIsNone(pair_id)
        self.assertEqual([x[:2] for x in okx.sent], [("spot", "buy"), ("swap", "sell"), ("spot", "sell")])
        self.assertLess(okx.coins["BTC"], 1e-6)
        self.assertEqual(store.arb_pairs(1), [])
        self.assertFalse(store.meta_get("trade_halt:1"))

    async def test_partial_short_is_covered_and_coin_sold(self):
        okx = FakeOKX()
        okx.fail[("swap", "sell")] = "partial"
        store, pair_id = await self._open(okx)
        self.assertIsNone(pair_id)
        self.assertAlmostEqual(okx.short, 0.0)
        self.assertLess(okx.coins["BTC"], 1e-6)

    async def test_failed_unwind_halts_trading(self):
        okx = FakeOKX()
        okx.fail[("swap", "sell")] = "reject"
        okx.fail[("spot", "sell")] = "reject"
        store, pair_id = await self._open(okx)
        self.assertIsNone(pair_id)
        self.assertEqual(store.arb_pairs(1)[0]["status"], "broken")
        self.assertTrue(store.meta_get("trade_halt:1").startswith("funding_arb:"))
        engine._refresh_trade_halt(store, 1)                       # directional reconciliation must not clear it
        self.assertTrue(store.meta_get("trade_halt:1"))

    async def test_unknown_short_outcome_sells_coin_only_when_no_short_exists_and_stays_halted(self):
        okx = FakeOKX()
        okx.fail[("swap", "sell")] = "unknown"
        store, _ = await self._open(okx)                           # the short actually filled: keep the coin
        self.assertEqual(store.arb_pairs(1)[0]["status"], "broken")
        self.assertGreater(okx.coins["BTC"], 0)
        self.assertTrue(store.meta_get("trade_halt:1"))

    async def test_retry_after_an_unknown_sell_never_sells_the_users_own_coins(self):
        okx, md = FakeOKX(), MD()
        store, pair_id = await self._open(okx)
        okx.fail[("spot", "sell")] = "unknown"                       # filled on the exchange, answer lost
        self.assertFalse(await F.close_live(store, okx, md, 1, store.arb_get(pair_id), "test", NOW + DAY))
        self.assertEqual(store.arb_get(pair_id)["status"], "broken")
        okx.coins["BTC"] += 5.0                                       # the user's own purchase afterwards
        sent = len(okx.sent)
        self.assertFalse(await F.close_live(store, okx, md, 1, store.arb_get(pair_id), "retry", NOW + 2 * DAY))
        self.assertEqual(len(okx.sent), sent)                         # still unknown: nothing more is sold
        cid = store.arb_get(pair_id)["sell_id"]
        okx.orders[cid] = {"state": "filled", "accFillSz": str(okx.sent[-1][2]), "avgPx": "100", "fee": "0", "feeCcy": "USDT"}
        self.assertTrue(await F.close_live(store, okx, md, 1, store.arb_get(pair_id), "retry", NOW + 3 * DAY))
        self.assertAlmostEqual(okx.coins["BTC"], 5.0, places=5)

    async def test_existing_coin_holding_blocks_the_pair(self):
        okx = FakeOKX()
        okx.coins["BTC"] = 1.0
        store, pair_id = await self._open(okx)
        self.assertEqual((pair_id, okx.sent), (None, []))

    async def test_spot_mode_account_sends_nothing(self):
        okx = FakeOKX(acct="1")
        store, pair_id = await self._open(okx)
        self.assertIsNone(pair_id)
        self.assertEqual(okx.sent, [])

    async def test_paired_close_and_health(self):
        okx, md = FakeOKX(), MD()
        store, pair_id = await self._open(okx)
        pair = store.arb_get(pair_id)
        self.assertIsNone(await F.live_health(okx, 1, pair))
        self.assertTrue(await F.close_live(store, okx, md, 1, pair, "test", NOW + DAY))
        self.assertEqual(store.arb_get(pair_id)["status"], "closed")
        self.assertAlmostEqual(okx.short, 0.0)
        self.assertLess(okx.coins["BTC"], 1e-6)

    async def test_liquidated_short_is_detected_and_coin_sold(self):
        okx, md = FakeOKX(), MD()
        store, pair_id = await self._open(okx)
        okx.short = 0.0
        pair = store.arb_get(pair_id)
        self.assertEqual(await F.live_health(okx, 1, pair), "short_leg_gone")
        self.assertTrue(await F.close_live(store, okx, md, 1, pair, "short_leg_gone", NOW + DAY))
        self.assertLess(okx.coins["BTC"], 1e-6)

    async def test_interrupted_opening_is_flattened(self):
        okx = FakeOKX()
        store = new_store(mode="live")
        pair_id = store.arb_create(1, mode="live", inst=SWAP, spot_inst=SPOT, contracts=1, ct_val=0.01, now_ms=NOW)
        okx._order("spot", "buy", 0.5, F.client_id(pair_id, 1, "b"))        # crashed before the short was sent
        await F.recover_opening(store, okx, 1, store.arb_get(pair_id), NOW + DAY)
        self.assertEqual(store.arb_get(pair_id)["status"], "closed")
        self.assertLess(okx.coins["BTC"], 1e-6)


class EngineSleeveTests(unittest.IsolatedAsyncioTestCase):
    def decision(self, state="sideways"):
        return SimpleNamespace(strategies=["funding_arb"], market_state=state, funding_candidates=[candidate()])

    async def test_paper_entry_accrual_exit_and_ledger(self):
        store, md, notes = new_store(), MD(), Notes()
        with mock.patch.object(quant, "load_policy", return_value=ON), mock.patch.object(F, "now_ms", return_value=NOW):
            await engine.funding_entries(store, md, notes, store.user(1), self.decision(), live=False)
        (pair,) = store.arb_pairs(1)
        self.assertEqual((pair["mode"], pair["status"]), ("paper", "open"))
        md.hist[SWAP] = rates(0.30, now=NOW + H8)
        with mock.patch.object(F, "now_ms", return_value=NOW + H8):
            await engine.manage_funding(store, md, notes, store.user(1))
        self.assertGreater(store.arb_get(pair["id"])["funding"], 0)
        equity, _ = await engine._equity(store, md, 1, 500.0, "paper")
        self.assertLess(equity, 500.0)                                   # entry costs show immediately
        self.assertEqual((await engine._equity(store, md, 1, 500.0, "live"))[0], 500.0)
        self.assertEqual([u["tg_id"] for u in store.users_with_open_positions()], [1])
        closed, failed = await engine.close_all_arb(store, md, notes, store.user(1), "panic")
        self.assertEqual((closed, failed, store.arb_pairs(1)), (1, 0, []))
        self.assertLess(store.arb_closed(1, "paper")[0]["pnl"], 0)

    async def test_live_user_gets_nothing_while_the_live_gate_is_off(self):
        store, okx = new_store(mode="live"), FakeOKX()
        with mock.patch.object(quant, "load_policy", return_value=ON), mock.patch.object(engine, "okx", okx):
            await engine.funding_entries(store, MD(), Notes(), store.user(1), self.decision(), live=True)
        self.assertEqual((okx.sent, store.arb_pairs(1)), ([], []))
        self.assertFalse(quant.load_policy()["funding_arb_live"])

    async def test_directional_signal_takes_the_instrument_back(self):
        store, md = new_store(), MD()
        with mock.patch.object(quant, "load_policy", return_value=ON):
            await engine.funding_entries(store, md, Notes(), store.user(1), self.decision(), live=False)
        self.assertTrue(await engine._yield_instrument(store, md, Notes(), store.user(1), SWAP, False))
        self.assertEqual(store.arb_pairs(1), [])

    async def test_capital_returns_to_directional_sleeves(self):
        store, md, notes = new_store(), MD(), Notes()
        with mock.patch.object(quant, "load_policy", return_value=ON):
            await engine.funding_entries(store, md, notes, store.user(1), self.decision(), live=False)
            store.add_position(1, strategy="trend", inst="ETH-USDT-SWAP", side="long", mode="paper", notional=420.0,
                               contracts=None, entry=10, stop=9, tp=None, reason="t")
            await engine.funding_entries(store, md, notes, store.user(1), self.decision("uptrend"), live=False)
        self.assertEqual(store.arb_pairs(1), [])

    async def test_scan_ranks_eligible_coins_and_skips_unreadable_ones(self):
        md = MD()
        found = await F.scan(md, NOW, coins=("BTC", "NOPE"))
        self.assertEqual([c.coin for c in found], ["BTC"])
        self.assertIsNotNone(await F.size_for(md, found[0], 100.0))


class AllocatorTests(unittest.TestCase):
    def test_funding_takes_only_idle_capital_and_keeps_the_cash_buffer(self):
        self.assertEqual(regime.allocate(["trend", "funding_arb"], "sideways"), {"trend": 0.5, "funding_arb": 0.3})
        self.assertEqual(regime.allocate(["funding_arb"], "sideways"), {"funding_arb": 0.5})
        self.assertEqual(regime.allocate(["funding_arb"], "uptrend"), {"funding_arb": 0.3})
        full = regime.allocate(["trend", "copy", "funding_arb"], "sideways")
        self.assertEqual(full, regime.allocate(["trend", "copy"]))
        self.assertEqual(regime.allocate(["funding_arb"], "unknown"), {})
        self.assertEqual(regime.funding_weight("sideways", 0.9), 0.0)

    def test_choose_adds_the_sleeve_only_above_the_threshold(self):
        state = regime.MarketState("sideways", 10.0, 1, True, 0.02, 0.0, 0.5, 50.0)
        with mock.patch.object(regime, "classify_market", return_value=state):
            self.assertIn("funding_arb", regime.choose([], 0, 0, funding_yield=0.2).strategies)
            self.assertNotIn("funding_arb", regime.choose([], 0, 0, funding_yield=0.01).strategies)
            self.assertNotIn("funding_arb", regime.choose([], 0, 0).strategies)


class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_spot_and_hedge_arguments(self):
        spot = okx_client.build_spot_args(SPOT, "buy", 0.001, "abc")
        self.assertEqual(spot[spot.index("--tgtCcy") + 1], "base_ccy")        # else a market buy is read as USDT
        self.assertEqual(spot[spot.index("--tdMode") + 1], "cash")
        cover = okx_client.build_hedge_args(SWAP, "buy", 2, "net_mode", "abc", reduce_only=True)
        self.assertIn("--reduceOnly", cover)
        self.assertNotIn("--slTriggerPx", cover)
        hedged = okx_client.build_hedge_args(SWAP, "sell", 2, "long_short_mode", "abc")
        self.assertEqual(hedged[hedged.index("--posSide") + 1], "short")
        self.assertLessEqual(len(F.client_id(10**9, 10**12, "c999999")), 32)
        for command in (("spot", "cancel"), ("account", "transfer")):
            with self.assertRaisesRegex(okx_client.OkxError, "command_not_allowed"):
                await okx_client.run_okx(1, *command)


class BacktestTests(unittest.TestCase):
    def data(self, annual):
        bar = 4 * 3_600_000
        rows = [[NOW + i * bar, 100.0, 100.0, 100.0, 100.0, 1.0] for i in range(6 * 60)]
        funding = {NOW - 30 * DAY + i * H8: annual / (365 * 3) for i in range(3 * 90)}
        return RF.prepare({"BTC": {"spot": rows, "swap": rows, "funding": funding}})

    def test_flat_prices_earn_funding_minus_four_fills(self):
        res = RF.simulate(self.data(0.20), F.PARAMS, NOW, NOW + 60 * DAY)
        (trade,) = res["trades"]
        self.assertGreater(res["funding"], res["fees"])
        self.assertAlmostEqual(res["pnl"][-1][1], trade["pnl"])
        leg = RF.ALLOC / F.PARAMS.max_pairs / 2 * 0.995
        self.assertAlmostEqual(res["funding"], leg * 0.20 / 365 * 60, delta=leg * 0.20 / 365 * 2)

    def test_low_funding_never_enters(self):
        self.assertEqual(RF.simulate(self.data(0.05), F.PARAMS, NOW, NOW + 60 * DAY)["trades"], [])


if __name__ == "__main__":
    unittest.main()
