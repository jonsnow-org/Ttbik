import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import okx_client  # noqa: E402
import reports  # noqa: E402
from store import Store  # noqa: E402


def ms(*a):
    return int(datetime(*a, tzinfo=timezone.utc).timestamp() * 1000)


class Reports(unittest.IsolatedAsyncioTestCase):
    async def test_week_and_month_are_sent_once_with_balances(self):
        store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        store.user(1)
        store.set(1, amount=70.0, mode="live", connected=1, lang="ar", strategy="auto")
        for pnl, ts in ((0.50, ms(2026, 12, 22)), (-0.20, ms(2026, 12, 23))):
            pid = store.add_position(1, strategy="trend", inst="BTC-USDT-SWAP", side="long", mode="live", notional=5.0,
                                     contracts=1, entry=100, stop=90, tp=None, reason="x")
            store.close_position(pid, 101, pnl, "time stop")
            store._db.execute("UPDATE positions SET exit_ts=? WHERE id=?", (ts, pid)); store._db.commit()
        store.meta_set("report:week:1", "2026-12-21|69.5000")
        sent = []

        async def notify(uid, text):
            sent.append(text)

        async def bal(uid):
            return {"available": 60.0, "equity": 69.8}

        real, okx_client.usdt_balance = okx_client.usdt_balance, bal
        try:
            await reports.send_due(store, notify, [store.user(1)], ms(2026, 12, 28, 5))
            self.assertFalse([x for x in sent if "الأسبوعي (" in x])          # before the sending hour
            await reports.send_due(store, notify, [store.user(1)], ms(2026, 12, 28, 7))
            await reports.send_due(store, notify, [store.user(1)], ms(2026, 12, 28, 8))
        finally:
            okx_client.usdt_balance = real
        weekly = [x for x in sent if "التقرير الأسبوعي (" in x]
        self.assertEqual(len(weekly), 1)
        for part in ("21/12 – 27/12", "69.50 USDT", "69.80 USDT", "70.00 USDT", "70.30 USDT", "+0.50", "-0.20", "+0.30"):
            self.assertIn(part, weekly[0])


if __name__ == "__main__":
    unittest.main()
