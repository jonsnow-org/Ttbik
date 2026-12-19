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
        self.assertEqual(len(markup.inline_keyboard), 3)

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
        self.assertIn("/strategy", self.last())

    async def test_live_resume_needs_link_and_live_mode_is_gated(self):
        await self.consent()
        bot.S().set(self.uid, strategy="trend", amount=20.0, mode="live")
        await bot.cmd_resume(upd(self.uid, self.out), CTX)
        self.assertEqual(bot.S().user(self.uid)["paused"], 1)
        await bot.on_mode(upd(self.uid, self.out, data="mode:live"), CTX)
        self.assertIn("معطل", self.last())                                   # LIVE_ENABLED is false by default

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


if __name__ == "__main__":
    unittest.main()
