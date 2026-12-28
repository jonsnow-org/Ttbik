import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import labels  # noqa: E402


class Labels(unittest.TestCase):
    def test_codes_become_words(self):
        for code in ("copy:9FFF:123", "lead trader closed", "trailing stop 2.5xATR from the best close", "card:trend",
                     "close below the 20-day low", "still losing after 12 days", "daily indicator consensus"):
            out = labels.reason("ar", code)
            self.assertNotEqual(out, code)
            self.assertNotRegex(out, r"copy:|card:|trailing|close |losing")
        self.assertEqual(labels.reason("ar", "something new"), "something new")
        self.assertEqual(labels.detail("ar", "BTC-USDT-SWAP long pnl=0.0800 lead trader closed"),
                         "BTC شراء +0.08 USDT أغلقها المتداول المنسوخ")


if __name__ == "__main__":
    unittest.main()
