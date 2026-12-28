import os, sys, tempfile, time, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["TELEGRAM_BOT_TOKEN"] = "x"
import bot, config, engine, plan
from i18n import t
from store import Store
from test_bot_handlers import upd, CTX, labels

OWNER, USER = 1, 92


class PaidPlan(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        bot.store = Store(Path(tempfile.mkdtemp()) / "p.sqlite3")
        self.out = []
        CTX.user_data.clear()
        self.admins = mock.patch.object(config, "ADMIN_IDS", {OWNER})
        self.admins.start()
        self.addCleanup(self.admins.stop)

    def test_who_is_locked(self):
        s = bot.S()
        self.assertTrue(plan.locked(s, USER, True))
        self.assertFalse(plan.locked(s, USER, False))               # paper is free
        self.assertFalse(plan.locked(s, OWNER, True))               # the owner never pays
        s.activate_star_subscription(USER, "c1", bot.QUANT_PRO_PAYLOAD, "XTR", plan.STARS)
        self.assertFalse(plan.locked(s, USER, True))
        with mock.patch.object(config, "ADMIN_IDS", set()):          # no owner configured: lock nothing
            self.assertFalse(plan.locked(s, 555, True))

    async def tap(self, label, sent=None):
        u = upd(USER, self.out, text=label)
        if sent:
            u.effective_message.date = sent
        await bot.on_text(u, CTX)

    async def consent(self):
        await bot.cmd_start(upd(USER, self.out), CTX)
        await self.tap(t("ar", "agree"))

    async def test_menu_shows_only_what_applies(self):
        await self.consent()
        got = labels(bot.main_kb(USER))
        self.assertIn(t("ar", "btn_connect"), got)
        bot.S().set(USER, connected=1, strategy="auto_smart")
        got = labels(bot.main_kb(USER))
        self.assertNotIn(t("ar", "btn_connect"), got)
        self.assertNotIn(t("ar", "btn_risk"), got)
        u = bot.S().user(USER)
        self.assertIn(t("ar", "btn_why"), labels(bot.more_kb("ar", u)))
        self.assertIn(t("ar", "btn_logout"), labels(bot.settings_kb("ar", USER)))     # relinking: log out, then link

    async def test_a_late_tap_is_ignored_but_stop_all_is_not(self):
        await self.consent()
        old = datetime.now(timezone.utc) - timedelta(minutes=10)
        before = len(self.out)
        await self.tap(t("ar", "btn_status"), sent=old)
        self.assertEqual(len(self.out), before)
        await self.tap(t("ar", "btn_yes_panic"), sent=old)
        self.assertGreater(len(self.out), before)


if __name__ == "__main__":
    unittest.main()
