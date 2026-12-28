import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import regime  # noqa: E402
import risk  # noqa: E402
from marketdata import Candle  # noqa: E402
from strategies import REGISTRY  # noqa: E402

S = REGISTRY["indicators"]


def bars(closes):
    return [Candle(i * 86_400_000, c, c * 1.01, c * 0.99, c, 1.0) for i, c in enumerate(closes)]


class Indicators(unittest.TestCase):
    def test_signals_once_with_stop_and_target(self):
        closes = [100 - 0.1 * i for i in range(80)]           # falling, then a sharp turn up
        hits = []
        for k in range(1, 30):
            closes.append(closes[-1] * 1.03)
            sig = S.signal_from("BTC-USDT-SWAP", bars(closes))
            if sig:
                hits.append(sig)
        self.assertEqual([h.side for h in hits], ["long"])
        h = hits[0]
        self.assertAlmostEqual((h.tp - h.entry) / (h.entry - h.stop), 3.0)
        self.assertTrue(0.03 - 1e-9 <= (h.entry - h.stop) / h.entry <= 0.15 + 1e-9)

    def test_auto_takes_it_with_a_small_share_and_no_profit_ratchet(self):
        btc = bars([100 + i for i in range(160)])
        d = regime.choose(btc, 0, 0, indicator_signals=2)
        self.assertIn("indicators", d.strategies)
        self.assertLessEqual(d.weights["indicators"], 0.10 + 1e-9)
        self.assertIsNone(risk.lock_rule("indicators"))
        self.assertTrue(set(S.instruments) <= risk.ALLOWED_INSTRUMENTS)

    def test_small_sleeve_can_afford_the_smallest_order_within_the_account_limit(self):
        # 70 USDT account, 5% sleeve: its own 0.75% budget (0.026) is below the 1.23 USDT minimum order with a 4.57% stop
        entry, stop = 100.0, 100.0 * (1 - 0.0457)
        _, why = risk.size_trade(3.5, entry, stop, 0.0075, 3, 1.23)
        self.assertEqual(why, "min_contract_too_risky")
        floor = 70 * risk.MIN_CONTRACT_ACCOUNT_RISK_PCT["momentum4h"]
        notional, why = risk.size_trade(3.5, entry, stop, 0.0075, 3, 1.23, min_contract_budget=floor, min_contract_ceiling=floor)
        self.assertEqual((notional, why), (1.23, "min_contract"))


if __name__ == "__main__":
    unittest.main()
