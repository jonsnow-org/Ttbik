import os, sys, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["TELEGRAM_BOT_TOKEN"] = "x"
import bot, okx_client as okx, public_ip
from i18n import t
from store import Store
from test_bot_handlers import Msg, upd, CTX

IP = "203.0.113.7"


class Fetch:
    """Scripted _fetch: url -> body (validated like the real one) or None; counts calls."""
    def __init__(self, bodies):
        self.bodies, self.calls = bodies, []

    async def __call__(self, url):
        self.calls.append(url)
        return public_ip.valid_ipv4(self.bodies.get(url))


class PublicIpTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        public_ip.reset_cache()
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop("OKX_BOT_PUBLIC_IP", None)
        os.environ.pop("PUBLIC_IP", None)

    def tearDown(self):
        self.env.stop()
        public_ip.reset_cache()

    async def test_valid_fetch_and_cache(self):
        f = Fetch({public_ip.ENDPOINTS[0]: IP + "\n"})
        with mock.patch.object(public_ip, "_fetch", f):
            self.assertEqual(await public_ip.public_ipv4(), IP)
            self.assertEqual(await public_ip.public_ipv4(), IP)
        self.assertEqual(len(f.calls), 1)
        self.assertGreaterEqual(public_ip.TTL_OK, 15 * 60)

    async def test_fallback_when_first_endpoint_fails(self):
        f = Fetch({public_ip.ENDPOINTS[1]: IP})
        with mock.patch.object(public_ip, "_fetch", f):
            self.assertEqual(await public_ip.public_ipv4(), IP)
        self.assertEqual(f.calls, list(public_ip.ENDPOINTS[:2]))

    async def test_invalid_and_html_responses_rejected(self):
        for bad in ("<html><body>error</body></html>", "not an ip", "2001:db8::1", "999.1.1.1", "1.2.3", "", None, "1.2.3.4 extra"):
            self.assertIsNone(public_ip.valid_ipv4(bad), bad)
        f = Fetch({public_ip.ENDPOINTS[0]: "<html>blocked</html>", public_ip.ENDPOINTS[1]: "2001:db8::1", public_ip.ENDPOINTS[2]: IP})
        with mock.patch.object(public_ip, "_fetch", f):
            self.assertEqual(await public_ip.public_ipv4(), IP)

    async def test_none_when_all_fail_and_short_negative_cache(self):
        f = Fetch({})
        with mock.patch.object(public_ip, "_fetch", f):
            self.assertIsNone(await public_ip.public_ipv4())
            self.assertIsNone(await public_ip.public_ipv4())
        self.assertEqual(len(f.calls), len(public_ip.ENDPOINTS))
        self.assertLessEqual(public_ip.TTL_FAIL, 60)
        public_ip._cache = (None, time.monotonic() - 1)   # negative cache expired -> retry
        f2 = Fetch({public_ip.ENDPOINTS[0]: IP})
        with mock.patch.object(public_ip, "_fetch", f2):
            self.assertEqual(await public_ip.public_ipv4(), IP)

    async def test_fetch_exception_is_graceful(self):
        async def boom(url):
            raise RuntimeError("network down")
        with mock.patch.object(public_ip, "_fetch", boom):
            self.assertIsNone(await public_ip.public_ipv4())

    async def test_env_override_wins_without_network(self):
        f = Fetch({public_ip.ENDPOINTS[0]: "198.51.100.1"})
        with mock.patch.object(public_ip, "_fetch", f):
            os.environ["OKX_BOT_PUBLIC_IP"] = IP
            self.assertEqual(await public_ip.public_ipv4(), IP)
            os.environ["OKX_BOT_PUBLIC_IP"] = "garbage"
            os.environ["PUBLIC_IP"] = " 198.51.100.9 "
            self.assertEqual(await public_ip.public_ipv4(), "198.51.100.9")
            os.environ["PUBLIC_IP"] = "<b>x</b>"
            self.assertEqual(await public_ip.public_ipv4(), "198.51.100.1")
        self.assertEqual(len(f.calls), 1)


class ServerIpMenuTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        bot.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.uid = 4242          # a regular, non-owner user
        self.out = []
        CTX.user_data.clear()
        public_ip.reset_cache()

    async def tap(self, label):
        await bot.on_text(upd(self.uid, self.out, text=label), CTX)

    async def consent(self, lang="ar"):
        await bot.cmd_start(upd(self.uid, self.out), CTX)
        await self.tap(t("ar", "agree"))
        if lang != "ar":
            bot.S().set(self.uid, lang=lang)

    async def connect(self, status):
        orig = okx.login_status
        async def st(uid): return status
        okx.login_status = st
        try:
            await self.tap(t(bot.lang_of(self.uid), "btn_connect"))
        finally:
            okx.login_status = orig
        return self.out[-1][0]

    async def _with_ip(self, ip, fn):
        async def fake(): return ip
        with mock.patch.object(public_ip, "public_ipv4", fake):
            return await fn()

    async def test_connect_screen_unlinked_shows_ip_for_regular_user(self):
        for lang in ("ar", "en"):
            self.out.clear()
            if lang == "ar":
                await self.consent()
            else:
                bot.S().set(self.uid, lang="en")
            text = await self._with_ip(IP, lambda: self.connect("logged_out"))
            self.assertIn(t(lang, "connect_menu"), text)
            self.assertIn(f"<code>{IP}</code>", text)
            self.assertIn("عناوين IP الموثوقة" if lang == "ar" else "Trusted IPs", text)

    async def test_connect_screen_linked_shows_ip(self):
        await self.consent()
        text = await self._with_ip(IP, lambda: self.connect("logged_in"))
        self.assertTrue(text.startswith("✅"))
        self.assertIn(f"<code>{IP}</code>", text)

    async def test_api_key_prompt_shows_ip(self):
        for lang in ("ar", "en"):
            if lang == "ar":
                await self.consent()
            else:
                bot.S().set(self.uid, lang="en")
            async def go():
                await self.tap(t(lang, "btn_connect"))
                await self.tap(t(lang, "btn_apikey"))
            orig = okx.login_status
            async def st(uid): return "logged_out"
            okx.login_status = st
            try:
                await self._with_ip(IP, go)
            finally:
                okx.login_status = orig
            text = self.out[-1][0]
            self.assertIn(t(lang, "apikey_prompt"), text)
            self.assertIn(f"<code>{IP}</code>", text)
            self.assertTrue(CTX.user_data.get("await_apikey"))

    async def test_menus_render_normally_when_ip_unknown(self):
        await self.consent()
        text = await self._with_ip(None, lambda: self.connect("logged_out"))
        self.assertEqual(text, t("ar", "connect_menu"))
        async def boom(): raise RuntimeError("x")
        with mock.patch.object(public_ip, "public_ipv4", boom):
            await self.tap(t("ar", "btn_apikey"))
        self.assertEqual(self.out[-1][0], t("ar", "apikey_prompt"))


if __name__ == "__main__":
    unittest.main()
