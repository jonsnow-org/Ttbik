import os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["TELEGRAM_BOT_TOKEN"] = "x"
import bot, config
from i18n import t
from store import Store


class Msg:
    def __init__(self, out): self.out, self.text, self.message_id = out, "", 1
    async def reply_text(self, text, reply_markup=None, **kw):
        self.out.append((text, reply_markup)); return self


def upd(uid, out, text=""):
    m = Msg(out); m.text = text
    return SimpleNamespace(effective_user=SimpleNamespace(id=uid), effective_message=m, effective_chat=SimpleNamespace(id=uid), callback_query=None)


CTX = SimpleNamespace(user_data={}, application=None)


def labels(markup):
    return [b if isinstance(b, str) else b.text for row in markup.keyboard for b in row]


class HandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        bot.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.uid = 77
        self.out = []
        CTX.user_data.clear()

    def last(self): return self.out[-1]

    async def tap(self, label):
        await bot.on_text(upd(self.uid, self.out, text=label), CTX)

    async def consent(self):
        await bot.cmd_start(upd(self.uid, self.out), CTX)
        await self.tap(t("ar", "agree"))

    async def test_start_shows_consent_keyboard_and_commands_need_consent(self):
        await bot.cmd_start(upd(self.uid, self.out), CTX)
        self.assertIn(t("ar", "agree"), labels(self.last()[1]))
        await bot.cmd_strategy(upd(self.uid, self.out), CTX)
        self.assertIn("الموافقة", self.last()[0])
        self.assertFalse(bot.consented(self.uid))

    async def test_menu_is_a_persistent_bottom_keyboard_with_every_feature(self):
        await self.consent()
        text, markup = self.last()
        self.assertIn("القائمة الرئيسية", text)
        self.assertTrue(markup.one_time_keyboard and markup.resize_keyboard)
        got = labels(markup)
        for key in ("btn_status", "btn_positions", "btn_report", "btn_connect", "btn_amount", "btn_strategy", "btn_mode",
                    "btn_resume", "btn_panic", "btn_more", "btn_risk", "btn_settings"):
            self.assertIn(t("ar", key), got)
        for key in ("btn_prices", "btn_why", "btn_lang", "btn_disclaimer", "btn_logout", "btn_activity", "btn_feed"):
            self.assertNotIn(t("ar", key), got)                  # moved into «🧰 المزيد»
        self.assertEqual(len(got), 12)
        await self.tap(t("ar", "btn_more"))
        more = labels(self.last()[1])
        for key in ("btn_prices", "btn_activity", "btn_analytics", "btn_plans",
                    "btn_help", "btn_home"):
            self.assertIn(t("ar", key), more)
        for key in ("btn_why", "btn_support", "btn_logout", "btn_lang", "btn_connect"):     # auto only / plans / settings
            self.assertNotIn(t("ar", key), more)
        await self.tap(t("ar", "btn_settings"))
        settings = labels(self.last()[1])
        for key in ("ntf_trades_on", "ntf_signals_on", "ntf_digest_on", "btn_lang", "btn_disclaimer", "btn_connect"):
            self.assertIn(t("ar", key), settings)
        await self.tap(t("ar", "ntf_trades_on"))
        self.assertIn(t("ar", "ntf_trades_off"), labels(self.last()[1]))

    async def test_no_inline_buttons_anywhere(self):
        await self.consent()
        for key in ("btn_amount", "btn_strategy", "btn_mode", "btn_panic", "btn_logout", "btn_lang", "btn_status", "btn_report"):
            await self.tap(t("ar", key))
            self.assertFalse(hasattr(self.last()[1], "inline_keyboard"), key)

    async def test_every_label_in_every_keyboard_is_routable(self):
        await self.consent()
        L = "ar"
        kbs = [bot.main_kb(self.uid), bot.amount_kb(L), bot.strategy_kb(L), bot.mode_kb(L), bot.lang_kb(L), bot.login_kb(L), bot.more_kb(L), bot.settings_kb(L, self.uid), bot.plans_kb(L), bot.connect_kb(L),
               bot.confirm_kb(L, "btn_yes_panic"), bot.confirm_kb(L, "btn_yes_logout"), bot.confirm_kb(L, "btn_live_yes"), bot.consent_kb(L)]
        for k in kbs:
            for lab in labels(k):
                self.assertIn(lab, bot.LABELS, lab)

    async def test_strategy_screen_lists_all_with_honest_text(self):
        await self.consent()
        await self.tap(t("ar", "btn_strategy"))
        self.assertEqual(labels(self.last()[1]), [t("ar", "grp_auto"), t("ar", "strat_manual"), t("ar", "btn_home")])
        await self.tap(t("ar", "grp_auto"))
        text, markup = self.last()
        self.assertIn("لا توجد طريقة تضمن ربحاً", text)
        self.assertEqual(len(labels(markup)), 5)                              # three Auto paths, single methods, back
        await self.tap(t("ar", "btn_single"))
        text, markup = self.last()
        self.assertIn("يانصيب", text)
        self.assertEqual(len(labels(markup)), 8)                              # seven single methods + back to menu
        self.assertIn("خط أساس تاريخي قبل نموذج المخاطر الحالي", text)       # historical results are not presented as current-engine evidence
        self.assertIn("لا تمثل نتيجة النسخة الجديدة أو وعداً بالعائد", text)
        await self.tap(t("ar", "strat_momentum4h"))
        self.assertEqual(bot.S().user(self.uid)["strategy"], "momentum4h")
        await self.tap(t("ar", "btn_strategy"))
        await self.tap(t("ar", "strat_auto"))
        self.assertEqual(bot.S().user(self.uid)["strategy"], "auto")
        self.assertIn(t("ar", "btn_strategy"), labels(self.last()[1]))      # main keyboard is back
        await self.tap(t("ar", "btn_strategy"))
        await self.tap(t("ar", "btn_single"))
        self.assertIn("لا يبيع أبداً بخسارة", self.last()[0])                 # the patient method states what it does ...
        self.assertIn("لم تبلغه", self.last()[0])                                # ... and its real risk
        await self.tap(t("ar", "strat_patient"))
        self.assertEqual(bot.S().user(self.uid)["strategy"], "patient")

    async def test_amount_buttons_and_custom_amount(self):
        await self.consent()
        await self.tap(t("ar", "btn_amount"))
        self.assertEqual(labels(self.last()[1])[:5], [bot._amt_label(a) for a in config.PRESET_AMOUNTS])
        await self.tap(bot._amt_label(50))
        self.assertEqual(bot.S().user(self.uid)["amount"], 50.0)
        await self.tap(t("ar", "amount_other"))
        self.assertTrue(CTX.user_data.get("await_amount"))
        await self.tap("abc")                                                # invalid keeps waiting
        self.assertTrue(CTX.user_data.get("await_amount"))
        await self.tap("35,5")
        self.assertEqual(bot.S().user(self.uid)["amount"], 35.5)
        await self.tap(t("ar", "amount_other")); await self.tap(t("ar", "btn_cancel"))   # back cancels the typing state
        self.assertFalse(CTX.user_data.get("await_amount"))

    async def test_full_flow_paper(self):
        await self.consent()
        await self.tap(t("ar", "strat_auto"))
        await self.tap(t("ar", "btn_resume"))                                # no amount yet
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        await self.tap(bot._amt_label(50))
        await self.tap(t("ar", "btn_resume"))                                # paper needs no OKX link
        self.assertEqual(bot.S().user(self.uid)["paused"], 0)
        self.assertIn(t("ar", "btn_pause"), labels(self.last()[1]))          # the toggle label flips
        await self.tap(t("ar", "btn_positions")); self.assertIn("لا توجد", self.last()[0])
        await self.tap(t("ar", "btn_report")); self.assertIn("50", self.last()[0])
        await self.tap(t("ar", "btn_why")); self.assertIn("طريقة التداول", self.last()[0])
        await self.tap(t("ar", "btn_pause"))
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)

    async def test_live_is_gated_even_with_the_confirm_button(self):
        await self.consent()
        bot.S().set(self.uid, strategy="trend", amount=20.0, mode="live")
        await self.tap(t("ar", "btn_resume"))
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)                # live needs a linked account
        saved = bot.config.LIVE_ENABLED
        bot.config.LIVE_ENABLED = False                                      # operator kill switch
        try:
            await self.tap(t("ar", "mode_live"))
            self.assertIn("مقفل", self.last()[0])
        finally:
            bot.config.LIVE_ENABLED = saved
        await self.tap(t("ar", "btn_live_yes"))
        self.assertEqual(bot.S().user(self.uid)["mode"], "paper")

    async def test_why_shows_recorded_decision_in_user_language(self):
        await self.consent()
        bot.S().set(self.uid, last_decision="قرار عربي|||english decision")
        await self.tap(t("ar", "btn_why")); self.assertIn("قرار عربي", self.last()[0])
        await self.tap(t("ar", "btn_lang")); await self.tap("English")
        self.assertEqual(bot.S().user(self.uid)["lang"], "en")
        await self.tap(t("en", "btn_why")); self.assertIn("english decision", self.last()[0])

    async def test_panic_and_logout_need_confirmation(self):
        await self.consent()
        bot.S().set(self.uid, paused=0, mode="paper")
        await self.tap(t("ar", "btn_panic"))
        self.assertEqual(bot.S().user(self.uid)["paused"], 0)                # first tap only asks
        self.assertIn(t("ar", "btn_yes_panic"), labels(self.last()[1]))
        await self.tap(t("ar", "btn_cancel"))
        self.assertEqual(bot.S().user(self.uid)["paused"], 0)
        await self.tap(t("ar", "btn_panic")); await self.tap(t("ar", "btn_yes_panic"))
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        await self.tap(t("ar", "btn_logout"))
        self.assertIn(t("ar", "btn_yes_logout"), labels(self.last()[1]))

    async def test_menu_exposes_paid_analytics_without_gating_core_trading(self):
        await self.consent()
        await self.tap(t("ar", "btn_more"))
        got = labels(self.last()[1])
        self.assertIn(t("ar", "btn_analytics"), got)
        self.assertIn(t("ar", "btn_plans"), got)
        # Paid entitlement is separate from trading setup; users can still select paper/live methods.
        await self.tap(t("ar", "btn_strategy"))
        await self.tap(t("ar", "grp_auto"))
        self.assertIn(t("ar", "strat_auto"), labels(self.last()[1]))

    async def test_panic_targets_only_bot_managed_positions_and_keeps_live_mode_for_monitoring(self):
        await self.consent()
        bot.S().set(self.uid, connected=1, mode="live", paused=0)
        bot.S().add_position(self.uid, strategy="trend", inst="BTC-USDT-SWAP", side="long",
                             mode="live", notional=10, contracts=1, entry=100, stop=95,
                             tp=None, reason="managed live")
        called = []
        original = bot.okx.close_managed
        async def close_managed(uid, positions):
            called.append((uid, [p["inst"] for p in positions]))
            return 1, 0
        bot.okx.close_managed = close_managed
        try:
            await bot.cmd_panic(upd(self.uid, self.out), CTX)
        finally:
            bot.okx.close_managed = original
        self.assertEqual(called, [(self.uid, ["BTC-USDT-SWAP"])])
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        self.assertEqual(bot.S().user(self.uid)["mode"], "live")
        self.assertEqual(len(bot.S().open_positions(self.uid)), 1)  # exchange reconciliation still owns final closure

    async def test_panic_remains_available_before_reaccepting_updated_disclaimer(self):
        # An older consent version must not prevent a user from stopping the bot's entries.
        bot.S().set(self.uid, consent_ts=1, consent_ver="older-version", mode="paper", paused=0)
        await bot.cmd_panic(upd(self.uid, self.out), CTX)
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        self.assertIn("توقف فتح الصفقات الجديدة", self.last()[0])

    async def test_logout_is_blocked_until_managed_positions_are_reconciled(self):
        await self.consent()
        bot.S().set(self.uid, connected=1, mode="live", paused=0)
        bot.S().add_position(self.uid, strategy="trend", inst="ETH-USDT-SWAP", side="long",
                             mode="live", notional=10, contracts=1, entry=100, stop=95,
                             tp=None, reason="managed live")
        called = []
        original = bot.okx.logout
        async def logout(uid):
            called.append(uid)
        bot.okx.logout = logout
        try:
            await bot.cmd_logout(upd(self.uid, self.out), CTX)
        finally:
            bot.okx.logout = original
        self.assertEqual(called, [])
        self.assertEqual(bot.S().user(self.uid)["connected"], 1)
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        self.assertIn("صفقة", self.last()[0])

    async def test_free_text_shows_menu_and_unconsented_text_asks_consent(self):
        await bot.on_text(upd(self.uid, self.out, text="hello"), CTX)
        self.assertIn(t("ar", "agree"), labels(self.last()[1]))
        await self.consent()
        await self.tap("hello")
        self.assertIn("القائمة الرئيسية", self.last()[0])

    async def test_prices_button_shows_live_prices(self):
        await self.consent()
        async def fake_ticker(inst): return {"last": 100.0, "open24h": 95.0}
        orig = bot.marketdata.ticker; bot.marketdata.ticker = fake_ticker
        try:
            await self.tap(t("ar", "btn_prices"))
        finally:
            bot.marketdata.ticker = orig
        self.assertIn("BTC", self.last()[0]); self.assertIn("+5.26%", self.last()[0])
        self.assertNotIn("btn_signals", bot.LABELS.values())

    async def test_feed_toggle_and_card_buttons(self):
        await self.consent()
        await self.tap(t("ar", "btn_strategy"))
        await self.tap(t("ar", "strat_manual"))                               # cards belong to manual mode
        self.assertEqual(bot.S().user(self.uid)["strategy"], "manual")
        await self.tap(t("ar", "btn_risk"))
        await self.tap(t("ar", "risk_15"))
        self.assertEqual(bot.S().user(self.uid)["risk_level"], 1.5)
        await self.tap(t("ar", "strat_auto"))
        await self.tap(t("ar", "btn_risk"))
        self.assertIn("يحدد البوت المستوى بنفسه", self.last()[0])
        await self.tap(t("ar", "strat_manual"))
        bot.S().set(self.uid, risk_level=1.0)
        import signals_feed as sf
        card = sf.Card("BTC-USDT-SWAP", 100.0, 3.2, 5, 70.0, 0.5)
        kb = bot.card_kb("ar", card, 0)
        data = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertEqual(data, ["sg:L:BTC-USDT-SWAP", "sg:n:1"])
        self.assertIn("شراء قوي", bot.card_text("ar", card)); self.assertIn("🟢", bot.card_text("ar", card))
        sf._cache.update(ts=__import__("time").time(), cards=[card])
        m = Msg(self.out)
        async def answer(*a, **k): pass
        q = SimpleNamespace(data="sg:n:0", from_user=SimpleNamespace(id=self.uid), message=m, answer=answer)
        up = SimpleNamespace(effective_user=SimpleNamespace(id=self.uid), effective_message=m, effective_chat=SimpleNamespace(id=self.uid), callback_query=q)
        await bot.on_card_button(up, CTX)
        self.assertIn("BTC", self.last()[0])
        q.data = "sg:S:BTC-USDT-SWAP"                                           # side no longer matches the cached card: refused, no trade
        await bot.on_card_button(up, CTX)
        self.assertIn("انتهت صلاحية", self.last()[0]); self.assertEqual(bot.S().open_positions(self.uid), [])

    async def test_info_answers_keep_a_folded_keyboard_folded(self):
        await self.consent()
        await self.tap(t("ar", "btn_status"))
        self.assertIsNone(self.last()[1])                                    # status: no keyboard attached
        await self.tap(t("ar", "btn_amount"))
        self.assertIsNotNone(self.last()[1])                                 # a screen change does send one

    async def test_dashboard_shows_state_settings_and_engine_heartbeat(self):
        await self.consent()
        await self.tap(t("ar", "btn_status"))
        txt = self.last()[0]
        self.assertIn("لوحة البوت", txt); self.assertIn("متوقف", txt); self.assertIn("لم يبدأ", txt)       # never ran yet
        bot.S().set(self.uid, strategy="trend", amount=20.0, paused=0)
        bot.S().meta_set("hb_ts", int(__import__("time").time()) - 5); bot.S().meta_set("hb_ms", 42000)
        await self.tap(t("ar", "btn_status"))
        txt = self.last()[0]
        self.assertIn("يعمل", txt); self.assertIn("🟢", txt); self.assertIn("42", txt); self.assertIn("20 USDT", txt); self.assertIn("الاتجاه", txt)
        bot.S().meta_set("hb_ts", int(__import__("time").time()) - 3600)
        await self.tap(t("ar", "btn_status"))
        self.assertIn("🔴", self.last()[0])                                  # engine silent for an hour is flagged

    async def test_resume_explains_what_happens_and_activity_lists_events(self):
        await self.consent()
        await self.tap(t("ar", "strat_trend")); await self.tap(bot._amt_label(20))
        await self.tap(t("ar", "btn_resume"))
        txt = self.last()[0]
        self.assertIn("ماذا يحدث الآن", txt); self.assertIn("فحص كل", txt)
        await self.tap(t("ar", "btn_activity"))
        txt = self.last()[0]
        self.assertIn("بدء التداول", txt); self.assertIn("اختيار الطريقة", txt)


if __name__ == "__main__":
    unittest.main()
