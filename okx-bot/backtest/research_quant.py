"""Overlay evidence: `python -m backtest.research_quant --cache bt_cache --out results_quant` (from okx-bot/).

Replays the Auto portfolios with each live overlay part switched on alone. Rule fixed BEFORE looking at results: a part
stays only if, on the DESIGN years 2022-2024, it raises the mean Sharpe of the three portfolios without raising their mean
max drawdown, and it does not hurt the 2025-2026 holdout. Public data only, no credentials, no orders.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import quant
from backtest import data as D
from backtest.portfolio import (CURRENT_AUTO_CORE_WEIGHTS, PRO_AUTO_CANDIDATE_WEIGHTS,
                                Overlay, metrics, run_auto_core)
from strategies.lottery import BreakoutLottery
from strategies.momentum import TimeSeriesMomentum4H
from strategies.trend import TrendDonchian


def ms(y, m=1, d=1):
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp() * 1000)


WARMUP = ms(2021, 3, 1)
PERIODS = {"design": (ms(2022), ms(2025)), "holdout": (ms(2025), ms(2027)), "2025": (ms(2025), ms(2026)),
           "all": (ms(2022), ms(2027))}
SHOW = ("trades", "profit_factor", "return_pct", "max_drawdown_pct", "sharpe")


class Momentum4HCore(TimeSeriesMomentum4H):
    id = "momentum4h_core"
    instruments = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP")
    max_positions = 3
    risk_per_trade = 0.01


PORTFOLIOS = {
    "current_auto": ([TrendDonchian(), BreakoutLottery()], CURRENT_AUTO_CORE_WEIGHTS),
    "auto_with_pro": ([TrendDonchian(), TimeSeriesMomentum4H(), BreakoutLottery()], PRO_AUTO_CANDIDATE_WEIGHTS),
    "trend_plus_4h_core": ([TrendDonchian(), Momentum4HCore()], {"trend": 0.40, "momentum4h_core": 0.40}),
}
VARIANTS = {
    "no_overlay": {},
    "vol_target": {"vol_target": True},
    "correlation_limits": {"correlation_limits": True},
    "trail_trend_1atr": {"trail_atr_buffer": 1.0, "trail_strategies": ("trend",)},
}


def load_data(cache: Path) -> dict:
    wanted: dict[str, set] = {"1D": {"BTC-USDT-SWAP"}, "4H": set()}
    for strats, _ in PORTFOLIOS.values():
        for s in strats:
            wanted[s.bar].update(s.instruments)
    wanted["1D"].update(wanted["4H"])        # the correlation limit reads daily candles
    out = {}
    for bar, names in wanted.items():
        out[bar] = {}
        for inst in sorted(names):
            try:
                out[bar][inst] = D.load(inst, bar, WARMUP, cache)
            except Exception as e:       # a delisted / missing instrument is reported, not silently invented
                print("missing", inst, bar, e, flush=True)
                out[bar][inst] = []
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default="bt_cache")
    ap.add_argument("--out", default="results_quant")
    a = ap.parse_args()
    cache, out = Path(a.cache), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    data = load_data(cache)
    funding = {i: D.load_funding_history(i, WARMUP, cache) for i in sorted({n for v in data.values() for n in v})}
    live = {k: v for k, v in quant.load_policy().items() if v}
    report = {}
    for label, policy in {**VARIANTS, "live_policy": live}.items():
        for name, (strats, weights) in PORTFOLIOS.items():
            runs = {p: (start, end, False) for p, (start, end) in PERIODS.items()}
            runs["stress"] = (*PERIODS["all"], True)
            for period, (start, end, stress) in runs.items():
                m = metrics(run_auto_core(strats, data, start_ts=start, end_ts=end, weights=weights, stress=stress,
                                          funding_history=funding, overlay=Overlay(policy, data) if policy else None))
                report.setdefault(label, {}).setdefault(name, {})[period] = {k: m.get(k) for k in SHOW}
            print(label, name, json.dumps(report[label][name]), flush=True)
    (out / "results_quant.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
