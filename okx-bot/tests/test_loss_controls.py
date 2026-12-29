"""Break-even stop and the same-direction cap."""
import unittest

import risk
from marketdata import Candle

H4 = 14_400_000


def bar(ts, h, l):
    return Candle(ts, 100.0, h, l, 100.0, 1.0)


class BreakevenTests(unittest.TestCase):
    def test_moves_only_after_a_later_bar_gained_the_initial_risk(self):
        level = lambda cs, side="long", stop=95.0, sid="breakout4h": risk.breakeven_level(sid, side, 100.0, stop, H4, cs)
        self.assertIsNone(level([bar(H4, 104.9, 99)]))
        self.assertGreater(level([bar(H4, 105.0, 99)]), 100.0)
        self.assertIsNone(level([bar(0, 120.0, 99)]))                       # a high from before the entry does not count
        self.assertLess(level([bar(H4, 101, 95.0)], side="short", stop=105.0), 100.0)
        self.assertIsNone(level([bar(H4, 200.0, 99)], sid="copy"))          # copy follows its leader: untouched

    def test_cap_is_eight(self):
        self.assertEqual(risk.MAX_SAME_SIDE_POSITIONS, 8)
        self.assertNotIn("grid", risk.SIGNAL_METHODS)


if __name__ == "__main__":
    unittest.main()
