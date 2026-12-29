"""Exchange layer, and the Binance connector against a stand-in Binance that checks every signature and keeps orders,
stops and fills, driven by the real trading engine."""
import asyncio
import base64
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qsl, unquote, urlsplit

from cryptography.hazmat.primitives import serialization

import config
import engine
import exchanges
import okx_client
from exchanges import binance
from store import Store
from strategies import REGISTRY
from strategies.base import Signal

SAFE = {"enableWithdrawals": False, "enableInternalTransfer": False, "permitsUniversalTransfer": False,
        "enableFutures": True}
API_KEY = "A" * 64
INST = "SOL-USDT-SWAP"


class FakeBinance:
    def __init__(self):
        self.public = None
        self.restrictions, self.hedge = dict(SAFE), False
        self.price, self.position, self.entry = 100.0, 0.0, 0.0
        self.orders, self.algos, self.trades, self.calls = {}, {}, [], []
        self.next_id, self.fail_stops = 1000, 0

    def _id(self):
        self.next_id += 1
        return self.next_id

    def fill(self, side, qty, price):
        signed = qty if side == "BUY" else -qty
        pnl = 0.0
        if self.position and (self.position > 0) != (signed > 0):
            pnl = (price - self.entry) * qty * (1 if self.position > 0 else -1)
        else:
            self.entry = price
        self.position = round(self.position + signed, 8)
        order = self._id()
        self.trades.append({"id": self._id(), "orderId": order, "side": side, "qty": str(qty), "price": str(price),
                            "realizedPnl": str(pnl), "commission": "0.01", "commissionAsset": "USDT",
                            "time": int(time.time() * 1000)})
        return order

    def trigger(self, price):
        """The market moves: resting reduce-only stops fire."""
        self.price = price
        for key, a in list(self.algos.items()):
            sell = a["side"] == "SELL"
            if a["orderType"] == "STOP_MARKET" and ((price <= a["trigger"]) if sell else (price >= a["trigger"])):
                del self.algos[key]
                if self.position:
                    self.fill(a["side"], min(a["qty"], abs(self.position)), price)

    async def http(self, method, url, headers):
        parts = urlsplit(url)
        path, q = parts.path, dict(parse_qsl(parts.query))
        self.calls.append((method, path))
        if path == "/fapi/v1/exchangeInfo":
            return 200, {"symbols": [{"symbol": "SOLUSDT", "status": "TRADING", "contractType": "PERPETUAL", "filters": [
                {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
                {"filterType": "LOT_SIZE", "stepSize": "0.01", "minQty": "0.01"},
                {"filterType": "MIN_NOTIONAL", "notional": "5"}]}]}
        if path == "/fapi/v1/premiumIndex":
            return 200, {"markPrice": str(self.price)}
        query, signature = parts.query.rsplit("&signature=", 1)           # every account call must be really signed
        self.public.verify(base64.b64decode(unquote(signature)), query.encode())
        if headers != {"X-MBX-APIKEY": API_KEY}:
            return 401, {"code": -2015}
        if path == "/sapi/v1/account/apiRestrictions":
            return 200, self.restrictions
        if path == "/fapi/v1/positionSide/dual":
            return 200, {"dualSidePosition": self.hedge}
        if path == "/fapi/v3/balance":
            return 200, [{"asset": "USDT", "balance": "100", "availableBalance": "100", "crossUnPnl": "0"}]
        if path == "/fapi/v3/positionRisk":
            return 200, [{"symbol": "SOLUSDT", "positionAmt": str(self.position), "entryPrice": str(self.entry),
                          "positionSide": "BOTH"}] if self.position else []
        if path == "/fapi/v1/marginType":
            return 400, {"code": -4046, "msg": "No need to change margin type."}
        if path == "/fapi/v1/leverage":
            return 200, {"leverage": int(q["leverage"])}
        if path == "/fapi/v1/order" and method == "POST":
            qty = float(q["quantity"])
            if q.get("reduceOnly") == "true" and not self.position:
                return 400, {"code": -2022, "msg": "ReduceOnly Order is rejected."}
            order = self.fill(q["side"], qty, self.price)
            row = {"orderId": order, "clientOrderId": q.get("newClientOrderId"), "status": "FILLED",
                   "executedQty": q["quantity"], "avgPrice": str(self.price)}
            self.orders[str(order)] = self.orders[q.get("newClientOrderId")] = row
            return 200, row
        if path == "/fapi/v1/order":
            row = self.orders.get(q.get("orderId") or q.get("origClientOrderId"))
            return (200, row) if row else (400, {"code": -2013, "msg": "Order does not exist."})
        if path == "/fapi/v1/openAlgoOrders":
            return 200, [{"algoId": k, "clientAlgoId": a["client"], "orderType": a["orderType"], "symbol": "SOLUSDT",
                          "side": a["side"], "triggerPrice": str(a["trigger"]), "quantity": str(a["qty"]),
                          "closePosition": False} for k, a in self.algos.items()]
        if path == "/fapi/v1/algoOrder" and method == "POST":
            assert q["algoType"] == "CONDITIONAL" and q["reduceOnly"] == "true" and q["workingType"] == "MARK_PRICE"
            if self.fail_stops:
                self.fail_stops -= 1
                return 503, {"code": -1007}
            key = self._id()
            self.algos[key] = {"client": q["clientAlgoId"], "orderType": q["type"], "side": q["side"],
                               "trigger": float(q["triggerPrice"]), "qty": float(q["quantity"])}
            return 200, {"algoId": key}
        if path == "/fapi/v1/algoOrder" and method == "DELETE":
            self.algos.pop(int(q["algoId"]), None)
            return 200, {"code": "200"}
        if path == "/fapi/v1/userTrades":
            lo, hi = int(q["startTime"]), int(q["endTime"])
            return 200, [t for t in self.trades if lo <= t["time"] <= hi]
        if path == "/fapi/v1/income":
            return 200, [{"income": "-0.02"}]
        raise AssertionError(f"unexpected call {method} {path}")


class Md:
    def __init__(self, fake):
        self.fake = fake

    async def last_price(self, inst):
        return self.fake.price

    async def candles(self, *a, **k):
        return []

    async def instrument(self, inst):
        raise AssertionError("a Binance user must be sized with Binance's own filters")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fake = FakeBinance()
        self.patches = [patch.object(config, "DATA_DIR", self.tmp.name), patch.object(binance, "_http", self.fake.http),
                        patch.dict("os.environ", {"BOT_KEYS_SECRET": "s" * 32}),
                        patch.dict(binance._symbols, {"at": 0.0, "rows": {}})]
        for p in self.patches:
            p.start()
        exchanges.set_lookup(lambda uid: "binance")

    def tearDown(self):
        exchanges.set_lookup(None)
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def link(self, uid=7):
        self.fake.public = serialization.load_pem_public_key(binance.begin_key(uid).encode())
        asyncio.run(binance.finish_key(uid, API_KEY))


class RouterTests(unittest.TestCase):
    def tearDown(self):
        exchanges.set_lookup(None)

    def test_okx_is_the_default_and_helpers_pass_through(self):
        with patch.object(okx_client, "usdt_balance", AsyncMock(return_value={"equity": 1.0})) as mock:
            self.assertEqual(asyncio.run(exchanges.router.usdt_balance(7))["equity"], 1.0)
        mock.assert_awaited_once_with(7)
        self.assertIs(exchanges.router.OkxError, okx_client.OkxError)
        self.assertTrue(exchanges.supports(7, "grid"))
        self.assertEqual(exchanges.max_amount(7, 5000), 5000)

    def test_another_exchange_never_reaches_okx(self):
        exchanges.set_lookup(lambda uid: "binance")
        with patch.object(okx_client, "run_okx", AsyncMock()) as run:
            with self.assertRaises(okx_client.OkxError):
                exchanges.router.grid_create(7, "BTC-USDT-SWAP")
        run.assert_not_awaited()
        self.assertFalse(exchanges.supports(7, "grid"))
        self.assertEqual(exchanges.max_amount(7, 5000), 100)


class LinkTests(Base):
    def test_only_a_safe_key_is_stored_and_nothing_readable_is_on_disk(self):
        self.fake.public = serialization.load_pem_public_key(binance.begin_key(7).encode())
        for bad in ({**SAFE, "enableWithdrawals": True}, {**SAFE, "enableFutures": False}, {"enableFutures": True}):
            self.fake.restrictions = bad
            with self.assertRaises(okx_client.OkxError):
                asyncio.run(binance.finish_key(7, API_KEY))
        self.fake.restrictions, self.fake.hedge = dict(SAFE), True
        with self.assertRaises(okx_client.OkxError):
            asyncio.run(binance.finish_key(7, API_KEY))
        self.assertFalse(binance.api_key_configured(7))
        self.fake.hedge = False
        asyncio.run(binance.finish_key(7, API_KEY))
        stored = (Path(self.tmp.name) / "users" / "7" / "binance.json").read_bytes()
        self.assertNotIn(API_KEY.encode(), stored)
        self.assertNotIn(b"PRIVATE KEY", stored)
        with patch.dict("os.environ", {"BOT_KEYS_SECRET": ""}):
            with self.assertRaises(okx_client.OkxError):
                binance.begin_key(8)

    def test_minimum_size_covers_the_minimum_order_value(self):
        info = asyncio.run(binance.instrument(INST))
        self.assertGreaterEqual(info["minSz"] * self.fake.price, 5)
        with self.assertRaises(binance.SymbolUnavailable):
            asyncio.run(binance.instrument("NOPE-USDT-SWAP"))


class EngineTests(Base):
    def setUp(self):
        super().setUp()
        self.link()
        self.store = Store(Path(self.tmp.name) / "bot.sqlite3")
        self.store.user(7)
        self.store.set(7, mode="live", connected=1, amount=100.0, strategy="trend", consent_ver=config.DISCLAIMER_VERSION)
        self.md, self.sent = Md(self.fake), []

    async def notify(self, uid, text):
        self.sent.append(text)

    def open(self, side="long", stop=95.0):
        sig = Signal("trend", INST, side, self.fake.price, stop, None, "test", int(time.time() * 1000))
        with patch.object(engine.config, "live_allowed", lambda uid: True):
            return asyncio.run(engine._open(self.store, self.md, self.notify, self.store.user(7), REGISTRY["trend"], sig,
                                            True, []))

    def manage(self):
        asyncio.run(engine.manage_positions(self.store, self.md, self.notify, self.store.user(7), True))

    def test_open_protect_stop_out_and_book_the_exchange_result(self):
        self.assertTrue(self.open(), self.sent)
        pos = self.store.open_positions(7)[0]
        self.assertAlmostEqual(pos["contracts"], self.fake.position)
        stops = list(self.fake.algos.values())
        self.assertEqual([(a["side"], a["trigger"], a["qty"]) for a in stops], [("SELL", 95.0, self.fake.position)])
        self.manage()
        self.assertEqual(len(self.fake.algos), 1)                       # the stop is recognised: no second one
        qty = self.fake.position
        self.fake.trigger(94.0)
        self.manage()
        self.assertEqual(self.store.open_positions(7), [])
        closed = self.store.closed_positions(7, 5, mode="live")[0]
        self.assertAlmostEqual(closed["pnl"], (94 - 100) * qty - 0.02 - 0.02, places=6)    # fees and funding included

    def test_stop_that_failed_at_entry_is_restored_by_the_watchdog(self):
        self.fake.fail_stops = 3
        with patch.object(binance.asyncio, "sleep", AsyncMock()):
            self.assertTrue(self.open(), self.sent)
        self.assertEqual(self.fake.algos, {})
        self.manage()
        self.assertEqual([a["trigger"] for a in self.fake.algos.values()], [95.0])

    def test_tighten_keeps_one_stop_and_never_loosens(self):
        self.open()
        qty = self.fake.position
        tighten = lambda level: asyncio.run(binance.tighten_stop(7, INST, "long", qty, level, "net_mode"))
        self.assertEqual(tighten(98.0), 98.0)
        self.assertEqual(tighten(96.0), 98.0)
        self.assertEqual([a["trigger"] for a in self.fake.algos.values()], [98.0])

    def test_close_removes_the_stop_and_refuses_foreign_exposure(self):
        self.open(side="short", stop=105.0)
        with self.assertRaises(okx_client.OkxError):
            asyncio.run(binance.close_position(7, INST, "net_mode", "short", expected_contracts=999))
        self.assertLess(self.fake.position, 0)
        with patch.object(engine.config, "live_allowed", lambda uid: True):
            asyncio.run(engine._close_live_managed(self.store, self.notify, "en", self.store.open_positions(7)[0], "test"))
        self.assertEqual((self.fake.position, self.fake.algos, self.store.open_positions(7)), (0.0, {}, []))


class BotFlowTests(Base):
    """The buttons: choose Binance, register the public key, send the API key, and the guards around switching."""

    def setUp(self):
        super().setUp()
        import bot
        self.bot = bot
        self.store = Store(Path(self.tmp.name) / "bot.sqlite3")
        self.store.user(7)
        self.store.set(7, consent_ver=config.DISCLAIMER_VERSION, amount=500.0)
        exchanges.set_lookup(lambda uid: self.store.meta_get(f"exchange:{uid}"))
        self.sent = []
        extra = [patch.object(bot, "S", lambda: self.store), patch.object(bot, "guard", AsyncMock(return_value=7)),
                 patch.object(bot.public_ip, "public_ipv4", AsyncMock(return_value="203.0.113.5"))]
        for p in extra:
            p.start()
        self.patches += extra

        async def reply_text(text, **kwargs):
            self.sent.append(text)

        self.message = SimpleNamespace(reply_text=reply_text, delete=AsyncMock())
        self.update = SimpleNamespace(effective_user=SimpleNamespace(id=7), effective_message=self.message)
        self.ctx = SimpleNamespace(user_data={})

    def test_the_link_screen_is_reachable_after_linking(self):
        label = self.bot.TXT["ar"]["btn_connect"]
        self.assertIn("Binance", label)
        more = [b.text for row in self.bot.more_kb("ar", {"connected": 1, "strategy": "auto"}).keyboard for b in row]
        self.assertIn(label, more)

    def test_link_then_switch_back_only_when_flat(self):
        run = asyncio.run
        run(self.bot.cmd_binance(self.update, self.ctx))
        public = self.sent[-1].split("<code>")[1].split("</code>")[0]
        self.assertIn("203.0.113.5", self.sent[-1])
        self.assertNotIn("PRIVATE", self.sent[-1])
        self.fake.public = serialization.load_pem_public_key(public.encode())
        run(self.bot.do_binance_key(self.update, self.ctx, API_KEY))
        user = self.store.user(7)
        self.assertEqual((user["connected"], user["amount"], exchanges.of(7)), (1, 100.0, "binance"), self.sent)
        self.message.delete.assert_awaited()
        self.store.add_position(7, strategy="trend", inst=INST, side="long", mode="live", notional=10.0, contracts=0.1,
                                entry=100.0, stop=95.0, tp=None, reason="t")
        self.assertFalse(run(self.bot.switch_exchange(self.update, 7, "okx")))
        self.assertEqual(exchanges.of(7), "binance")
        self.assertIn("Binance", self.bot.for_exchange(7, "أغلق صفقتك في OKX"))


if __name__ == "__main__":
    unittest.main()
