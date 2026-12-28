import asyncio, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import okx_client as okx
import config

REFRESH_HINT = "Error: Token refresh failed.\nHint: Run `okx auth login` to re-authenticate."


class ClassifyTests(unittest.TestCase):
    def test_lost_login_messages(self):
        for msg in ("Error: No credentials found.\nHint: Run `okx auth login` to authenticate, or configure API key credentials.",
                    "Error: Encryption/decryption failed: expected value",
                    "Error: Not logged in",
                    "Refresh token expired please re-run `okx-auth login`",
                    "Error: Invalid OK-ACCESS-KEY\nHint: Check API key, secret, passphrase and permissions."):
            self.assertTrue(okx.is_auth_lost(okx.OkxError(msg)), msg)

    def test_temporary_failures_are_never_a_lost_login(self):
        for msg in ("timeout", REFRESH_HINT, "Error: Token refresh failed: connection refused",
                    "Failed to call OKX endpoint GET /api/v5/account/balance.\nHint: Please check network connectivity",
                    "HTTP 503 from OKX", "Rate limited. code 50011", "getaddrinfo EAI_AGAIN www.okx.com"):
            e = okx.OkxError(msg)
            self.assertFalse(okx.is_auth_lost(e), msg)
        self.assertFalse(okx.is_auth_lost(okx.TransientOkxError("anything")))
        self.assertTrue(okx.is_transient(okx.TransientOkxError("x")))


class FakeCli:
    """Replaces _exec: scripted results per call, records concurrency and base URLs."""
    def __init__(self, results):
        self.results, self.calls, self.active, self.max_active, self.bases = list(results), 0, 0, 0, []

    async def __call__(self, args, tg_id, timeout=45.0, env_extra=None):
        self.calls += 1
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.bases.append((env_extra or {}).get("OKX_API_BASE_URL"))
        try:
            await asyncio.sleep(0.02)
            r = self.results.pop(0) if len(self.results) > 1 else self.results[0]
            return r
        finally:
            self.active -= 1


class RunOkxTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.orig = okx._exec
        self.sleep = okx.asyncio.sleep

        async def fast(_):
            await self.sleep(0)
        okx.asyncio.sleep = fast
        okx._health.clear()

    def tearDown(self):
        okx._exec = self.orig
        okx.asyncio.sleep = self.sleep

    async def test_concurrent_calls_of_one_user_are_serialized(self):
        fake = FakeCli([(0, "[]", "")])
        okx._exec = fake
        await asyncio.gather(*(okx.run_okx(5, "account", "balance") for _ in range(4)))
        self.assertEqual(fake.calls, 4)
        self.assertEqual(fake.max_active, 1)

    async def test_transient_read_failure_retries_on_fallback_domains_without_lost_login(self):
        fake = FakeCli([(1, "", "Failed to call OKX endpoint. network error"), (1, "", "HTTP 502 from OKX"), (0, "[{\"ok\":1}]", "")])
        okx._exec = fake
        data = await okx.run_okx(6, "account", "balance")
        self.assertEqual(data, [{"ok": 1}])
        self.assertEqual(fake.calls, 3)
        self.assertIsNone(fake.bases[0])
        self.assertIn(fake.bases[1], okx.FALLBACK_BASE_URLS)
        self.assertEqual(okx.health(6)["kind"], "ok")

    async def test_persistent_transient_failure_raises_transient_not_auth(self):
        okx._exec = FakeCli([(1, "", REFRESH_HINT.replace("Token refresh failed.", "Token refresh failed: timed out"))])
        with self.assertRaises(okx.TransientOkxError) as cm:
            await okx.run_okx(8, "account", "positions")
        self.assertFalse(okx.is_auth_lost(cm.exception))
        self.assertEqual(okx.health(8)["kind"], "transient")

    async def test_bare_refresh_failure_checks_stored_login_before_declaring_loss(self):
        async def fake(args, tg_id, timeout=45.0, env_extra=None):
            if args[1] == "status":
                return 0, "Profile: oauth\nStatus:  logged_in\n", ""
            return 1, "", REFRESH_HINT
        okx._exec = fake
        with self.assertRaises(okx.TransientOkxError):
            await okx.run_okx(9, "account", "balance")

        async def fake_gone(args, tg_id, timeout=45.0, env_extra=None):
            if args[1] == "status":
                return 0, "Profile: oauth\nStatus:  not_logged_in\n", ""
            return 1, "", REFRESH_HINT
        okx._exec = fake_gone
        with self.assertRaises(okx.OkxError) as cm:
            await okx.run_okx(10, "account", "balance")
        self.assertTrue(okx.is_auth_lost(cm.exception))

    async def test_order_writes_are_never_retried(self):
        fake = FakeCli([(1, "", "timeout")])
        okx._exec = fake
        with self.assertRaises(okx.OkxError):
            await okx.run_okx(11, "swap", "place", "--instId", "BTC-USDT-SWAP")
        self.assertEqual(fake.calls, 1)

    async def test_lost_login_is_not_retried(self):
        fake = FakeCli([(1, "", "Error: No credentials found.")])
        okx._exec = fake
        with self.assertRaises(okx.OkxError) as cm:
            await okx.run_okx(12, "account", "balance")
        self.assertTrue(okx.is_auth_lost(cm.exception))
        self.assertEqual(fake.calls, 1)


class ApiKeyTests(unittest.IsolatedAsyncioTestCase):
    async def test_api_key_file_is_private_and_counts_as_logged_in(self):
        uid = 4242
        okx.save_api_key(uid, "k1", "s1", "p1")
        path = okx._config_path(uid)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertIn('default_profile = "default"', path.read_text())
        self.assertTrue(okx.api_key_configured(uid))
        self.assertEqual(await okx.login_status(uid), "logged_in")
        prev = okx.read_api_key_file(uid)
        okx.save_api_key(uid, "k2", "s2", "p2")
        okx.restore_api_key_file(uid, prev)
        self.assertIn("k1", path.read_text())
        okx.remove_api_key(uid)
        self.assertFalse(okx.api_key_configured(uid))


if __name__ == "__main__":
    unittest.main()
