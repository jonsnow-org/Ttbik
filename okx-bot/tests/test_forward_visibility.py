import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "x")

import bot
import exit_ml_forward
import strategy_governor
from store import Store


class ResearchReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "report.sqlite3")
        self.now = 1_798_205_800_000
        self.old_policy_path = strategy_governor.POLICY_PATH
        self.policy_path = Path(self.temp.name) / "policy.json"
        strategy_governor.POLICY_PATH = self.policy_path
        self.addCleanup(setattr, strategy_governor, "POLICY_PATH", self.old_policy_path)

    def write_probation_policy(self):
        self.policy_path.write_text(json.dumps({
            "schema_version": 1,
            "strategy_id": "momentum4h",
            "historical_eligible": False,
            "blockers": ["2025_2026_holdout_profit_factor_at_least_1_30"],
            "checks": {"holdout_2025_2026": {"trades": 324, "profit_factor": 1.2636, "return_pct": 4.8039}},
            "generated_ts_ms": self.now - 60_000,
            "source_commit": "test",
        }))
        self.store.meta_set(strategy_governor.STATE_KEY, json.dumps({
            "strategy_id": "momentum4h",
            "active": False,
            "updated_ms": self.now - 60_000,
            "reason": "awaiting_historical_and_forward_evidence",
            "reason_details": ["historical_gate_not_passed"],
            "historical_eligible": False,
            "historical_policy_generated_ms": self.now - 60_000,
            "historical_policy_commit": "test",
            "snapshot_persisted": True,
            "lifetime": {"closed_trades": 0, "net_pnl_usdt": 0.0},
        }))

    def test_strategy_report_exposes_single_historical_blocker_and_probation_status(self):
        self.write_probation_policy()
        result = strategy_governor.report(self.store, self.now)
        self.assertEqual(result["status"], "probation")
        self.assertFalse(result["historical_eligible"])
        self.assertEqual(result["holdout_2025_2026"]["trades"], 324)
        self.assertAlmostEqual(result["holdout_2025_2026"]["profit_factor"], 1.2636)
        self.assertIn("2025_2026_holdout_profit_factor_at_least_1_30", result["historical_blockers"])
        self.assertTrue(result["decision_fresh"])

    def test_stale_governor_state_cannot_be_reported_as_promoted_or_probation(self):
        self.write_probation_policy()
        self.store.meta_set(strategy_governor.STATE_KEY, json.dumps({
            "active": True,
            "updated_ms": self.now - strategy_governor.DECISION_MAX_AGE_MS - 1,
            "historical_eligible": True,
        }))
        result = strategy_governor.report(self.store, self.now)
        self.assertEqual(result["status"], "disabled")
        self.assertFalse(result["decision_fresh"])

    def test_exit_sample_report_marks_missing_and_stale_data(self):
        missing = exit_ml_forward.report(self.store, self.now)
        self.assertTrue(missing["stale"])
        self.assertEqual(missing["settled_samples"], 0)
        self.store.meta_set(exit_ml_forward.SUMMARY_KEY, json.dumps({
            "pending_samples": 4, "settled_samples": 11, "invalid_samples": 2,
            "updated_ms": self.now - 16 * 60_000, "last_sample_ts": self.now - 60_000,
        }))
        stale = exit_ml_forward.report(self.store, self.now)
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["pending_samples"], 4)
        self.store.meta_set(exit_ml_forward.SUMMARY_KEY, json.dumps({
            "pending_samples": 4, "settled_samples": 11, "invalid_samples": 2,
            "updated_ms": self.now - 5 * 60_000, "last_sample_ts": self.now - 60_000,
        }))
        fresh = exit_ml_forward.report(self.store, self.now)
        self.assertFalse(fresh["stale"])
        self.assertEqual(fresh["settled_samples"], 11)


class ForwardCommandAccessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        bot.store = Store(Path(self.temp.name) / "bot.sqlite3")
        self.out = []
        self.ctx = SimpleNamespace(user_data={}, application=None)

    def update(self, uid):
        class Message:
            async def reply_text(inner, text, reply_markup=None, **kwargs):
                self.out.append((text, reply_markup))
        return SimpleNamespace(effective_user=SimpleNamespace(id=uid), effective_message=Message(),
                               effective_chat=SimpleNamespace(id=uid), callback_query=None)

    async def test_non_owner_cannot_read_internal_research_report(self):
        with patch.object(bot.config, "ADMIN_IDS", {77}):
            with patch("forward_paper.report") as paper:
                with patch("exit_ml_forward.report") as exits:
                    with patch("strategy_governor.report") as promotion:
                        await bot.cmd_forward(self.update(88), self.ctx)
                        paper.assert_not_called()
                        exits.assert_not_called()
                        promotion.assert_not_called()
        self.assertIn("مخصص للمالك فقط", self.out[-1][0])

    async def test_owner_report_shows_gates_samples_and_live_model_boundary(self):
        paper = {
            "auto_ohlcv": {"closed_trades": 14, "open_positions": 1, "realized_net_pnl_usdt": 2.0,
                           "realized_return_pct": 0.2, "profit_factor": 1.2,
                           "realized_equity_max_drawdown_pct": 1.0, "max_marked_equity_drawdown_pct": 1.5},
            "trend_only": {}, "pro_4h": {},
        }
        exits = {"pending_samples": 4, "settled_samples": 11, "invalid_samples": 2, "stale": False,
                 "paper_only": True, "live_model_enabled": False}
        promotion = {
            "status": "probation", "historical_eligible": False,
            "historical_blockers": ["2025_2026_holdout_profit_factor_at_least_1_30"],
            "holdout_2025_2026": {"trades": 324, "profit_factor": 1.2636, "return_pct": 4.8039},
            "decision_reason_details": ["forward_sample_below_100_closed_trades"],
            "forward_100": {"trades": 12, "profit_factor": 1.1, "net_pnl_usdt": 1.2, "max_drawdown_pct": 2.0},
            "recent_50": {"trades": 12, "profit_factor": 1.1, "net_pnl_usdt": 1.2},
            "lifetime": {"closed_trades": 12, "profit_factor": 1.1, "net_pnl_usdt": 1.2},
        }
        with patch.object(bot.config, "ADMIN_IDS", {77}):
            with patch("forward_paper.report", return_value=paper):
                with patch("exit_ml_forward.report", return_value=exits):
                    with patch("strategy_governor.report", return_value=promotion):
                        await bot.cmd_forward(self.update(77), self.ctx)
        text = self.out[-1][0]
        self.assertIn("تحت المراقبة", text)
        self.assertIn("5%", text)
        self.assertIn("324 صفقة", text)
        self.assertIn("11", text)
        self.assertIn("مفصول عن قرارات الخروج", text)
        self.assertIn("حاكم جودة التنفيذ", text)


if __name__ == "__main__":
    unittest.main()
