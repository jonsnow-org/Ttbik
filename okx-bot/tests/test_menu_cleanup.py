import os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["TELEGRAM_BOT_TOKEN"] = "x"
import bot, okx_client as okx
from i18n import TXT, t
from store import Store
from test_bot_handlers import Msg, upd, CTX, labels


class MenuCleanupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        bot.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.uid = 91
        self.out = []
        CTX.user_data.clear()
        self._home = okx.user_home

    async def tap(self, label):
        await bot.on_text(upd(self.uid, self.out, text=label), CTX)

    async def consent(self):
        await bot.cmd_start(upd(self.uid, self.out), CTX)
        await self.tap(t("ar", "agree"))

    async def test_no_duplicate_labels_within_or_across_languages(self):
        seen = {}
        for lg in ("ar", "en"):
            for key, val in TXT[lg].items():
                if (key.startswith("btn_") or key.startswith("strat_") or key in ("check_btn", "agree", "decline", "amount_other",
                                                                            "mode_paper", "mode_live", "lang:ar")) and isinstance(val, str):
                    if "{" in val:
                        continue
                    self.assertNotIn(val, seen, f"duplicate label {val}")
                    seen[val] = key

    async def test_every_menu_button_reaches_a_handler_and_old_labels_still_work(self):
        await self.consent()
        for lg in ("ar", "en"):
            for kb in (bot.main_kb(self.uid), bot.more_kb(lg), bot.connect_kb(lg)):
                for lab in labels(kb):
                    self.assertIn(lab, bot.LABELS, lab)
        # buttons from the previous main keyboard that are no longer shown still work when tapped from an old keyboard
        for key in ("btn_prices", "btn_activity", "btn_why", "btn_help", "btn_disclaimer"):
            await self.tap(t("ar", key))
            self.assertTrue(self.out[-1][0])

    async def test_more_menu_and_back(self):
        await self.consent()
        await self.tap(t("ar", "btn_more"))
        self.assertIn("المزيد", self.out[-1][0])
        await self.tap(t("ar", "btn_home"))
        self.assertIn(t("ar", "btn_more"), labels(self.out[-1][1]))

    async def test_connect_offers_two_methods_and_api_key_flow_deletes_secret_message(self):
        await self.consent()
        orig = okx.login_status
        async def logged_out(uid): return "logged_out"
        okx.login_status = logged_out
        try:
            await self.tap(t("ar", "btn_connect"))
        finally:
            okx.login_status = orig
        self.assertEqual(labels(self.out[-1][1])[:2], [t("ar", "btn_oauth"), t("ar", "btn_apikey")])
        await self.tap(t("ar", "btn_apikey"))
        self.assertTrue(CTX.user_data.get("await_apikey"))
        deleted = []
        m = Msg(self.out); m.text = "key123\nsecret456\nphrase789"
        async def delete(): deleted.append(True)
        m.delete = delete
        u = SimpleNamespace(effective_user=SimpleNamespace(id=self.uid), effective_message=m, effective_chat=SimpleNamespace(id=self.uid), callback_query=None)
        orig_bal = okx.usdt_balance
        async def bal(uid): return {"available": 10.0, "equity": 10.0}
        okx.usdt_balance = bal
        orig_perm = okx.key_permissions
        async def perm(uid): return {"read_only", "trade"}
        okx.key_permissions = perm
        try:
            await bot.on_text(u, CTX)
        finally:
            okx.usdt_balance = orig_bal
            okx.key_permissions = orig_perm
        self.assertTrue(deleted)
        self.assertTrue(okx.api_key_configured(self.uid))
        self.assertEqual(bot.S().user(self.uid)["connected"], 1)
        self.assertIn("API", self.out[-1][0])
        self.assertNotIn("secret456", " ".join(x[0] for x in self.out))
        okx.remove_api_key(self.uid)

    async def test_invalid_api_key_is_not_kept(self):
        await self.consent()
        CTX.user_data["await_apikey"] = True
        m = Msg(self.out); m.text = "bad\nbad\nbad"
        async def delete(): pass
        m.delete = delete
        u = SimpleNamespace(effective_user=SimpleNamespace(id=self.uid), effective_message=m, effective_chat=SimpleNamespace(id=self.uid), callback_query=None)
        orig_bal = okx.usdt_balance
        async def bal(uid): raise okx.OkxError("Error: Invalid OK-ACCESS-KEY")
        okx.usdt_balance = bal
        try:
            await bot.on_text(u, CTX)
        finally:
            okx.usdt_balance = orig_bal
        self.assertFalse(okx.api_key_configured(self.uid))
        self.assertEqual(bot.S().user(self.uid)["connected"], 0)

    async def test_old_inline_button_answers_politely(self):
        await self.consent()
        answered = []
        async def answer(text=None, **k): answered.append(text)
        async def edit(**k): pass
        m = Msg(self.out)
        q = SimpleNamespace(data="legacy:whatever", from_user=SimpleNamespace(id=self.uid), message=m, answer=answer,
                            edit_message_reply_markup=edit)
        u = SimpleNamespace(effective_user=SimpleNamespace(id=self.uid), effective_message=m, effective_chat=SimpleNamespace(id=self.uid), callback_query=q)
        await bot.on_legacy_callback(u, CTX)
        self.assertEqual(answered, [t("ar", "old_button")])
        self.assertIn("القائمة الرئيسية", self.out[-1][0])
        q.data = "sg:x"
        await bot.on_card_button(u, CTX)
        self.assertEqual(self.out[-1][0], t("ar", "old_button"))
