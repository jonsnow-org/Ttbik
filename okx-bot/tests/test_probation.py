import json, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import regime, strategy_governor as gov
from store import Store

ONLY = ["2025_2026_holdout_profit_factor_at_least_1_30"]


def policy(now_ms, blockers=ONLY, age_ms=0, holdout=None):
    return {"schema_version": 1, "strategy_id": "momentum4h", "historical_eligible": not blockers, "blockers": blockers,
            "generated_ts_ms": now_ms - age_ms, "source_commit": "probation-test-policy",
            "checks": {"holdout_2025_2026": holdout or {"trades": 324, "profit_factor": 1.26, "return_pct": 4.8}}}


class ProbationTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.store = Store(self.dir / "t.sqlite3")
        self.now = int(time.time() * 1000)
        self.old_path = gov.POLICY_PATH
        gov.POLICY_PATH = self.dir / "policy.json"
        self.state(0, None, 0.0)

    def tearDown(self):
        gov.POLICY_PATH = self.old_path

    def write(self, **kw):
        gov.POLICY_PATH.write_text(json.dumps(policy(self.now, **kw)))

    def state(self, trades, pf, net, age_ms=0, eligible=False):
        self.store.meta_set(gov.STATE_KEY, json.dumps({
            "strategy_id": "momentum4h",
            "active": False,
            "updated_ms": self.now - age_ms,
            "historical_eligible": eligible,
            "historical_policy_generated_ms": self.now,
            "historical_policy_commit": "probation-test-policy",
            "snapshot_persisted": True,
            "lifetime": {"closed_trades": trades, "profit_factor": pf, "net_pnl_usdt": net},
        }))

    def test_single_holdout_blocker_allows_probation(self):
        self.write()
        self.assertTrue(gov.probation_active(self.store, self.now))

    def test_any_other_blocker_does_not(self):
        self.write(blockers=ONLY + ["full_sample_profit_factor_at_least_1_30"])
        self.assertFalse(gov.probation_active(self.store, self.now))
        self.write(blockers=[])                       # the saved evaluation does not match this policy yet
        self.assertFalse(gov.probation_active(self.store, self.now))

    def test_passing_every_historical_gate_is_never_worse_than_missing_one(self):
        self.write(blockers=[])
        self.state(0, None, 0.0, eligible=True)
        self.assertTrue(gov.probation_active(self.store, self.now))

    def test_stale_policy_or_state_or_weak_holdout_fail_closed(self):
        self.write(age_ms=40 * 3_600_000)
        self.assertFalse(gov.probation_active(self.store, self.now))
        self.write()
        self.state(0, None, 0.0, age_ms=3_600_000)
        self.assertFalse(gov.probation_active(self.store, self.now))
        self.state(0, None, 0.0)
        self.write(holdout={"profit_factor": 1.05, "return_pct": 1.0})
        self.assertFalse(gov.probation_active(self.store, self.now))
        self.write()
        self.store.meta_delete(gov.STATE_KEY)
        self.assertFalse(gov.probation_active(self.store, self.now))

    def test_bad_live_results_end_probation_after_twenty_trades(self):
        self.write()
        self.state(19, 0.5, -5.0)
        self.assertTrue(gov.probation_active(self.store, self.now))       # too few trades to judge
        self.state(25, 0.9, -1.0)
        self.assertFalse(gov.probation_active(self.store, self.now))
        self.state(25, 1.2, 3.0)
        self.assertTrue(gov.probation_active(self.store, self.now))


class AllocationTests(unittest.TestCase):
    def test_probation_caps_the_sleeve_and_promotion_does_not(self):
        self.assertEqual(regime.allocate(["trend", "momentum4h"])["momentum4h"], regime.BASE_WEIGHT["momentum4h"])
        capped = regime.allocate(["trend", "momentum4h"], {"momentum4h": regime.PROBATION_WEIGHT})
        self.assertEqual(capped["momentum4h"], regime.PROBATION_WEIGHT)
        self.assertEqual(capped["trend"], regime.allocate(["trend", "momentum4h"])["trend"])


if __name__ == "__main__":
    unittest.main()
