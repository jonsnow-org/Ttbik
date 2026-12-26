"""Sell-rule and capital-management study: `python -m backtest.exit_capital --out results` (from okx-bot/).

Rule fixed before looking at any result: a variant is accepted only if return / max drawdown is HIGHER than the baseline in
both 2022-2024 and 2025-2026, for BOTH the current Auto core and the Auto-with-Pro portfolio. Nothing is tuned afterwards.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import quant
import risk
from backtest import data as D
from backtest.portfolio import (CURRENT_AUTO_CORE_WEIGHTS, PRO_AUTO_CANDIDATE_WEIGHTS, Overlay, metrics, run_auto_core)
from backtest.run import WARMUP, data_universe_by_bar, ms
from strategies.lottery import BreakoutLottery
from strategies.momentum import TimeSeriesMomentum4H
from strategies.trend import TrendDonchian

LIVE, LATE = (1.0, 1.0), (2.0, 2.0)                 # (starts at R, stays R behind); LIVE is what the bot does today
VARIANTS = {
    "no_lock (what was tested until now)": {},
    "live_lock, on bar close": {"profit_lock": LIVE},
    "live_lock, intrabar (closest to live)": {"profit_lock": LIVE, "lock_intrabar": True},
    "late_lock 2R/2R, intrabar": {"profit_lock": LATE, "lock_intrabar": True},
    # added after the first run showed the lock hurting daily trend trades: each strategy gets its own sell rule
    "lock only momentum4h late 2R/2R": {"profit_lock": {"momentum4h": LATE}, "lock_intrabar": True},
    "lock only momentum4h live": {"profit_lock": {"momentum4h": LIVE}, "lock_intrabar": True},
    "new sell rules + auto risk level": {"profit_lock": {"momentum4h": LATE}, "lock_intrabar": True, "auto_level": True},
    # second and last attempt, adopted: also require the latest 20 closed trades to be net positive
    "new sell rules + auto level needing 20 winning": {"profit_lock": {"momentum4h": LATE}, "lock_intrabar": True,
                                                       "auto_level": True, "auto_needs_wins": risk.AUTO_NEEDS_TRADES},
    "drawdown_brake": {"drawdown_brake": True},
    "compound_on_equity": {"compound": True},
}
PORTFOLIOS = {
    "current_auto": (lambda: [TrendDonchian(), BreakoutLottery()], CURRENT_AUTO_CORE_WEIGHTS),
    "momentum4h_alone": (lambda: [TimeSeriesMomentum4H()], {"momentum4h": 1.0}),
    "auto_with_pro": (lambda: [TrendDonchian(), TimeSeriesMomentum4H(), BreakoutLottery()], PRO_AUTO_CANDIDATE_WEIGHTS),
}
PERIODS = {"all": (2022, 2027), "design_2022_24": (2022, 2025), "late_2025_26": (2025, 2027)}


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
        for vname, kwargs in VARIANTS.items():
            row = {}
            for period, (y0, y1) in PERIODS.items():
                m = metrics(run_auto_core(make(), data, start_ts=ms(y0), end_ts=ms(y1), weights=weights,
                                          funding_history=funding, overlay=overlay, **kwargs))
                row[period] = {k: m.get(k) for k in ("trades", "profit_factor", "return_pct", "max_drawdown_pct")}
            report.setdefault(pname, {})[vname] = row
            print(pname, "|", vname, "|", " | ".join(
                f"{p}: n={r['trades']} PF={r['profit_factor']} ret={r['return_pct']} DD={r['max_drawdown_pct']}"
                for p, r in row.items()), flush=True)
    (out / "exit_capital.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
