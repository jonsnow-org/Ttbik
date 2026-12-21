import sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import risk
from backtest.portfolio import (
    CURRENT_AUTO_CORE_WEIGHTS, PRO_AUTO_CANDIDATE_WEIGHTS, EIGHT_HOURS, FUNDING_8H,
    allocate_sleeves, metrics, run_auto_core, _cost_bps, LIQUIDITY_STRESS_PARTICIPATION,
)
from marketdata import Candle
from strategies.base import Signal, Strategy

DAY = 86_400_000
BTC = "BTC-USDT-SWAP"
ETH = "ETH-USDT-SWAP"


def rising_daily(start, n=140, low_volume=False):
    out = []
    for i in range(n):
        close = 100.0 + i * 0.8
        out.append(Candle(start + i * DAY, close - 0.2, close + 1.0,
                          close - 1.0, close, 10.0 if low_volume else 1_000_000.0))
    return out


class OneSignal(Strategy):
    id = "trend"
    instruments = (BTC,)
    bar = "1D"
    risk_per_trade = 0.015
    max_leverage = 3.0
    max_positions = 3

    def __init__(self, signal_index=120):
        self.signal_ts = None
        self.signal_index = signal_index

    def signal_from(self, inst, cs):
        if len(cs) == self.signal_index + 1:
            last = cs[-1]
            return Signal(self.id, inst, "long", last.c, last.c * 0.95,
                          None, "test breakout", last.ts)
        return None

    def exit_for(self, side, entry_ts, entry, cs):
        return False, ""


class TwoSleeves(OneSignal):
    pass


class OtherSleeve(OneSignal):
    id = "lottery"
    instruments = (ETH,)


class PortfolioAllocationTests(unittest.TestCase):
    def test_auto_weights_keep_cash_reserve_and_cap_each_sleeve(self):
        current = allocate_sleeves(["trend", "lottery"], CURRENT_AUTO_CORE_WEIGHTS)
        challenger = allocate_sleeves(["trend", "momentum4h", "lottery"], PRO_AUTO_CANDIDATE_WEIGHTS)
        self.assertLessEqual(sum(current.values()), 0.80 + 1e-9)
        self.assertLessEqual(sum(challenger.values()), 0.80 + 1e-9)
        self.assertTrue(all(v <= 0.50 for v in challenger.values()))
        self.assertEqual(allocate_sleeves([], CURRENT_AUTO_CORE_WEIGHTS), {})

    def test_shared_portfolio_risk_is_not_reset_for_second_sleeve(self):
        start = 1_700_000_000_000 // DAY * DAY
        btc, eth = rising_daily(start), rising_daily(start)
        a, b = OneSignal(), OtherSleeve()
        result = run_auto_core(
            [a, b], {"1D": {BTC: btc, ETH: eth}, "4H": {}},
            allocation=1000.0, start_ts=start, end_ts=start + 140 * DAY,
            weights=CURRENT_AUTO_CORE_WEIGHTS,
        )
        self.assertEqual({t.strategy for t in result.trades}, {"trend", "lottery"})
        used = sum(risk.trade_risk_amount(t.notional, t.entry, t.stop) for t in result.trades)
        # The positions can be held concurrently, but their total initial stop-risk is bounded
        # by the engine's 3% shared portfolio ceiling (the test strategy has no extra risk scale).
        self.assertLessEqual(used, 1000.0 * risk.MAX_PORTFOLIO_RISK_PCT + 1e-6)

    def test_next_open_entry_has_adverse_slippage_and_shared_ledger(self):
        start = 1_700_000_000_000 // DAY * DAY
        rows = rising_daily(start)
        strategy = OneSignal()
        result = run_auto_core([strategy], {"1D": {BTC: rows}, "4H": {}},
                               start_ts=start, end_ts=start + 140 * DAY)
        self.assertEqual(len(result.trades), 1)
        trade = result.trades[0]
        signal_bar = rows[120]
        next_bar = rows[121]
        self.assertGreater(trade.entry, next_bar.o)   # long fills pay adverse spread/impact
        self.assertEqual(trade.entry_ts, signal_bar.ts + DAY)
        self.assertGreater(trade.fees, 0)
        self.assertGreater(trade.exit_ts, trade.entry_ts)
        m = metrics(result)
        self.assertEqual(m["trades"], 1)
        self.assertIn("daily_strategy_correlation", m)

    def test_low_volume_causes_partial_fill_rejection_without_inventing_liquidity(self):
        start = 1_700_000_000_000 // DAY * DAY
        rows = rising_daily(start, low_volume=True)
        result = run_auto_core([OneSignal()], {"1D": {BTC: rows}, "4H": {}},
                               start_ts=start, end_ts=start + 140 * DAY)
        self.assertEqual(result.trades, [])
        self.assertGreater(result.stats["liquidity_rejections"], 0)

    def test_market_impact_uses_the_requested_participation_rate(self):
        start = 1_700_000_000_000 // DAY * DAY
        ref = Candle(start, 100.0, 101.0, 99.0, 100.0, 1_000_000.0)
        normal = _cost_bps(ref, 1000.0, 1_000_000.0, False, 0.01)
        stressed = _cost_bps(ref, 1000.0, 1_000_000.0, False, LIQUIDITY_STRESS_PARTICIPATION)
        self.assertGreater(stressed[1], normal[1])

    def test_severe_liquidity_stress_rejects_unfillable_orders(self):
        start = 1_700_000_000_000 // DAY * DAY
        rows = rising_daily(start)
        result = run_auto_core(
            [OneSignal()], {"1D": {BTC: rows}, "4H": {}},
            start_ts=start, end_ts=start + 140 * DAY,
            participation=LIQUIDITY_STRESS_PARTICIPATION,
        )
        self.assertEqual(result.trades, [])
        self.assertGreater(result.stats["liquidity_rejections"], 0)

    def test_stress_costs_are_stricter_than_base_costs(self):
        start = 1_700_000_000_000 // DAY * DAY
        rows = rising_daily(start)
        data = {"1D": {BTC: rows}, "4H": {}}
        base = run_auto_core([OneSignal()], data, start_ts=start, end_ts=start + 140 * DAY)
        stress = run_auto_core([OneSignal()], data, start_ts=start, end_ts=start + 140 * DAY, stress=True)
        self.assertEqual(len(base.trades), 1)
        self.assertEqual(len(stress.trades), 1)
        self.assertGreater(metrics(stress)["fees"], metrics(base)["fees"])
        self.assertGreater(metrics(stress)["estimated_slippage"], metrics(base)["estimated_slippage"])

    def test_entry_is_rejected_if_next_bar_open_has_crossed_the_stop(self):
        start = 1_700_000_000_000 // DAY * DAY
        rows = rising_daily(start)
        # OneSignal fires on the close of index 120; the next open gaps below its long stop.
        rows[121] = Candle(rows[121].ts, rows[120].c * 0.94,
                           rows[121].h, rows[121].l, rows[121].c, rows[121].vq)
        result = run_auto_core([OneSignal()], {"1D": {BTC: rows}, "4H": {}},
                               start_ts=start, end_ts=start + 140 * DAY)
        self.assertEqual(result.trades, [])
        self.assertEqual(result.stats["stale_signal_rejections"], 1)




class PortfolioFundingAndKillTests(unittest.TestCase):
    def test_funding_uses_utc_eight_hour_settlement_boundaries(self):
        start = 1_700_000_000_000 // DAY * DAY
        rows = rising_daily(start)
        result = run_auto_core([OneSignal()], {"1D": {BTC: rows}, "4H": {}},
                               start_ts=start, end_ts=start + 145 * DAY)
        self.assertEqual(len(result.trades), 1)
        trade = result.trades[0]
        final_ts = rows[-1].ts + DAY
        next_settlement = ((trade.entry_ts // EIGHT_HOURS) + 1) * EIGHT_HOURS
        count = (final_ts - next_settlement) // EIGHT_HOURS + 1
        self.assertAlmostEqual(trade.funding, trade.notional * FUNDING_8H * count, places=6)
        self.assertGreater(count, 0)

    def test_settled_funding_rates_are_signed_by_position_direction(self):
        start = 1_700_000_000_000 // DAY * DAY
        rows = rising_daily(start)
        entry_ts = start + 121 * DAY
        funding_times = {
            entry_ts + 8 * 3_600_000: 0.001,
            entry_ts + 16 * 3_600_000: None,  # missing realizedRate uses a conservative fallback
            entry_ts + 24 * 3_600_000: -0.0005,
        }
        data = {"1D": {BTC: rows}, "4H": {}}
        end_ts = entry_ts + 25 * 3_600_000
        long_result = run_auto_core(
            [OneSignal()], data, start_ts=start, end_ts=end_ts,
            funding_history={BTC: funding_times},
        )
        long_trade = long_result.trades[0]
        self.assertAlmostEqual(long_trade.funding, long_trade.notional * 0.0006, places=6)
        self.assertEqual(long_trade.funding_actual_events, 2)
        self.assertEqual(long_trade.funding_fallback_events, 1)

        class ShortSignal(OneSignal):
            def signal_from(self, inst, cs):
                if len(cs) != self.signal_index + 1:
                    return None
                last = cs[-1]
                return Signal(self.id, inst, "short", last.c, last.c * 1.05,
                              None, "test short", last.ts)

        short_result = run_auto_core(
            [ShortSignal()], data, start_ts=start, end_ts=end_ts,
            funding_history={BTC: funding_times},
        )
        short_trade = short_result.trades[0]
        self.assertAlmostEqual(short_trade.funding, -short_trade.notional * 0.0004, places=6)
        self.assertEqual(short_trade.funding_actual_events, 2)
        self.assertEqual(short_trade.funding_fallback_events, 1)

    def test_portfolio_kill_switch_blocks_all_later_signals(self):
        class CrashAndRetry(Strategy):
            id = "trend"
            instruments = (BTC,)
            bar = "1D"
            risk_per_trade = 0.015
            max_leverage = 3.0
            max_positions = 3

            def signal_from(self, inst, cs):
                if len(cs) not in (121, 123):
                    return None
                last = cs[-1]
                return Signal(self.id, inst, "long", last.c, last.c * 0.99,
                              None, "crash/retry test", last.ts)

            def exit_for(self, *args):
                return False, ""

        start = 1_700_000_000_000 // DAY * DAY
        rows = rising_daily(start)
        # The first signal enters normally; the next candle stays above its stop.
        normal = rows[121]
        rows[121] = Candle(normal.ts, rows[120].c, rows[120].c * 1.02,
                           rows[120].c * 1.005, rows[120].c * 1.01, 1_000_000.0)
        # The following candle gaps deeply below the stop. A second signal appears
        # at that close, but the portfolio kill-switch must suppress the new entry.
        rows[122] = Candle(rows[122].ts, 50.0, 55.0, 45.0, 52.0, 1_000_000.0)
        result = run_auto_core([CrashAndRetry()], {"1D": {BTC: rows}, "4H": {}},
                               start_ts=start, end_ts=start + 140 * DAY)
        self.assertEqual(len(result.trades), 1)
        self.assertIn("stop", result.trades[0].exit_reason)
        self.assertEqual(result.stats["portfolio_kill_halts"], 1)
        self.assertGreater(result.trades[0].pnl, -1000.0)


if __name__ == "__main__":
    unittest.main()
