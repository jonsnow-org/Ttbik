import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import protections as pr

H = pr.HOUR
NOW = 10_000 * H


def pos(inst="BTC-USDT-SWAP", ago_h=1, pnl=-1.0, reason="stop loss"):
    return {"inst": inst, "exit_ts": NOW - ago_h * H, "pnl": pnl, "reason_close": reason}


class ProtectionTests(unittest.TestCase):
    def test_clean_history_allows(self):
        self.assertEqual(pr.check([], 0, "BTC-USDT-SWAP", 100, NOW), (True, "ok"))

    def test_two_stops_pause_everything_then_release(self):
        c = [pos("ETH-USDT-SWAP", 2), pos("SOL-USDT-SWAP", 3)]
        self.assertEqual(pr.check(c, 0, "BTC-USDT-SWAP", 100, NOW), (False, "prot_stoploss"))
        self.assertEqual(pr.check(c, 0, "BTC-USDT-SWAP", 100, NOW + 9 * H)[1], "prot_stoploss")    # still inside 12h of the last stop
        self.assertEqual(pr.check(c, 0, "BTC-USDT-SWAP", 100, NOW + 11 * H), (True, "ok"))        # released

    def test_take_profit_closes_do_not_count_as_stops(self):
        c = [pos("ETH-USDT-SWAP", 2, 2, "take profit"), pos("SOL-USDT-SWAP", 3, 2, "take profit")]
        self.assertTrue(pr.check(c, 0, "BTC-USDT-SWAP", 100, NOW)[0])

    def test_exchange_close_with_loss_counts_as_stop(self):
        c = [pos("ETH-USDT-SWAP", 2, -1, "closed on exchange"), pos("SOL-USDT-SWAP", 3, -1, "closed on exchange")]
        self.assertEqual(pr.check(c, 0, "BTC-USDT-SWAP", 100, NOW)[1], "prot_stoploss")

    def test_drawdown_over_8_percent_pauses(self):
        c = [pos("ETH-USDT-SWAP", 5, 3, "take profit"), pos("SOL-USDT-SWAP", 30, -9.5, "trend exit")]
        self.assertEqual(pr.check(c, 0, "BTC-USDT-SWAP", 100, NOW), (False, "prot_drawdown"))
        self.assertTrue(pr.check([pos(ago_h=30, pnl=-5, reason="trend exit")], 0, "BTC-USDT-SWAP", 100, NOW)[0])     # 5% is fine

    def test_cooldown_is_per_instrument(self):
        c = [pos("BTC-USDT-SWAP", 5, -2, "stop loss")]
        self.assertEqual(pr.check(c, 0, "BTC-USDT-SWAP", 100, NOW), (False, "prot_cooldown"))
        self.assertTrue(pr.check(c, 0, "ETH-USDT-SWAP", 100, NOW)[0])
        self.assertTrue(pr.check(c, 0, "BTC-USDT-SWAP", 100, NOW + 20 * H)[0])

    def test_winning_close_has_a_short_cooldown(self):
        c = [pos("ETH-USDT-SWAP", 1, 0.0291, "lead trader closed")]
        self.assertEqual(pr.check(c, 0, "ETH-USDT-SWAP", 65, NOW), (False, "prot_cooldown"))      # inside 2h
        self.assertTrue(pr.check(c, 0, "ETH-USDT-SWAP", 65, NOW + 1.5 * H)[0])                   # released after 2h
        c = [pos("ETH-USDT-SWAP", 5, 0.0291, "lead trader closed")]
        self.assertTrue(pr.check(c, 0, "ETH-USDT-SWAP", 65, NOW)[0])

    def test_losing_close_keeps_the_full_cooldown(self):
        c = [pos("ETH-USDT-SWAP", 5, -0.2, "stop loss")]
        self.assertEqual(pr.check(c, 0, "ETH-USDT-SWAP", 65, NOW), (False, "prot_cooldown"))
        self.assertEqual(pr.check(c, 0, "ETH-USDT-SWAP", 65, NOW + 18 * H), (False, "prot_cooldown"))
        self.assertTrue(pr.check(c, 0, "ETH-USDT-SWAP", 65, NOW + 19.5 * H)[0])
        breakeven = [pos("ETH-USDT-SWAP", 5, 0.0, "lead trader closed")]
        self.assertEqual(pr.check(breakeven, 0, "ETH-USDT-SWAP", 65, NOW), (False, "prot_cooldown"))

    def test_low_profit_pair_locked(self):
        c = [pos("DOGE-USDT-SWAP", a, -0.3, "trend exit") for a in (26, 40, 60)]
        self.assertEqual(pr.check(c, 0, "DOGE-USDT-SWAP", 100, NOW), (False, "prot_lowprofit"))

    def test_frequency_cap(self):
        self.assertEqual(pr.check([], 6, "BTC-USDT-SWAP", 100, NOW), (False, "prot_frequency"))
        self.assertTrue(pr.check([], 5, "BTC-USDT-SWAP", 100, NOW)[0])


if __name__ == "__main__":
    unittest.main()
