import unittest

from marketdata import Candle
from strategies.trend import TrendDonchian

DAY = 86_400_000


def bars(days: int, close: float):
    """Flat history, then `days` daily bars after entry closing at `close` (never breaking the 20-day channel)."""
    old = [Candle(i * DAY, 100, 130, 70, 100, 1.0) for i in range(60)]
    return old + [Candle((60 + i) * DAY, 100, 130, 70, close, 1.0) for i in range(days)]


class StaleTrendExit(unittest.TestCase):
    entry_ts = 60 * DAY + 300_000          # a few minutes after the daily close, like the live bot

    def check(self, side, days, close):
        return TrendDonchian().exit_for(side, self.entry_ts, 100.0, bars(days, close))[0]

    def test_losing_trade_closes_on_the_12th_close_not_before(self):
        self.assertFalse(self.check("long", 11, 95.0))
        self.assertTrue(self.check("long", 12, 95.0))
        self.assertTrue(self.check("short", 12, 105.0))

    def test_winning_trade_is_left_to_the_channel_exit(self):
        self.assertFalse(self.check("long", 40, 105.0))
        self.assertFalse(self.check("short", 40, 95.0))


if __name__ == "__main__":
    unittest.main()
