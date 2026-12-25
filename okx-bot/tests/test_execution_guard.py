import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, ROOT)
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())

import execution_guard


class SnapshotStore:
    def __init__(self, rows):
        self.rows = list(rows)
        self.calls = []

    def research_snapshots(self, kind, *, since_ts=0, limit=1000):
        self.calls.append((kind, since_ts, limit))
        return [row for row in self.rows if row["ts"] >= since_ts][:limit]


def make_row(ts, strategy="trend", inst="BTC-USDT-SWAP", slip=8.0, source="top_of_book"):
    return {
        "ts": ts,
        "inst": inst,
        "snapshot_key": f"987:{ts}:{strategy}",
        "payload": {"reference_source": source, "slippage_bps": slip},
    }


class ExecutionGuardTests(unittest.TestCase):
    def setUp(self):
        execution_guard.clear_cache()
        self.now = 1_800_000_000_000

    def tearDown(self):
        execution_guard.clear_cache()

    def test_insufficient_or_fallback_samples_do_not_change_risk(self):
        rows = [make_row(self.now - i * 60_000, slip=50.0) for i in range(19)]
        rows += [make_row(self.now - 20 * 60_000, slip=80.0, source="last_price")]
        result = execution_guard.decision(SnapshotStore(rows), "trend", "BTC-USDT-SWAP", self.now)
        self.assertEqual(result["samples"], 19)
        self.assertEqual(result["risk_scale"], 1.0)
        self.assertEqual(result["reason"], "insufficient_sample")

    def test_stale_samples_are_not_used(self):
        rows = [make_row(self.now - execution_guard.WINDOW_MS - 1, slip=80.0) for _ in range(25)]
        result = execution_guard.decision(SnapshotStore(rows), "trend", "BTC-USDT-SWAP", self.now)
        self.assertEqual(result["samples"], 0)
        self.assertEqual(result["risk_scale"], 1.0)

    def test_persistent_moderate_slippage_reduces_risk_by_25_percent(self):
        slips = [8.0] * 18 + [20.0, 22.0]
        rows = [make_row(self.now - i * 60_000, slip=value) for i, value in enumerate(slips)]
        result = execution_guard.decision(SnapshotStore(rows), "trend", "BTC-USDT-SWAP", self.now)
        self.assertEqual(result["samples"], 20)
        self.assertEqual(result["risk_scale"], 0.75)
        self.assertEqual(result["reason"], "persistent_adverse_slippage")

    def test_persistent_severe_slippage_reduces_risk_by_50_percent(self):
        slips = [15.0] * 18 + [40.0, 45.0]
        rows = [make_row(self.now - i * 60_000, slip=value) for i, value in enumerate(slips)]
        result = execution_guard.decision(SnapshotStore(rows), "trend", "BTC-USDT-SWAP", self.now)
        self.assertEqual(result["risk_scale"], 0.50)
        self.assertEqual(result["reason"], "persistent_severe_adverse_slippage")

    def test_other_strategy_and_instrument_samples_do_not_cross_contaminate(self):
        rows = [make_row(self.now - i * 60_000, slip=20.0, strategy="copy") for i in range(25)]
        rows += [make_row(self.now - i * 60_000, slip=20.0, inst="ETH-USDT-SWAP") for i in range(10)]
        result = execution_guard.decision(SnapshotStore(rows), "trend", "BTC-USDT-SWAP", self.now)
        self.assertEqual(result["samples"], 0)
        self.assertEqual(result["risk_scale"], 1.0)

    def test_clean_fills_never_raise_risk(self):
        rows = [make_row(self.now - i * 60_000, slip=-1.0 + i * 0.1) for i in range(30)]
        result = execution_guard.decision(SnapshotStore(rows), "trend", "BTC-USDT-SWAP", self.now)
        self.assertEqual(result["risk_scale"], 1.0)
        self.assertLessEqual(result["risk_scale"], 1.0)

    def test_report_contains_only_pairs_with_a_sufficient_sample(self):
        rows = [make_row(self.now - i * 60_000, slip=8.0) for i in range(20)]
        rows += [make_row(self.now - i * 60_000, slip=80.0, strategy="copy") for i in range(5)]
        report = execution_guard.report(SnapshotStore(rows), self.now)
        self.assertEqual(len(report["rows"]), 1)
        self.assertEqual(report["rows"][0]["strategy"], "trend")
        self.assertEqual(report["rows"][0]["samples"], 20)
        self.assertEqual(report["minimum_samples"], 20)


if __name__ == "__main__":
    unittest.main()
