import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backtest.run import (
    data_universe_by_bar, stress_entry_acceptance_pct, execution_cost_stress_increase_pct,
    MomentumBTCETH, Momentum4HCore, MomentumAltcoins,
)
from strategies.lottery import BreakoutLottery
from strategies.momentum import TimeSeriesMomentum4H
from strategies.trend import TrendDonchian


class LiquidityAcceptanceMetricTests(unittest.TestCase):
    def test_rejected_entries_are_included_in_stress_acceptance_denominator(self):
        self.assertEqual(stress_entry_acceptance_pct({"trades": 834, "liquidity_rejections": 16}), 98.12)

    def test_empty_stress_scenario_has_zero_acceptance(self):
        self.assertEqual(stress_entry_acceptance_pct({"trades": 0, "liquidity_rejections": 0}), 0.0)


class ExecutionCostStressMetricTests(unittest.TestCase):
    def test_execution_cost_increase_includes_fees_and_slippage(self):
        baseline = {"fees": 4.0, "estimated_slippage": 6.0}
        stressed = {"fees": 6.0, "estimated_slippage": 11.0}
        self.assertEqual(execution_cost_stress_increase_pct(baseline, stressed), 70.0)

    def test_missing_baseline_cost_does_not_claim_a_stress_increase(self):
        self.assertEqual(execution_cost_stress_increase_pct({}, {"fees": 3.0}), 0.0)


class ResearchDataUniverseTests(unittest.TestCase):
    def test_portfolio_universe_includes_meme_daily_and_pro_four_hour_assets(self):
        universe = data_universe_by_bar()
        meme = set(BreakoutLottery().instruments)
        trend = set(TrendDonchian().instruments)
        pro = set(TimeSeriesMomentum4H().instruments)

        self.assertTrue(meme.issubset(set(universe["1D"])))
        self.assertTrue(trend.issubset(set(universe["1D"])))
        self.assertTrue(pro.issubset(set(universe["4H"])))
        self.assertNotIn("PEPE-USDT-SWAP", universe["4H"])
        self.assertIn("BTC-USDT-SWAP", universe["1D"])
        self.assertIn("BTC-USDT-SWAP", universe["4H"])
        self.assertTrue(set(MomentumBTCETH().instruments).issubset(set(universe["1D"])))
        self.assertTrue(set(Momentum4HCore().instruments).issubset(set(universe["4H"])))
        self.assertTrue(set(MomentumAltcoins().instruments).issubset(set(universe["1D"])))
        self.assertFalse(set(MomentumAltcoins().instruments) & set(TrendDonchian().instruments))

    def test_every_standalone_candidate_asset_is_downloaded_at_its_own_bar(self):
        universe = data_universe_by_bar()
        self.assertIn("XRP-USDT-SWAP", universe["1D"])
        self.assertIn("XRP-USDT-SWAP", universe["4H"])
        self.assertIn("ETH-USDT-SWAP", universe["1D"])
        self.assertIn("ETH-USDT-SWAP", universe["4H"])


if __name__ == "__main__":
    unittest.main()
