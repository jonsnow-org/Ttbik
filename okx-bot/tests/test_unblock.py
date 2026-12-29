import unittest

import risk


class UnblockTests(unittest.TestCase):
    def test_momentum_counts_only_its_own_positions(self):
        others = [{"strategy": "copy"}] * 6
        self.assertEqual(risk.order_allowed("BTC-USDT-SWAP", 1, risk.open_count(others, "momentum4h"), True, "momentum4h"), (True, "ok"))
        own = [{"strategy": "momentum4h"}] * risk.PRO_MAX_OPEN_POSITIONS
        self.assertEqual(risk.open_count(own, "momentum4h"), risk.PRO_MAX_OPEN_POSITIONS)
        full = [{"strategy": "copy"}] * risk.MAX_OPEN_POSITIONS
        self.assertEqual(risk.open_count(full, "momentum4h"), risk.PRO_MAX_OPEN_POSITIONS)

    def test_a_tiny_sleeve_may_still_buy_the_smallest_contract(self):
        args = dict(allocation=2.3, entry=100.0, stop=96.5, risk_fraction=0.015, leverage=1, min_notional=4.0,
                    min_contract_budget=0.36, min_contract_ceiling=0.36, max_total_notional=50.0)
        self.assertEqual(risk.size_trade(**args), (0.0, "min_contract_too_big"))
        self.assertEqual(risk.size_trade(**args, min_contract_exposure=50.0), (4.0, "min_contract"))
        self.assertEqual(risk.size_trade(**args, open_notional=2.3, min_contract_exposure=50.0), (4.0, "min_contract"))

    def test_the_money_limits_still_apply(self):
        args = dict(allocation=2.3, entry=100.0, stop=80.0, risk_fraction=0.015, leverage=1, min_notional=4.0,
                    min_contract_budget=0.36, min_contract_ceiling=0.36, max_total_notional=50.0)
        self.assertEqual(risk.size_trade(**args, min_contract_exposure=50.0), (0.0, "min_contract_too_risky"))
        self.assertEqual(risk.size_trade(**args, min_contract_exposure=3.0), (0.0, "min_contract_too_big"))


class IdleShareTests(unittest.TestCase):
    def test_a_lone_signal_borrows_the_silent_share_up_to_double(self):
        import regime
        w = {"breakout4h": 0.10, "trend": 0.50, "copy": 0.30}
        out = regime.idle_boost(w, {"breakout4h"})
        self.assertAlmostEqual(out["breakout4h"], 0.20)
        self.assertEqual((out["trend"], out["copy"]), (0.50, 0.30))

    def test_nothing_is_borrowed_when_the_capital_is_in_use(self):
        import regime
        w = {"breakout4h": 0.10, "trend": 0.40, "copy": 0.30}
        self.assertEqual(regime.idle_boost(w, {"breakout4h", "trend", "copy"}), w)

    def test_watched_methods_and_copy_are_never_enlarged(self):
        import regime
        w = {"momentum4h": 0.05, "breakout_alt": 0.05, "copy": 0.30, "indicators": 0.10}
        self.assertEqual(regime.idle_boost(w, set(w)), w)
