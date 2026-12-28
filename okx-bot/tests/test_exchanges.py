"""Exchange layer: OKX users unchanged, other users never reach OKX, the Binance key checks."""
import asyncio
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import config
import exchanges
import okx_client
from exchanges import binance

SAFE = {"enableWithdrawals": False, "enableInternalTransfer": False, "permitsUniversalTransfer": False,
        "enableFutures": True}


class RouterTests(unittest.TestCase):
    def tearDown(self):
        exchanges.set_lookup(None)

    def test_okx_is_the_default_and_helpers_pass_through(self):
        with patch.object(okx_client, "usdt_balance", AsyncMock(return_value={"equity": 1.0})) as mock:
            self.assertEqual(asyncio.run(exchanges.router.usdt_balance(7))["equity"], 1.0)
        mock.assert_awaited_once_with(7)
        self.assertIs(exchanges.router.OkxError, okx_client.OkxError)
        self.assertIs(exchanges.router.fmt_num, okx_client.fmt_num)

    def test_another_exchange_never_reaches_okx(self):
        exchanges.set_lookup(lambda uid: "binance")
        with patch.object(okx_client, "run_okx", AsyncMock()) as run:
            with self.assertRaises(okx_client.OkxError):
                exchanges.router.place_market(7, "BTC-USDT-SWAP")
        run.assert_not_awaited()


class BinanceTests(unittest.TestCase):
    def test_key_that_can_move_funds_is_refused(self):
        binance.check_permissions(SAFE)
        for bad in ({**SAFE, "enableWithdrawals": True}, {"enableFutures": True}, {**SAFE, "enableFutures": False}):
            with self.assertRaises(okx_client.OkxError):
                binance.check_permissions(bad)

    def test_only_a_passing_key_is_stored_and_read_back(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "DATA_DIR", tmp), \
                patch.dict("os.environ", {"BOT_KEYS_SECRET": "s" * 32}):
            with patch.object(binance, "_get", AsyncMock(return_value={**SAFE, "enableWithdrawals": True})):
                with self.assertRaises(okx_client.OkxError):
                    asyncio.run(binance.connect(7, "k", "s"))
            self.assertFalse(binance.api_key_configured(7))
            with patch.object(binance, "_get", AsyncMock(return_value=SAFE)):
                asyncio.run(binance.connect(7, "my-api-key", "my-secret"))
            stored = binance._path(7).read_bytes()
            self.assertNotIn(b"my-api-key", stored)
            self.assertNotIn(b"my-secret", stored)
            self.assertEqual(binance._credentials(7), ("my-api-key", "my-secret"))
            with patch.dict("os.environ", {"BOT_KEYS_SECRET": ""}):
                with self.assertRaises(okx_client.OkxError):
                    asyncio.run(binance.connect(8, "k", "s"))
            rows = [{"asset": "USDT", "balance": "10", "availableBalance": "8", "crossUnPnl": "1"}]
            with patch.object(binance, "_get", AsyncMock(return_value=rows)):
                self.assertEqual(asyncio.run(binance.usdt_balance(7)), {"available": 8.0, "equity": 11.0})
            binance.remove_api_key(7)
            self.assertFalse(binance.api_key_configured(7))

    def test_signature_matches_the_documented_example(self):
        secret = "NhqPtmdSJYdKjVHjA7PZj4Mge3R5YNiP1e3UZjInClVN65XAbvqqM6A7H5fATj0j"
        params = {"symbol": "LTCBTC", "side": "BUY", "type": "LIMIT", "timeInForce": "GTC", "quantity": 1,
                  "price": "0.1", "recvWindow": 5000, "timestamp": 1499827319559}
        self.assertTrue(binance.sign(secret, params).endswith(
            "&signature=c8db56825ae71d6d79447849e617115f4a920fa2acdcab2b053c4b2838bd6b71"))


if __name__ == "__main__":
    unittest.main()
