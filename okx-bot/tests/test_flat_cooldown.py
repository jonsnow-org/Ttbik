import unittest

import protections
from protections import HOUR

NOW = 1_000_000 * HOUR


def closed(pnl, reason, hours_ago=3, notional=20.0):
    return [{"inst": "ETH-USDT-SWAP", "pnl": pnl, "notional": notional, "reason_close": reason, "exit_ts": NOW - hours_ago * HOUR}]


def check(rows):
    return protections.check(rows, 0, "ETH-USDT-SWAP", 70.0, NOW)


class FlatCooldownTests(unittest.TestCase):
    def test_a_break_even_close_blocks_the_coin_only_briefly(self):
        self.assertEqual(check(closed(-0.03, "lead trader closed")), (True, "ok"))
        self.assertEqual(check(closed(-0.03, "lead trader closed", hours_ago=1)), (False, "prot_cooldown"))

    def test_a_real_loss_or_a_stop_still_blocks_for_a_day(self):
        self.assertEqual(check(closed(-0.40, "lead trader closed")), (False, "prot_cooldown"))
        self.assertEqual(check(closed(-0.03, "stop loss")), (False, "prot_cooldown"))
        self.assertEqual(check(closed(-0.03, "lead trader closed", notional=0)), (False, "prot_cooldown"))
