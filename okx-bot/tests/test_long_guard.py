import unittest

import regime


class LongGuard(unittest.TestCase):
    def test_blocks_only_buys_in_a_btc_downtrend(self):
        for sid in ("copy", "trend", "lottery", "indicators", "volume4h"):
            self.assertTrue(regime.long_guard_blocks(sid, "long", -1))
            self.assertFalse(regime.long_guard_blocks(sid, "short", -1))
            self.assertFalse(regime.long_guard_blocks(sid, "long", 1))
            self.assertFalse(regime.long_guard_blocks(sid, "long", None))   # unknown regime: the older rules decide

    def test_leaves_the_crash_and_value_methods_alone(self):
        for sid in ("deepdip", "patient", "resmom", "unlock"):
            self.assertFalse(regime.long_guard_blocks(sid, "long", -1))
