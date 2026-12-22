import json
import tempfile
import unittest
from pathlib import Path

import strategy_governor
from store import Store


def healthy_book():
    closed = []
    for i in range(120):
        pnl = -0.4 if i % 3 == 0 else 1.0
        closed.append({"trade_id": f"pro:{i}", "net_pnl": pnl, "exit_ts": 1_800_000_000_000 + i * 1000})
    return {
        "allocation": 1000.0,
        "closed": closed,
        "stats": {
            "closed_trade_count": 120,
            "realized_net_pnl_usdt": 64.0,
            "gross_profit_usdt": 80.0,
            "gross_loss_usdt": 16.0,
            "realized_equity_max_drawdown_pct": 2.0,
            "history_basis": "test",
        },
    }


def eligible_policy(now_ms):
    return {
        "schema_version": 1,
        "strategy_id": "momentum4h",
        "historical_eligible": True,
        "generated_ts_ms": now_ms - 1000,
        "source_commit": "test-commit",
    }


class StrategyGovernorTests(unittest.TestCase):
    def test_promotes_only_after_historical_and_forward_evidence(self):
        now = 1_800_000_000_000
        decision = strategy_governor.make_decision(
            eligible_policy(now), True, "historical_gate_passed",
            healthy_book(), now,
        )
        self.assertTrue(decision["active"])
        self.assertEqual(decision["reason"], "automatically_promoted_after_all_gates")
        self.assertGreaterEqual(decision["forward_100"]["trades"], 100)
        self.assertGreaterEqual(decision["recent_50"]["trades"], 50)

    def test_historical_failure_prevents_auto_promotion(self):
        now = 1_800_000_000_000
        decision = strategy_governor.make_decision(
            eligible_policy(now), False, "historical_gate_not_passed",
            healthy_book(), now,
        )
        self.assertFalse(decision["active"])
        self.assertIn("historical_gate_not_passed", decision["reason_details"])

    def test_recent_deterioration_automatically_demotes_active_strategy(self):
        now = 1_800_000_000_000
        book = healthy_book()
        for trade in book["closed"][-50:]:
            trade["net_pnl"] = -1.0
        decision = strategy_governor.make_decision(
            eligible_policy(now), True, "historical_gate_passed",
            book, now, {"active": True},
        )
        self.assertFalse(decision["active"])
        self.assertEqual(decision["reason"], "automatically_demoted_after_evidence_deterioration")
        self.assertIn("recent_50_performance_deteriorated", decision["reason_details"])

    def test_insufficient_forward_sample_does_not_promote(self):
        now = 1_800_000_000_000
        book = healthy_book()
        book["closed"] = book["closed"][-40:]
        decision = strategy_governor.make_decision(
            eligible_policy(now), True, "historical_gate_passed", book, now,
        )
        self.assertFalse(decision["active"])
        self.assertIn("forward_sample_below_100_closed_trades", decision["reason_details"])

    def test_stale_policy_disables_even_a_previously_active_decision(self):
        with tempfile.TemporaryDirectory() as temp:
            policy_path = Path(temp) / "policy.json"
            now = 1_800_000_000_000
            policy_path.write_text(json.dumps({
                "schema_version": 1,
                "strategy_id": "momentum4h",
                "historical_eligible": True,
                "generated_ts_ms": now - strategy_governor.POLICY_MAX_AGE_MS - 1,
            }))
            old_path = strategy_governor.POLICY_PATH
            strategy_governor.POLICY_PATH = policy_path
            try:
                store = Store(Path(temp) / "state.sqlite3")
                store.meta_set(strategy_governor.STATE_KEY, json.dumps({
                    "active": True, "updated_ms": now, "historical_eligible": True,
                }))
                self.assertFalse(strategy_governor.is_active(store, now))
            finally:
                strategy_governor.POLICY_PATH = old_path


if __name__ == "__main__":
    unittest.main()
