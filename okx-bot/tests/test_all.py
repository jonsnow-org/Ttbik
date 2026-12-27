import asyncio, os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, okx_client, risk
from store import Store


class RiskTests(unittest.TestCase):
    def test_amount_validation(self):
        v = lambda a, **k: risk.validate_amount(a, min_amount=10, max_amount=1000, **k)
        self.assertEqual(v(10), (True, "ok"))
        self.assertEqual(v(9.99)[1], "amount_too_small")
        self.assertEqual(v(1001)[1], "amount_too_large")
        self.assertEqual(v(50, available=20)[1], "amount_exceeds_balance")
        self.assertEqual(v(float("nan"))[1], "amount_invalid")
        self.assertEqual(v(float("inf"))[1], "amount_invalid")

    def test_position_size_respects_risk_and_leverage(self):
        n = risk.position_notional(100, entry=100, stop=98)          # 2% stop -> risk 1.5 -> notional 75
        self.assertAlmostEqual(n, 75.0)
        self.assertAlmostEqual(risk.position_notional(100, 100, 99.9), 300.0)   # tiny stop is capped at 3x leverage
        self.assertEqual(risk.position_notional(0, 100, 98), 0.0)
        self.assertEqual(risk.position_notional(100, 100, 100), 0.0)

    def test_loss_caps(self):
        self.assertTrue(risk.daily_loss_exceeded(100, 94.9, 100))
        self.assertFalse(risk.daily_loss_exceeded(100, 95.1, 100))
        self.assertTrue(risk.kill_switch(100, 85))
        self.assertFalse(risk.kill_switch(100, 86))

    def test_order_gate_requires_stop_loss(self):
        self.assertEqual(risk.order_allowed("BTC-USDT-SWAP", 3, 0, True), (True, "ok"))
        self.assertEqual(risk.order_allowed("BTC-USDT-SWAP", 3, 0, False)[1], "stop_loss_required")
        self.assertEqual(risk.order_allowed("BTC-USDT-SWAP", 5, 0, True)[1], "leverage_too_high")
        self.assertEqual(risk.order_allowed("FOO-USDT-SWAP", 1, 0, True)[1], "instrument_not_allowed")
        self.assertEqual(risk.order_allowed("BTC-USDT-SWAP", 1, risk.MAX_OPEN_POSITIONS, True)[1], "too_many_positions")


class StoreTests(unittest.TestCase):
    def test_defaults_and_updates(self):
        s = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        u = s.user(1)
        self.assertEqual((u["mode"], u["paused"], u["connected"], u["lang"]), ("paper", 1, 0, "ar"))
        s.set(1, amount=50.0, mode="live")
        self.assertEqual(s.user(1)["amount"], 50.0)
        with self.assertRaises(ValueError):
            s.set(1, bogus=2)
        s.log(1, "x", "y")
        self.assertEqual(s.recent_audit(1)[0]["event"], "x")
        s.delete_user(1)


class OkxParsingTests(unittest.TestCase):
    def test_parse_login_output(self):
        out = '→ No client registration\n✓ Client registered\n{"expiresIn":600,"userCode":"ABCD-1234","verificationUri":"https://www.okx.com/account/oauth?flow=device"}\n'
        d = okx_client.parse_login_output(out)
        self.assertEqual(d["userCode"], "ABCD-1234")
        with self.assertRaises(okx_client.OkxError):
            okx_client.parse_login_output("nothing here")

    def test_parse_status(self):
        self.assertEqual(okx_client.parse_status("Profile: oauth\nStatus:  logged_in\n"), "logged_in")
        self.assertEqual(okx_client.parse_status("Status:  pending"), "pending")
        self.assertEqual(okx_client.parse_status("garbage"), "unknown")

    def test_parse_usdt(self):
        j = [{"details": [{"ccy": "BTC", "availBal": "1", "eq": "1"}, {"ccy": "USDT", "availBal": "63.7", "eq": "73.3"}]}]
        self.assertEqual(okx_client.parse_usdt(j), {"available": 63.7, "equity": 73.3})
        self.assertEqual(okx_client.parse_usdt([]), {"available": 0.0, "equity": 0.0})

    def test_user_home_is_numeric_only(self):
        self.assertTrue(str(okx_client.user_home(42)).endswith("users/42"))
        with self.assertRaises((ValueError, TypeError)):
            okx_client.user_home("../../etc")

    def test_command_allowlist_blocks_transfers_and_withdrawals(self):
        for module, action in [("account", "transfer"), ("account", "withdraw"), ("asset", "withdrawal"), ("swap", "algo")]:
            with self.assertRaises(okx_client.OkxError):
                asyncio.run(okx_client.run_okx(1, module, action))


class CancelOrderTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_targets_only_the_supplied_order_id(self):
        old = okx_client.run_okx
        calls = []
        async def fake_run(uid, module, action, *args, **kwargs):
            calls.append((uid, module, action, args))
            return {"ordId": "order-123", "state": "canceled"}
        okx_client.run_okx = fake_run
        try:
            result = await okx_client.cancel_order(9, "BTC-USDT-SWAP", ord_id="order-123")
        finally:
            okx_client.run_okx = old
        self.assertEqual(result["state"], "canceled")
        self.assertEqual(calls, [(9, "swap", "cancel", ("--instId", "BTC-USDT-SWAP", "--ordId", "order-123"))])


class ManagedCloseIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def _close_with_exchange_id(self, actual_id):
        old_open, old_run = okx_client.open_positions, okx_client.run_okx
        calls = []
        async def fake_open(uid):
            return [{"instId": "BTC-USDT-SWAP", "posSide": "net",
                     "pos": "2", "posId": actual_id}]
        async def fake_run(uid, module, action, *args, **kwargs):
            calls.append((module, action, args))
            return {"closed": True}
        okx_client.open_positions, okx_client.run_okx = fake_open, fake_run
        try:
            result = await okx_client.close_position(
                1, "BTC-USDT-SWAP", "net_mode", "long",
                expected_contracts=2.0, expected_position_id="expected-id",
            )
            return result, calls
        finally:
            okx_client.open_positions, okx_client.run_okx = old_open, old_run

    async def test_missing_exchange_position_id_refuses_managed_close(self):
        with self.assertRaisesRegex(okx_client.OkxError, "position_identity_mismatch"):
            await self._close_with_exchange_id("")
    
    async def test_different_exchange_position_id_refuses_managed_close(self):
        with self.assertRaisesRegex(okx_client.OkxError, "position_identity_mismatch"):
            await self._close_with_exchange_id("other-id")

    async def test_exact_exchange_position_id_allows_managed_close(self):
        result, calls = await self._close_with_exchange_id("expected-id")
        self.assertEqual(result, {"closed": True})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0:2], ("swap", "close"))


if __name__ == "__main__":
    unittest.main()
