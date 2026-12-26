import os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["TELEGRAM_BOT_TOKEN"] = "x"

import analytics
import bot
from store import Store


class _Message:
    def __init__(self):
        self.text = ""

    async def reply_text(self, text, reply_markup=None, **kwargs):
        self.text = text
        return self


class LossReportRegression(unittest.IsolatedAsyncioTestCase):
    def test_summary_exposes_explicit_net_pnl_without_breaking_pnl(self):
        report = analytics.summarize(
            [
                {"id": 1, "exit_ts": 1_700_000_000_000, "pnl": 2.5},
                {"id": 2, "exit_ts": 1_700_000_100_000, "pnl": -0.75},
            ],
            100.0,
        )
        self.assertEqual(report["pnl"], 1.75)
        self.assertEqual(report["net_pnl"], 1.75)
        self.assertEqual(report["trades"], 2)

    def test_empty_summary_has_zero_net_pnl(self):
        report = analytics.summarize([], 0.0)
        self.assertEqual(report["pnl"], 0.0)
        self.assertEqual(report["net_pnl"], 0.0)

    async def test_owner_losses_command_completes_for_empty_live_and_paper_ledgers(self):
        old_store = bot.store
        old_admins = bot.config.ADMIN_IDS
        uid = 87654321
        bot.store = Store(Path(tempfile.mkdtemp()) / "loss-report.sqlite3")
        bot.config.ADMIN_IDS = {uid}
        message = _Message()
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=uid),
            effective_message=message,
        )
        try:
            await bot.cmd_losses(update, SimpleNamespace())
        finally:
            bot.store.close()
            bot.store = old_store
            bot.config.ADMIN_IDS = old_admins

        self.assertIn("تقرير تشخيص الخسائر", message.text)
        self.assertIn("حقيقي Live", message.text)
        self.assertIn("ورقي Paper", message.text)
        self.assertIn("صافي +0.000 USDT", message.text)


if __name__ == "__main__":
    unittest.main()
