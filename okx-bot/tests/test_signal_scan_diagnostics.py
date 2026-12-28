import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())

import engine
from marketdata import Candle
from strategies.base import Signal

DAY = 86_400_000


class _ProbeStrategy:
    id = "probe"
    bar = "1D"
    instruments = ("NO_DATA", "STALE", "NO_SIGNAL", "BLOCKED", "ACCEPTED")

    def signal_from(self, inst, candles):
        if inst == "NO_SIGNAL":
            return None
        return Signal(
            strategy=self.id, inst=inst, side="long", entry=100.0, stop=95.0,
            tp=None, reason="diagnostic test signal", bar_ts=candles[-1].ts,
        )


class _ProbeMarket:
    def __init__(self, now_ms):
        self.now_ms = now_ms

    async def candles(self, inst, bar, limit):
        if inst == "NO_DATA":
            return []
        stamp = self.now_ms - DAY
        if inst == "STALE":
            stamp -= engine.FRESH["1D"] + 1_000
        return [Candle(stamp, 100.0, 101.0, 99.0, 100.0, 1_000.0)]

    async def derivatives_context(self, inst):
        if inst == "BLOCKED":
            return {
                "funding_rate": 0.0,
                "spread_pct": 0.003,
                "oi_change_10m_pct": 0.0,
                "bid_depth_10bps_usdt": 20_000.0,
                "ask_depth_10bps_usdt": 20_000.0,
            }
        return {
            "funding_rate": 0.0,
            "spread_pct": 0.0002,
            "oi_change_10m_pct": 0.0,
            "bid_depth_10bps_usdt": 20_000.0,
            "ask_depth_10bps_usdt": 20_000.0,
        }


class _ProbeStore:
    def __init__(self):
        self.meta = {}
        self.snapshots = []

    def meta_set(self, key, value):
        self.meta[key] = value

    def record_research_snapshot(self, *args):
        self.snapshots.append(args)


class SignalScanDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_scan_counters_separate_no_setup_stale_missing_and_market_block(self):
        now_ms = 1_800_000_000_000
        old_registry = engine.REGISTRY
        old_seed = engine._seed_oi_history
        engine.REGISTRY = {"probe": _ProbeStrategy()}
        engine._seed_oi_history = lambda md, store, now: None
        self.addCleanup(setattr, engine, "REGISTRY", old_registry)
        self.addCleanup(setattr, engine, "_seed_oi_history", old_seed)

        store = _ProbeStore()
        results = await engine.gather_signals(_ProbeMarket(now_ms), now_ms, store)

        self.assertEqual([s.inst for s in results["probe"]], ["ACCEPTED"])
        self.assertIn("signal_scan_diag", store.meta)
        diag = json.loads(store.meta["signal_scan_diag"])
        stats = diag["strategies"]["probe"]
        self.assertEqual(stats, {
            "checked": 5,
            "no_data": 1,
            "stale": 1,
            "no_signal": 1,
            "signals": 1,
            "blocked": 1,
            "errors": 0,
        })
        self.assertEqual(diag["blocked_reasons"], {"spread_too_wide": 1})
        self.assertEqual(diag["totals"]["checked"], 5)
        self.assertEqual(diag["totals"]["signals"], 1)
        self.assertEqual(diag["totals"]["blocked"], 1)
        self.assertGreaterEqual(diag["elapsed_ms"], 0)


if __name__ == "__main__":
    unittest.main()
