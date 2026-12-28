import asyncio, os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["TELEGRAM_BOT_TOKEN"] = "x"
import bot, marketdata
from i18n import t
from store import Store
from test_bot_handlers import upd, CTX


class NeverSilent(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        bot.store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.uid, self.out = 91, []
        CTX.user_data.clear()

    async def consent(self):
        await bot.cmd_start(upd(self.uid, self.out), CTX)
        await bot.on_text(upd(self.uid, self.out, text=t("ar", "agree")), CTX)
        self.out.clear()

    async def test_a_crashing_button_still_answers(self):
        await self.consent()
        async def boom(update, ctx): raise RuntimeError("boom")
        old = bot.cmd_positions; bot.cmd_positions = boom
        try:
            await bot.on_text(upd(self.uid, self.out, text=t("ar", "btn_positions")), CTX)
        finally:
            bot.cmd_positions = old
        self.assertEqual(self.out[-1][0], t("ar", "request_failed"))

    async def test_a_hanging_button_is_cut_off_and_answers(self):
        await self.consent()
        async def hang(update, ctx): await asyncio.sleep(30)
        old, old_t = bot.cmd_positions, bot.HANDLER_TIMEOUT_S
        bot.cmd_positions, bot.HANDLER_TIMEOUT_S = hang, 0.2
        try:
            await bot.on_text(upd(self.uid, self.out, text=t("ar", "btn_positions")), CTX)
        finally:
            bot.cmd_positions, bot.HANDLER_TIMEOUT_S = old, old_t
        self.assertEqual(self.out[-1][0], t("ar", "request_slow"))

    async def test_positions_survive_one_slow_price(self):
        await self.consent()
        for inst, px in (("BTC-USDT-SWAP", 100.0), ("PEPE-USDT-SWAP", 0.000005)):
            bot.S().add_position(self.uid, strategy="trend", inst=inst, side="long", mode="paper", notional=10.0, contracts=1.0,
                                 entry=px, stop=px * 0.9, tp=None, reason="t", entry_order_id=inst)
        async def price(inst):
            if inst.startswith("PEPE"):
                await asyncio.sleep(60)
            return 101.0
        old, old_t = marketdata.last_price, bot.PRICE_TIMEOUT_S
        marketdata.last_price, bot.PRICE_TIMEOUT_S = price, 0.2
        try:
            await bot.on_text(upd(self.uid, self.out, text=t("ar", "btn_positions")), CTX)
        finally:
            marketdata.last_price, bot.PRICE_TIMEOUT_S = old, old_t
        text = self.out[-1][0]
        self.assertIn("BTC-USDT-SWAP", text); self.assertIn("PEPE-USDT-SWAP", text)
        self.assertIn("الآن ? USDT", text)                  # the slow one is shown as unknown, the other has its figure
        self.assertIn("+0.10", text)

    async def test_error_handler_is_registered_and_never_raises(self):
        old_token = bot.config.TOKEN
        bot.config.TOKEN = "123456:TEST-TOKEN-NOT-REAL"                  # CI sets no token; building the app only needs a well-formed one
        try:
            app = bot.build_app()
        finally:
            bot.config.TOKEN = old_token
        self.assertTrue(app.error_handlers)
        await bot.on_error(None, SimpleNamespace(error=RuntimeError("x")))      # no update (e.g. a polling error): must not raise


if __name__ == "__main__":
    unittest.main()
