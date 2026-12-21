"""Walk-forward research run: `python -m backtest.run --out results` (from okx-bot/).

Every candidate is replayed on 5 calendar years (2022 bear crash, 2023 recovery, 2024 bull, 2025, 2026) with the same pessimistic
fills and costs, then at a higher cost to see if the edge survives. The pass rule is fixed before looking at results:
profit factor >= 1.3 in at least 3 of the 5 years, max drawdown <= 25% over the whole run, and still profitable at the higher cost.
Nothing is tuned on these numbers; parameters are the round values written in the strategy files.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from backtest import data as D
from backtest.sim import metrics, run
from strategies.base import ema
from strategies.meanrev import MeanReversion
from strategies.momentum import TimeSeriesMomentum, TimeSeriesMomentum4H
from strategies.trend import TrendDonchian


def ms(y, m=1, d=1):
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp() * 1000)


YEARS = [2022, 2023, 2024, 2025, 2026]
WARMUP = ms(2021, 3, 1)


class LongOnly(TimeSeriesMomentum):
    id = "momentum_long"
    shorts = False


class MomentumBTCETH(TimeSeriesMomentum):
    id = "momentum_core"
    instruments = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP")
    max_positions = 3
    risk_per_trade = 0.015


def btc_gate(btc, *, require_bias: bool = False):
    """Use only the last BTC daily candle that had closed when the signal was generated.

    Replay the live regime's risk scale for every strategy. Optionally apply the
    Pro/directional BTC-bias requirement as an additional entry gate.
    """
    import bisect
    import regime
    stamps = [c.ts for c in btc]

    def gate(strat, sig, ts):
        decided = ts + D.BAR_MS[strat.bar]
        i = bisect.bisect_right(stamps, decided - D.BAR_MS["1D"]) - 1
        if i < 0:
            return False, 0.0
        daily = btc[max(0, i - 299):i + 1]
        state = regime.classify_market(daily)
        if state.name == "unknown" or state.btc_bias is None:
            return False, 0.0
        if require_bias and (state.btc_bias > 0) != (sig.side == "long"):
            return False, 0.0
        return True, state.risk_scale
    return gate


class Momentum4HCore(TimeSeriesMomentum4H):
    id = "momentum4h_core"
    instruments = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP")
    max_positions = 3
    risk_per_trade = 0.01


CANDIDATES = [
    ("trend (current, Donchian 55/20, BTC/ETH/SOL)", [TrendDonchian()], "1D", False),
    ("momentum (10 coins, long+short, ATR trail)", [TimeSeriesMomentum()], "1D", False),
    ("momentum + BTC regime filter", [TimeSeriesMomentum()], "1D", True),
    ("momentum long only", [LongOnly()], "1D", False),
    ("momentum core (BTC/ETH/SOL)", [MomentumBTCETH()], "1D", False),
    ("momentum 4H (10 coins)", [TimeSeriesMomentum4H()], "4H", False),
    ("momentum 4H + BTC regime filter", [TimeSeriesMomentum4H()], "4H", True),
    ("momentum 4H core (BTC/ETH/SOL)", [Momentum4HCore()], "4H", False),
    ("mean reversion RSI2 (calm markets)", [MeanReversion()], "1D", False),
    ("trend + momentum together", [TrendDonchian(), TimeSeriesMomentum()], "1D", False),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="results")
    ap.add_argument("--cache", default="bt_cache")
    a = ap.parse_args()
    out, cache = Path(a.out), Path(a.cache)
    out.mkdir(parents=True, exist_ok=True)
    insts = sorted({i for _, ss, _, _ in CANDIDATES for s in ss for i in s.instruments})
    data = {"1D": {}, "4H": {}}
    for bar in data:
        for inst in insts:
            try:
                data[bar][inst] = D.load(inst, bar, WARMUP, cache)
                print(f"{inst} {bar}: {len(data[bar][inst])} bars", flush=True)
            except Exception as e:
                print(f"{inst} {bar}: download failed: {e}", flush=True)
    btc = data["1D"].get("BTC-USDT-SWAP", [])
    report = {"generated": datetime.now(timezone.utc).isoformat(), "candidates": []}
    for name, strats, bar, gated in CANDIDATES:
        d = {i: data[bar][i] for s in strats for i in s.instruments if data[bar].get(i)}
        if not d:
            continue
        gate = btc_gate(btc, require_bias=gated)
        row = {"name": name, "bar": bar, "years": {}}
        for y in YEARS:
            r = run(strats, d, start_ts=ms(y), end_ts=ms(y + 1), gate=gate)
            row["years"][y] = metrics(r)
        row["all"] = metrics(run(strats, d, start_ts=ms(2022), gate=gate))
        row["all_high_cost"] = metrics(run(strats, d, start_ts=ms(2022), gate=gate, fee_side=0.0012))
        good_years = sum(1 for m in row["years"].values() if (m.get("profit_factor") or 0) >= 1.3)
        row["pass"] = bool(good_years >= 3 and row["all"].get("max_dd_pct", 100) <= 25
                           and (row["all_high_cost"].get("return_pct") or -1) > 0)
        row["good_years"] = good_years
        report["candidates"].append(row)
        print(json.dumps(row), flush=True)
    (out / "results.json").write_text(json.dumps(report, indent=1))
    lines = ["| candidate | bar | trades | win % | PF | return % (5y) | per year % | max DD % | Sharpe | costs % | PF>=1.3 years | high-cost return % | pass |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in report["candidates"]:
        m, h = r["all"], r["all_high_cost"]
        lines.append(f"| {r['name']} | {r['bar']} | {m.get('trades')} | {round(100*(m.get('win_rate') or 0))} | {m.get('profit_factor')} | {m.get('return_pct')} | "
                     f"{m.get('per_year_pct')} | {m.get('max_dd_pct')} | {m.get('sharpe')} | {m.get('costs_pct_alloc')} | {r['good_years']}/5 | {h.get('return_pct')} | {'yes' if r['pass'] else 'no'} |")
    lines += ["", "Per year (return % / PF / max DD %):", "", "| candidate | " + " | ".join(map(str, YEARS)) + " |", "|---|" + "---|" * len(YEARS)]
    for r in report["candidates"]:
        cells = [f"{m.get('return_pct')} / {m.get('profit_factor')} / {m.get('max_dd_pct')}" for m in r["years"].values()]
        lines.append(f"| {r['name']} | " + " | ".join(cells) + " |")
    (out / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
