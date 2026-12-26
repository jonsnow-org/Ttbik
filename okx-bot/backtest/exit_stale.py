"""Stale-loser exit on the live portfolio: `python -m backtest.exit_stale --out results` (from okx-bot/).

The candidate comes from backtest.exit_ai (chosen on 2023-2024): close a daily trend trade still losing after N days.
Acceptance is the same rule as backtest.exit_capital: return / max drawdown must be higher than the unchanged bot in BOTH
2022-2024 and 2025-2026, for BOTH portfolios. N=6 is the candidate; 12 and 24 are shown to see whether it is a fluke.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import quant
from backtest import data as D
from backtest.exit_capital import PERIODS, PORTFOLIOS
from backtest.portfolio import Overlay, metrics, run_auto_core
from backtest.run import WARMUP, data_universe_by_bar, ms
from strategies.trend import TrendDonchian

DAY = 86_400_000


class StaleLoser(TrendDonchian):
    def __init__(self, days: int):
        super().__init__()
        self.stale_days = days

    def exit_for(self, side, entry_ts, entry, history):
        age = (history[-1].ts - entry_ts) // DAY + 1
        if age >= self.stale_days and (history[-1].c - entry) * (1 if side == "long" else -1) < 0:
            return True, "still losing after the time limit"
        return super().exit_for(side, entry_ts, entry, history)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="results")
    ap.add_argument("--cache", default="bt_cache")
    a = ap.parse_args()
    out, cache = Path(a.out), Path(a.cache)
    out.mkdir(parents=True, exist_ok=True)
    universe = data_universe_by_bar()
    data = {bar: {i: D.load(i, bar, WARMUP, cache) for i in insts} for bar, insts in universe.items()}
    funding = {}
    for inst in sorted({i for insts in universe.values() for i in insts}):
        try:
            funding[inst] = D.load_funding_history(inst, WARMUP, cache)
        except Exception:
            funding[inst] = {}
    overlay = Overlay(quant.load_policy(), data)
    report = {}
    for pname, (make, weights) in PORTFOLIOS.items():
        if pname == "momentum4h_alone":
            continue
        for days in (None, 6, 12, 24):
            row = {}
            for period, (y0, y1) in PERIODS.items():
                strategies = [StaleLoser(days) if days and s.id == "trend" else s for s in make()]
                m = metrics(run_auto_core(strategies, data, start_ts=ms(y0), end_ts=ms(y1), weights=weights,
                                          funding_history=funding, overlay=overlay))
                row[period] = {k: m.get(k) for k in ("trades", "profit_factor", "return_pct", "max_drawdown_pct")}
            report.setdefault(pname, {})[str(days)] = row
            print(pname, "| days", days, "|", " | ".join(
                f"{p}: n={r['trades']} PF={r['profit_factor']} ret={r['return_pct']} DD={r['max_drawdown_pct']}"
                for p, r in row.items()), flush=True)
    (out / "exit_stale.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
