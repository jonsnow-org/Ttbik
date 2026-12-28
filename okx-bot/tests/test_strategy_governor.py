import json
import tempfile
import unittest
from pathlib import Path

import strategy_governor
from backtest.run import promotion_assessment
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


def strict_candidate_row(year_pfs=None):
    year_pfs = year_pfs or [1.4, 1.5, 1.6, 1.4, 1.35]
    return {
        "years": {2022 + i: {"profit_factor": pf} for i, pf in enumerate(year_pfs)},
        "all": {"trades": 400, "profit_factor": 1.55, "max_drawdown_pct": 14.0, "return_pct": 40.0},
        "all_high_cost": {"profit_factor": 1.25, "return_pct": 25.0},
        "low_liquidity_stress": {"trades": 160, "profit_factor": 1.2, "return_pct": 15.0},
        "late_period_robustness_2025_2026": {"trades": 140, "profit_factor": 1.4, "return_pct": 12.0},
    }


class StrictHistoricalPromotionTests(unittest.TestCase):
    def test_all_strict_historical_gates_pass(self):
        eligible, blockers, checks = promotion_assessment(strict_candidate_row())
        self.assertTrue(eligible)
        self.assertEqual(blockers, [])
        self.assertEqual(checks["annual_years_pf_ge_1_30"], 5)

    def test_legacy_three_of_five_rule_is_not_enough_for_auto_promotion(self):
        eligible, blockers, checks = promotion_assessment(
            strict_candidate_row([1.24, 1.38, 1.79, 1.05, 1.31])
        )
        self.assertFalse(eligible)
        self.assertEqual(checks["annual_years_pf_ge_1_30"], 3)
        self.assertIn("at_least_4_of_5_years_profit_factor_at_least_1_30", blockers)

    def test_low_liquidity_or_holdout_failure_blocks_promotion(self):
        row = strict_candidate_row()
        row["low_liquidity_stress"]["profit_factor"] = 0.98
        eligible, blockers, _ = promotion_assessment(row)
        self.assertFalse(eligible)
        self.assertIn("low_liquidity_stress_profit_factor_at_least_1_15", blockers)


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

    def test_marked_to_market_drawdown_blocks_promotion(self):
        now = 1_800_000_000_000
        book = healthy_book()
        book["max_equity_drawdown_pct"] = 13.0
        decision = strategy_governor.make_decision(
            eligible_policy(now), True, "historical_gate_passed", book, now,
        )
        self.assertFalse(decision["active"])
        self.assertIn("lifetime_marked_equity_drawdown_above_12_pct", decision["reason_details"])

    def test_marked_to_market_deterioration_demotes_active_strategy(self):
        now = 1_800_000_000_000
        book = healthy_book()
        book["max_equity_drawdown_pct"] = 15.1
        decision = strategy_governor.make_decision(
            eligible_policy(now), True, "historical_gate_passed", book, now,
            {"active": True},
        )
        self.assertFalse(decision["active"])
        self.assertIn("lifetime_or_marked_drawdown_above_15_pct", decision["reason_details"])

    def test_insufficient_forward_sample_does_not_promote(self):
        now = 1_800_000_000_000
        book = healthy_book()
        book["closed"] = book["closed"][-40:]
        decision = strategy_governor.make_decision(
            eligible_policy(now), True, "historical_gate_passed", book, now,
        )
        self.assertFalse(decision["active"])
        self.assertIn("forward_sample_below_100_closed_trades", decision["reason_details"])

    def test_audit_snapshot_failure_fails_closed(self):
        now = 1_800_000_000_000
        with tempfile.TemporaryDirectory() as temp:
            policy_path = Path(temp) / "policy.json"
            policy_path.write_text(json.dumps(eligible_policy(now)))
            old_path = strategy_governor.POLICY_PATH
            strategy_governor.POLICY_PATH = policy_path

            class BrokenAuditStore:
                def __init__(self): self.values = {}
                def meta_get(self, key): return self.values.get(key)
                def meta_set(self, key, value): self.values[key] = value
                def record_research_snapshot(self, *args, **kwargs):
                    raise RuntimeError("audit storage unavailable")

            store = BrokenAuditStore()
            try:
                decision = strategy_governor.evaluate(store, healthy_book(), now)
                self.assertFalse(decision["active"])
                self.assertFalse(decision["snapshot_persisted"])
                self.assertEqual(decision["reason"], "evidence_audit_persistence_failed")
                self.assertFalse(json.loads(store.meta_get(strategy_governor.STATE_KEY))["active"])
            finally:
                strategy_governor.POLICY_PATH = old_path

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


    def _probation_decision(self, now, *, state_overrides=None, policy_overrides=None):
        with tempfile.TemporaryDirectory() as temp:
            policy = {
                "schema_version": 1,
                "strategy_id": "momentum4h",
                "historical_eligible": False,
                "blockers": ["2025_2026_holdout_profit_factor_at_least_1_30"],
                "checks": {"holdout_2025_2026": {"profit_factor": 1.2636, "return_pct": 4.8032}},
                "generated_ts_ms": now - 1_000,
                "source_commit": "probation-policy-commit",
            }
            policy.update(policy_overrides or {})
            path = Path(temp) / "policy.json"
            path.write_text(json.dumps(policy))
            state = {
                "strategy_id": "momentum4h",
                "active": False,
                "reason": "awaiting_historical_and_forward_evidence",
                "updated_ms": now - 500,
                "historical_eligible": False,
                "historical_policy_generated_ms": policy["generated_ts_ms"],
                "historical_policy_commit": policy["source_commit"],
                "snapshot_persisted": True,
                "lifetime": {"closed_trades": 0},
            }
            state.update(state_overrides or {})

            class MemoryStore:
                def meta_get(self, key):
                    return json.dumps(state) if key == strategy_governor.STATE_KEY else None

            previous_path = strategy_governor.POLICY_PATH
            strategy_governor.POLICY_PATH = path
            try:
                return strategy_governor.probation_active(MemoryStore(), now)
            finally:
                strategy_governor.POLICY_PATH = previous_path

    def test_probation_requires_successfully_persisted_audit_snapshot(self):
        now = 1_800_000_000_000
        self.assertTrue(self._probation_decision(now))
        self.assertFalse(self._probation_decision(now, state_overrides={"snapshot_persisted": False}))
        self.assertFalse(self._probation_decision(now, state_overrides={"snapshot_persisted": None}))

    def test_probation_requires_state_for_exact_current_policy_version(self):
        now = 1_800_000_000_000
        self.assertFalse(self._probation_decision(
            now, state_overrides={"historical_policy_generated_ms": now - 2_000}
        ))
        self.assertFalse(self._probation_decision(
            now, state_overrides={"historical_policy_commit": "older-policy"}
        ))

    def test_probation_fails_closed_after_forward_lifetime_deterioration(self):
        now = 1_800_000_000_000
        self.assertFalse(self._probation_decision(
            now, state_overrides={"lifetime": {
                "closed_trades": 20, "profit_factor": 0.99, "net_pnl_usdt": 2.0,
            }}
        ))
        self.assertFalse(self._probation_decision(
            now, state_overrides={"lifetime": {
                "closed_trades": 20, "profit_factor": 1.1, "net_pnl_usdt": 0.0,
            }}
        ))

    def test_probation_requires_exactly_the_single_holdout_blocker(self):
        now = 1_800_000_000_000
        self.assertFalse(self._probation_decision(
            now, policy_overrides={"blockers": [
                "2025_2026_holdout_profit_factor_at_least_1_30",
                "low_liquidity_stress_profit_factor_at_least_1_15",
            ]}
        ))
        self.assertFalse(self._probation_decision(
            now, policy_overrides={"checks": {
                "holdout_2025_2026": {"profit_factor": 1.14, "return_pct": 4.8}
            }}
        ))
        self.assertFalse(self._probation_decision(
            now, policy_overrides={"checks": {
                "holdout_2025_2026": {"profit_factor": 1.30, "return_pct": 0.0}
            }}
        ))


if __name__ == "__main__":
    unittest.main()
