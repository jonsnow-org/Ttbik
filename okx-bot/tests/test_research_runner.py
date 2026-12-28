import sys
from pathlib import Path
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backtest.run import (
    TrendWide,
    asset_daily_consensus_gate, data_universe_by_bar, stress_entry_acceptance_pct,
    execution_cost_stress_increase_pct, MomentumBTCETH, Momentum4HCore, MomentumAltcoins,
)
from marketdata import Candle
from strategies.lottery import BreakoutLottery
from strategies.momentum import TimeSeriesMomentum4H
from strategies.trend import TrendDonchian




class MultiTimeframeMomentumGateTests(unittest.TestCase):
    @staticmethod
    def rising_daily(n=150):
        rows = []
        for i in range(n):
            close = 100.0 + 0.8 * i
            ts = i * 86_400_000
            rows.append(Candle(ts, close - 0.2, close + 0.5, close - 0.5, close, 10_000.0))
        return rows

    @staticmethod
    def flat_daily(n=150):
        rows = []
        for i in range(n):
            ts = i * 86_400_000
            rows.append(Candle(ts, 100.0, 100.2, 99.8, 100.0, 10_000.0))
        return rows

    @staticmethod
    def volatility_history():
        rows = []
        close = 100.0
        for i in range(160):
            # Low-volatility reference, then a high-volatility recent shock.
            step = 0.001 if i < 130 else (0.025 if i % 2 else -0.023)
            nxt = close * (1.0 + step)
            ts = i * 14_400_000
            rows.append(Candle(ts, close, max(close, nxt), min(close, nxt), nxt, 10_000.0))
            close = nxt
        return rows

    def test_daily_alignment_uses_only_fully_closed_coin_candles(self):
        from backtest.run import asset_daily_consensus_gate
        daily = self.rising_daily()
        future = self.rising_daily(151)
        future[-1] = Candle(daily[-1].ts + 86_400_000, 1.0, 10_000.0, 1.0, 10_000.0, 10_000.0)
        strat = Momentum4HCore()
        sig = SimpleNamespace(inst="BTC-USDT-SWAP", side="long")
        gate = asset_daily_consensus_gate({"BTC-USDT-SWAP": future}, timestamp_is_decision=True)
        allowed, scale = gate(strat, sig, daily[-1].ts + 86_400_000, [])
        self.assertTrue(allowed)
        self.assertEqual(scale, 1.0)

    def test_daily_alignment_rejects_neutral_and_opposite_coin_trends(self):
        from backtest.run import asset_daily_consensus_gate
        sig = SimpleNamespace(inst="BTC-USDT-SWAP", side="long")
        gate_neutral = asset_daily_consensus_gate({"BTC-USDT-SWAP": self.flat_daily()}, timestamp_is_decision=True)
        self.assertFalse(gate_neutral(Momentum4HCore(), sig, 150 * 86_400_000, [])[0])
        falling = [Candle(i * 86_400_000, 250 - i, 251 - i, 249 - i, 250 - i, 10_000.0) for i in range(150)]
        gate_down = asset_daily_consensus_gate({"BTC-USDT-SWAP": falling}, timestamp_is_decision=True)
        self.assertFalse(gate_down(Momentum4HCore(), sig, 150 * 86_400_000, [])[0])

    def test_volatility_dampening_never_increases_risk_and_reduces_after_shock(self):
        from backtest.run import asset_daily_consensus_gate
        daily = self.rising_daily()
        four_hour = self.volatility_history()
        gate = asset_daily_consensus_gate(
            {"BTC-USDT-SWAP": daily}, {"BTC-USDT-SWAP": four_hour},
            volatility_dampen=True, timestamp_is_decision=True,
        )
        sig = SimpleNamespace(inst="BTC-USDT-SWAP", side="long")
        allowed, scale = gate(Momentum4HCore(), sig, daily[-1].ts + 86_400_000, four_hour)
        self.assertTrue(allowed)
        self.assertGreaterEqual(scale, 0.35)
        self.assertLess(scale, 1.0)
        self.assertLessEqual(scale, 1.0)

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

    def test_wide_trend_research_keeps_the_trend_rule_and_only_widens_the_universe(self):
        wide, base = TrendWide(), TrendDonchian()
        self.assertEqual(wide.id, base.id)
        for attr in ("bar", "risk_per_trade", "max_leverage", "max_positions", "ENTRY_N", "EXIT_N", "ATR_N", "STOP_K", "BEAR_ENTRY_N"):
            self.assertEqual(getattr(wide, attr), getattr(base, attr), attr)
        self.assertTrue(set(base.instruments) < set(wide.instruments))
        self.assertEqual(len(wide.instruments), 10)
        self.assertTrue(set(wide.instruments).issubset(set(data_universe_by_bar()["1D"])))
        import strategies
        self.assertIs(type(strategies.REGISTRY["trend"]), TrendDonchian)   # research class never reaches live trading

    def test_every_standalone_candidate_asset_is_downloaded_at_its_own_bar(self):
        universe = data_universe_by_bar()
        self.assertIn("XRP-USDT-SWAP", universe["1D"])
        self.assertIn("XRP-USDT-SWAP", universe["4H"])
        self.assertIn("ETH-USDT-SWAP", universe["1D"])
        self.assertIn("ETH-USDT-SWAP", universe["4H"])


if __name__ == "__main__":
    unittest.main()
