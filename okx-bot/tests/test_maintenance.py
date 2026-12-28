import asyncio
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import okx_client
from store import Store


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.store = Store(self.dir / "t.sqlite3")

    def test_prunes_old_audit_once_a_day_and_writes_a_backup(self):
        day_ms = 86_400_000
        now_ms = (int(time.time() * 1000) // day_ms) * day_ms + 12 * 3_600_000  # anchor at noon UTC; +1 h must remain same day
        self.store.log(1, "fresh", "x")
        with self.store._lock:
            self.store._db.execute("INSERT INTO audit(ts, tg_id, event, detail) VALUES(?,?,?,?)",
                                   (int(now_ms / 1000) - 200 * 86_400, 1, "ancient", ""))
            self.store._db.commit()
        self.assertTrue(self.store.maintenance(now_ms))
        events = [r["event"] for r in self.store.recent_audit(1, 50)]
        self.assertIn("fresh", events); self.assertNotIn("ancient", events)
        backup = self.dir / "t.sqlite3.bak"
        self.assertTrue(backup.exists())
        copy = sqlite3.connect(str(backup))
        self.assertEqual(copy.execute("SELECT COUNT(*) FROM audit WHERE event='fresh'").fetchone()[0], 1)
        copy.close()
        self.assertFalse(self.store.maintenance(now_ms + 3600_000))          # same UTC day: no second run

    def test_database_uses_wal(self):
        self.assertEqual(self.store._db.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")


class EnvTests(unittest.TestCase):
    def test_okx_subprocess_never_sees_the_bots_secrets(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "t", "WEBHOOK_SECRET": "s", "SOME_API_KEY": "k", "PATH": "/usr/bin"}):
            env = okx_client._env(123456)
        for k in ("TELEGRAM_BOT_TOKEN", "WEBHOOK_SECRET", "SOME_API_KEY"):
            self.assertNotIn(k, env)
        self.assertIn("PATH", env)
        self.assertTrue(env["HOME"].endswith("123456"))


if __name__ == "__main__":
    unittest.main()
