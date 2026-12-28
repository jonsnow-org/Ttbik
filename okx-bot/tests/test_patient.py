import asyncio, json, os, tempfile, unittest
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "x")
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import patient
import okx_client as okx
from store import Store
from marketdata import Candle

H = 3_600_000
NOW = 1_800_000_000_000


class FakeMD:
    def __init__(self, price=100.0, closes=None, highs=None, end=NOW):
        self.end = end
        self.price = price
        self.closes = closes or [100.0] * 30
        self.highs = highs
    async def last_price(self, inst): return self.price
    async def candles(self, inst, bar="1H", limit=30):
        out = []
        for i, c in enumerate(self.closes):
            h = (self.highs[i] if self.highs else c)
            out.append(Candle(self.end - (len(self.closes) - i) * H, c, h, c, c, 1.0))
        return out
    async def spot_instrument(self, inst):
        return {"minSz": 0.0001, "lotSz": 0.000001, "tickSz": 0.01, "base": inst.split("-")[0]}


class Pure(unittest.TestCase):
    def test_target_is_above_buy_and_rounded_up(self):
        self.assertGreater(patient.target_price(100.0, 0.01), 104.0 - 1e-9)
        self.assertEqual(patient.target_price(100.0, 0.5), 104.0)       # +4 % target
        self.assertEqual(patient.target_price(101.0, 0.5), 105.5)       # 105.04 rounded UP to the tick

    def test_net_qty_takes_coin_fee_and_rounds_down(self):
        self.assertAlmostEqual(patient.net_base_qty(0.01, -0.00001, "BTC", "BTC", 0.00000001), 0.00999, places=8)
        self.assertEqual(patient.net_base_qty(10.0, -0.01, "USDT", "SOL", 0.000001), 10.0)   # fee in another coin: qty untouched

    def test_lot_size_has_a_floor(self):
        self.assertEqual(patient.lot_size(20), 5.0)
        self.assertEqual(patient.lot_size(100), 12.0)

    def _st(self, lots=(), last_buy=None):
        return {"lots": list(lots), "closed": [], "realized": 0.0, "next_id": 1, "last_buy": last_buy or {}}

    def test_entry_rules(self):
        closes = [100.0] * 24
        ok, why = patient.should_buy("BTC-USDT", 98.0, closes, self._st(), 100.0, NOW, 0.0)
        self.assertTrue(ok, why)
        self.assertEqual(patient.should_buy("BTC-USDT", 99.5, closes, self._st(), 100.0, NOW, 0.0)[1], "no_dip")
        self.assertEqual(patient.should_buy("BTC-USDT", 98.0, closes, self._st(), 100.0, NOW, -11.0)[1], "brake")
        self.assertEqual(patient.should_buy("BTC-USDT", 98.0, closes, self._st(last_buy={"BTC-USDT": NOW - H}), 100.0, NOW, 0)[1], "cooldown")
        self.assertEqual(patient.should_buy("BTC-USDT", 98.0, closes[:10], self._st(), 100.0, NOW, 0)[1], "no_data")

    def test_second_lot_needs_a_lower_price_and_the_cap_holds(self):
        closes = [100.0] * 24
        lot = {"inst": "BTC-USDT", "buy_px": 98.0, "cost": 12.0}
        self.assertEqual(patient.should_buy("BTC-USDT", 97.5, closes, self._st([lot]), 100.0, NOW, 0)[1], "add_step")
        self.assertTrue(patient.should_buy("BTC-USDT", 94.0, closes, self._st([lot]), 100.0, NOW, 0)[0])
        many = [{"inst": f"X{i}", "buy_px": 1.0, "cost": 12.0} for i in range(4)]    # 48 of 100 already invested
        self.assertEqual(patient.should_buy("BTC-USDT", 90.0, closes, self._st(many), 100.0, NOW, 0)[1], "cap")

    def test_patient_can_only_sell_through_the_limit_order_at_its_target(self):
        src = open(patient.__file__).read()
        start, end = src.index("async def sell_lot("), src.index("async def _record_sale(")
        user_sell, src = src[start:end], src[:start] + src[end:]          # the user's own «sell now» button
        self.assertEqual(user_sell.count("spot_sell_market("), 1)
        start, end = src.index("async def _grid_exits("), src.index("async def grid_step(")
        grid_exit, src = src[start:end], src[:start] + src[end:]           # the grid's stop: tagged grid lots only
        self.assertIn("mine = [l for l in _grid_lots(st)", grid_exit)
        self.assertEqual(grid_exit.count("sell_lot("), 1)
        for forbidden in ("spot_sell_market", "sell_lot(", "close_position", "close_managed", "place_stop", "tighten_stop", "place_market"):
            self.assertNotIn(forbidden, src)
        self.assertEqual(src.count("spot_sell_limit("), 1)                 # the single place a sale is ever sent


class PaperFlow(unittest.TestCase):
    def setUp(self):
        self.store = Store(__import__("pathlib").Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.msgs = []
        async def notify(uid, text): self.msgs.append(text)
        self.notify = notify
        self.u = {"tg_id": 7, "lang": "en", "amount": 100.0}

    def test_buy_then_only_a_profit_sells(self):
        run = asyncio.run
        md = FakeMD(price=98.0, closes=[100.0] * 29 + [98.0])
        run(patient.buy_step(self.store, md, self.notify, self.u, False, NOW))
        st = patient.load(self.store, 7, "paper")
        self.assertEqual(len(st["lots"]), 1)
        lot = st["lots"][0]
        self.assertGreater(lot["target"], lot["buy_px"])
        # the price falls and stays below the target: the lot must stay open, nothing is sold
        md2 = FakeMD(price=80.0, closes=[80.0] * 30, highs=[lot["target"] - 0.5] * 30, end=NOW + 40 * H)
        run(patient.settle(self.store, md2, self.notify, self.u, False, NOW + 5 * H))
        self.assertEqual(len(patient.load(self.store, 7, "paper")["lots"]), 1)
        self.assertEqual(patient.load(self.store, 7, "paper")["realized"], 0.0)
        # the price later reaches the target: sold with a positive profit
        md3 = FakeMD(price=lot["target"], closes=[lot["target"]] * 30, highs=[lot["target"] + 0.1] * 30, end=NOW + 40 * H)
        run(patient.settle(self.store, md3, self.notify, self.u, False, NOW + 9 * H))
        st = patient.load(self.store, 7, "paper")
        self.assertEqual(st["lots"], [])
        self.assertGreater(st["realized"], 0.0)
        self.assertTrue(any("profit" in m for m in self.msgs))

    def test_candles_before_the_buy_do_not_count(self):
        run = asyncio.run
        self.store.meta_set("patient:7:paper", json.dumps({"lots": [{"id": 1, "inst": "BTC-USDT", "status": "selling", "buy_ts": NOW,
            "cost": 12.0, "qty": 0.1, "buy_px": 100.0, "target": 101.2}], "closed": [], "realized": 0.0, "next_id": 2, "last_buy": {}}))
        md = FakeMD(closes=[100.0] * 30, highs=[500.0] * 30)             # huge highs but all candles opened BEFORE the buy
        run(patient.settle(self.store, md, self.notify, self.u, False, NOW))
        self.assertEqual(len(patient.load(self.store, 7, "paper")["lots"]), 1)

    def test_state_survives_reload_and_garbage(self):
        self.store.meta_set("patient:7:paper", "not json")
        self.assertEqual(patient.load(self.store, 7, "paper")["lots"], [])


class LiveFlow(unittest.TestCase):
    def setUp(self):
        self.store = Store(__import__("pathlib").Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.msgs, self.calls = [], []
        async def notify(uid, text): self.msgs.append(text)
        self.notify = notify
        self.u = {"tg_id": 9, "lang": "en", "amount": 100.0}
        self.orders = {}
        calls = self.calls
        orders = self.orders
        async def spot_buy(uid, inst, usdt, cl):
            calls.append(("buy", inst, usdt)); orders["B1"] = {"state": "filled", "accFillSz": "0.12", "avgPx": "100", "fee": "-0.00012", "feeCcy": inst.split("-")[0]}; return "B1"
        async def spot_sell_limit(uid, inst, qty, px, cl):
            calls.append(("sell", inst, qty, px)); orders["S1"] = {"state": "live"}; return "S1"
        async def spot_order(uid, inst, ord_id=None, cl_ord_id=None): return orders[ord_id]
        async def usdt_balance(uid): return {"available": 70.0}
        self._orig = (okx.spot_buy, okx.spot_sell_limit, okx.spot_order, okx.usdt_balance)
        okx.spot_buy, okx.spot_sell_limit, okx.spot_order, okx.usdt_balance = spot_buy, spot_sell_limit, spot_order, usdt_balance

    def tearDown(self):
        okx.spot_buy, okx.spot_sell_limit, okx.spot_order, okx.usdt_balance = self._orig

    def test_buy_places_a_limit_sell_for_the_net_quantity_and_records_the_profit(self):
        run = asyncio.run
        md = FakeMD(price=98.0, closes=[100.0] * 29 + [98.0])
        run(patient.buy_step(self.store, md, self.notify, self.u, True, NOW))
        run(patient.settle(self.store, md, self.notify, self.u, True, NOW + 1000))      # second tick places the sell if the first did not
        kinds = [c[0] for c in self.calls]
        self.assertEqual(kinds, ["buy", "sell"])
        sell = self.calls[1]
        self.assertAlmostEqual(sell[2], 0.11988, places=6)                 # 0.12 filled minus the 0.00012 coin fee
        self.assertGreater(sell[3], 100.0 * 1.0119)                         # strictly above the buy price
        lot = patient.load(self.store, 9, "live")["lots"][0]
        self.assertEqual(lot["status"], "selling")
        # exchange reports the sell filled at the target
        self.orders["S1"] = {"state": "filled", "accFillSz": "0.11988", "avgPx": str(sell[3]), "fee": "-0.0112", "feeCcy": "USDT"}
        run(patient.settle(self.store, md, self.notify, self.u, True, NOW + 2000))
        st = patient.load(self.store, 9, "live")
        self.assertEqual(st["lots"], [])
        self.assertGreater(st["realized"], 0.0)

    def test_a_manually_cancelled_sell_is_put_back_at_the_same_target(self):
        run = asyncio.run
        md = FakeMD(price=98.0, closes=[100.0] * 29 + [98.0])
        run(patient.buy_step(self.store, md, self.notify, self.u, True, NOW))
        run(patient.settle(self.store, md, self.notify, self.u, True, NOW + 1000))
        self.orders["S1"] = {"state": "canceled"}
        run(patient.settle(self.store, md, self.notify, self.u, True, NOW + 2000))     # detects the cancel
        run(patient.settle(self.store, md, self.notify, self.u, True, NOW + 3000))     # re-places
        sells = [c for c in self.calls if c[0] == "sell"]
        self.assertEqual(len(sells), 2)
        self.assertEqual(sells[0][3], sells[1][3])

    def test_not_enough_usdt_buys_nothing(self):
        async def poor(uid): return {"available": 3.0}
        okx.usdt_balance = poor
        md = FakeMD(price=98.0, closes=[100.0] * 29 + [98.0])
        asyncio.run(patient.buy_step(self.store, md, self.notify, self.u, True, NOW))
        self.assertEqual(self.calls, [])


class Builders(unittest.TestCase):
    def test_spot_buy_is_cash_market_quote_sized_and_sell_is_a_limit(self):
        b = okx.spot_buy_args("BTC-USDT", 12.0, "ptb1")
        self.assertIn("cash", b); self.assertIn("quote_ccy", b); self.assertIn("market", b)
        s = okx.spot_sell_limit_args("BTC-USDT", 0.11988, 101.5, "pts1")
        self.assertIn("limit", s); self.assertIn("101.5", s); self.assertIn("cash", s)
        self.assertNotIn("market", s)

    def test_only_the_needed_spot_commands_are_allowed(self):
        for a in ("place", "get", "cancel"):
            self.assertIn(("spot", a), okx._ALLOWED)
        self.assertNotIn(("spot", "amend"), okx._ALLOWED)
        self.assertNotIn(("account", "transfer"), okx._ALLOWED)


if __name__ == "__main__":
    unittest.main()
