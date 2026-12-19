import os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["TELEGRAM_BOT_TOKEN"] = "x"
import bot, config
from store import Store


class Msg:
    def __init__(self, out): self.out, self.text = out, ""
    async def reply_text(self, text, reply_markup=None): self.out.append((text, reply_markup))


def upd(uid, out, data=None, text=""):
    m = Msg(out); m.text = text
    q = None
    if data is not None:
        async def answer(*a, **k): out.append(("<answer>", a))
        q = SimpleNamespace(data=data, from_user=SimpleNamespace(id=uid), message=m, answer=answer)
    return SimpleNamespace(effective_user=SimpleNamespace(id=uid), effective_message=m, effective_chat=SimpleNamespace(id=uid), callback_query=q)


CTX = SimpleNamespace(user_data={}, application=None)


class HandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        bot.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.uid = 77
        self.out = []

    def last(self): return [o for o in self.out if o[0] != "<answer>"][-1][0]

    async def consent(self):
        await bot.cmd_start(upd(self.uid, self.out), CTX)
        await bot.on_consent(upd(self.uid, self.out, data="consent:yes"), CTX)

    async def test_commands_need_consent(self):
        await bot.cmd_strategy(upd(self.uid, self.out), CTX)
        self.assertIn("/start", self.last())

    async def test_strategy_menu_lists_all_with_honest_text(self):
        await self.consent()
        await bot.cmd_strategy(upd(self.uid, self.out), CTX)
        text, markup = [o for o in self.out if o[0] != "<answer>"][-1]
        self.assertIn("يانصيب", text); self.assertIn("لا توجد طريقة تضمن ربحاً", text)
        self.assertEqual(len(markup.inline_keyboard), 4)                     # 3 methods + the home button

    async def test_full_flow_paper(self):
        await self.consent()
        await bot.on_strategy(upd(self.uid, self.out, data="st:auto"), CTX)
        self.assertEqual(bot.S().user(self.uid)["strategy"], "auto")
        await bot.cmd_resume(upd(self.uid, self.out), CTX)                  # no amount yet
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        await bot._apply_amount(upd(self.uid, self.out), self.uid, 50.0)
        await bot.cmd_resume(upd(self.uid, self.out), CTX)                  # paper needs no OKX link
        self.assertEqual(bot.S().user(self.uid)["paused"], 0)
        await bot.cmd_positions(upd(self.uid, self.out), CTX)
        self.assertIn("No open", self.last()) if bot.S().user(self.uid)["lang"] == "en" else self.assertIn("لا توجد", self.last())
        await bot.cmd_report(upd(self.uid, self.out), CTX)
        self.assertIn("50", self.last())
        await bot.cmd_why(upd(self.uid, self.out), CTX)
        self.assertIn("طريقة التداول", self.last())                          # tells the user which button to press

    async def test_live_resume_needs_link_and_live_mode_is_gated(self):
        await self.consent()
        bot.S().set(self.uid, strategy="trend", amount=20.0, mode="live")
        await bot.cmd_resume(upd(self.uid, self.out), CTX)
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        await bot.on_mode(upd(self.uid, self.out, data="mode:live"), CTX)
        self.assertIn("معطل", self.last())                                   # LIVE_ENABLED is false by default
        await bot.on_live_confirm(upd(self.uid, self.out, data="live:yes"), CTX)   # even the confirm button cannot bypass the gates
        self.assertEqual(bot.S().user(self.uid)["mode"], "paper")

    async def test_why_shows_recorded_decision(self):
        await self.consent()
        bot.S().set(self.uid, last_decision="قرار عربي|||english decision")
        await bot.cmd_why(upd(self.uid, self.out), CTX)
        self.assertIn("قرار عربي", self.last())
        bot.S().set(self.uid, lang="en")
        await bot.cmd_why(upd(self.uid, self.out), CTX)
        self.assertIn("english decision", self.last())

    async def test_panic_pauses_and_goes_paper(self):
        await self.consent()
        bot.S().set(self.uid, paused=0, mode="live")
        await bot.cmd_panic(upd(self.uid, self.out), CTX)
        u = bot.S().user(self.uid)
        self.assertEqual((u["paused"], u["mode"]), (1, "paper"))


    # ---------- menu (no typed commands) ----------
    def buttons(self, markup):
        return [b.callback_data for row in markup.inline_keyboard for b in row]

    async def test_menu_after_consent_has_every_feature_as_a_button(self):
        await self.consent()
        text, markup = [o for o in self.out if o[0] != "<answer>"][-1]
        self.assertIn("القائمة الرئيسية", text)
        data = self.buttons(markup)
        for a in ("connect", "amount", "strategy", "mode", "toggle", "status", "positions", "report", "why", "panic", "lang", "disclaimer", "logout"):
            self.assertIn("m:" + a, data)

    async def test_free_text_shows_menu(self):
        await self.consent()
        n = len(self.out)
        await bot.on_text(upd(self.uid, self.out, text="hello"), CTX)
        self.assertGreater(len(self.out), n)
        self.assertIn("m:status", self.buttons([o for o in self.out if o[0] != "<answer>"][-1][1]))

    async def test_menu_buttons_dispatch_and_home_button_is_attached(self):
        await self.consent()
        await bot.on_menu(upd(self.uid, self.out, data="m:strategy"), CTX)
        text, markup = [o for o in self.out if o[0] != "<answer>"][-1]
        self.assertIn("يانصيب", text)
        self.assertIn("st:auto", self.buttons(markup))
        self.assertIn("m:home", self.buttons(markup))
        await bot.on_menu(upd(self.uid, self.out, data="m:amount"), CTX)
        self.assertIn("amt:50", self.buttons([o for o in self.out if o[0] != "<answer>"][-1][1]))
        await bot.on_menu(upd(self.uid, self.out, data="m:status"), CTX)
        self.assertIn("m:home", self.buttons([o for o in self.out if o[0] != "<answer>"][-1][1]))

    async def test_toggle_button_pauses_and_resumes(self):
        await self.consent()
        bot.S().set(self.uid, strategy="trend", amount=20.0, paused=0)
        await bot.on_menu(upd(self.uid, self.out, data="m:toggle"), CTX)
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        await bot.on_menu(upd(self.uid, self.out, data="m:toggle"), CTX)
        self.assertEqual(bot.S().user(self.uid)["paused"], 0)

    async def test_panic_and_logout_need_confirmation(self):
        await self.consent()
        bot.S().set(self.uid, paused=0, mode="paper")
        await bot.on_menu(upd(self.uid, self.out, data="m:panic"), CTX)
        self.assertEqual(bot.S().user(self.uid)["paused"], 0)                # first press only asks
        self.assertIn("m:panic_yes", self.buttons([o for o in self.out if o[0] != "<answer>"][-1][1]))
        await bot.on_menu(upd(self.uid, self.out, data="m:panic_yes"), CTX)
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        await bot.on_menu(upd(self.uid, self.out, data="m:logout"), CTX)
        self.assertIn("m:logout_yes", self.buttons([o for o in self.out if o[0] != "<answer>"][-1][1]))

    async def test_menu_without_consent_asks_for_consent(self):
        await bot.on_menu(upd(self.uid, self.out, data="m:status"), CTX)
        self.assertIn("consent:yes", self.buttons([o for o in self.out if o[0] != "<answer>"][-1][1]))


if __name__ == "__main__":
    unittest.main()
