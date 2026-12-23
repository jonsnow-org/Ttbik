"""Quant research: `python -m backtest.research_quant --cache bt_cache --out results_quant` (from okx-bot/).

1. Triple-barrier samples from the live strategies' own signals; purged walk-forward logistic meta-labeller.
2. Portfolio replays with each overlay part switched on alone. Rule fixed BEFORE looking at results: a part is switched
   on only if, on the DESIGN years 2022-2024, it raises the mean Sharpe of the three portfolios and does not raise their
   mean max drawdown. 2025-2026 is reported as the holdout and never used to switch anything ON.
3. New alpha sleeves (regime mean reversion, cross-sectional momentum, funding reversal) against the run.py pass rule.

Public data only, no credentials, no orders. Writes results_quant.json and meta_model_weights.json into --out;
quant_policy.json is edited by hand from those results.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import zipfile
from bisect import bisect_right
from datetime import datetime, timezone
from pathlib import Path

import httpx

import meta_model
import quant
from backtest import data as D
from backtest.portfolio import (CURRENT_AUTO_CORE_WEIGHTS, PRO_AUTO_CANDIDATE_WEIGHTS,
                                Overlay, metrics, run_auto_core)
from backtest.sim import metrics as sim_metrics, run as sim_run
from strategies import xsec_momentum as xsec
from strategies.funding_carry import FundingReversal
from strategies.lottery import BreakoutLottery
from strategies.meanrev import MeanReversion, RegimeMeanReversion
from strategies.momentum import TimeSeriesMomentum, TimeSeriesMomentum4H
from strategies.trend import TrendDonchian

DAY = 86_400_000
YEARS = [2022, 2023, 2024, 2025, 2026]


def ms(y, m=1, d=1):
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp() * 1000)


WARMUP = ms(2021, 3, 1)
DESIGN, HOLDOUT = (ms(2022), ms(2025)), (ms(2025), ms(2027))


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
META_STRATEGIES = [TrendDonchian(), TimeSeriesMomentum(), TimeSeriesMomentum4H(), BreakoutLottery()]


def load_data(cache: Path) -> dict:
    wanted = {"1D": set(xsec.UNIVERSE) | set(quant.BREADTH_UNIVERSE), "4H": set(quant.BREADTH_UNIVERSE)}
    for s in META_STRATEGIES:
        wanted[s.bar].update(s.instruments)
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


# ------------------------------------------------------------------ meta-labeller
def build_samples(data: dict, overlay: Overlay, strategies=META_STRATEGIES) -> list[dict]:
    daily = data["1D"]
    universe = {k: v for k, v in daily.items() if k in quant.BREADTH_UNIVERSE}
    stamps = {k: [c.ts for c in v] for k, v in universe.items()}
    ranks_cache: dict = {}
    samples = []
    for strat in strategies:
        bar_ms = D.BAR_MS[strat.bar]
        for inst in strat.instruments:
            rows = data[strat.bar].get(inst) or []
            for i in range(60, len(rows)):
                history = rows[max(0, i - 299):i + 1]
                sig = strat.signal_from(inst, history)
                if sig is None:
                    continue
                label = meta_model.triple_barrier(rows, i, sig.side, sig.stop)
                if label is None:
                    continue
                t0 = rows[i].ts + bar_ms
                day = t0 // DAY
                if day not in ranks_cache:
                    # daily bars fully closed at t0
                    recent = {k: v[max(0, bisect_right(stamps[k], t0 - DAY) - 40):bisect_right(stamps[k], t0 - DAY)]
                              for k, v in universe.items()}
                    ranks_cache[day] = quant.momentum_ranks(recent, t0 - DAY)
                x = meta_model.features(history, sig.side, overlay.view(t0), ranks_cache[day].get(inst), strat.bar)
                if x is None:
                    continue
                y, r, j = label
                samples.append({"t0": t0, "t1": rows[j].ts + bar_ms, "x": x, "y": y, "r": r, "sid": strat.id})
    return samples


def evaluate_meta(samples: list[dict]) -> tuple[dict, dict]:
    scored, models = meta_model.walk_forward(samples, [ms(y) for y in YEARS])
    report = {"samples": len(samples), "oos_samples": len(scored)}

    def block(rows):
        if not rows:
            return {"n": 0}
        pairs = [(p, s["y"]) for s, p, _ in rows]
        base = sum(y for _, y in pairs) / len(pairs)
        kept = [s["r"] for s, _, er in rows if er > 0]
        return {"n": len(rows), "base_rate": round(base, 4), "auc": round(meta_model.auc(pairs) or 0.5, 4),
                "brier": round(meta_model.brier(pairs), 5),
                "brier_base_rate": round(meta_model.brier([(base, y) for _, y in pairs]), 5),
                "mean_r_all": round(sum(s["r"] for s, _, _ in rows) / len(rows), 4),
                "kept": len(kept), "mean_r_kept": round(sum(kept) / len(kept), 4) if kept else None}

    report["all_oos"] = block(scored)
    report["design_2022_2024"] = block([x for x in scored if x[0]["t0"] < ms(2025)])
    report["holdout_2025_2026"] = block([x for x in scored if x[0]["t0"] >= ms(2025)])
    report["by_year"] = {y: block([x for x in scored if ms(y) <= x[0]["t0"] < ms(y + 1)]) for y in YEARS}
    return report, models


# ------------------------------------------------------------------ overlay ablation
SHOW = ("trades", "profit_factor", "return_pct", "sharpe", "max_drawdown_pct")


def replay(data, name, overlay, funding, start, end, **kw):
    strats, weights = PORTFOLIOS[name]
    m = metrics(run_auto_core(strats, data, start_ts=start, end_ts=end, weights=weights, funding_history=funding,
                              overlay=overlay, **kw))
    return {k: m.get(k) for k in SHOW}


def ablate(data, funding, models, views, variants, periods, **kw):
    out = {}
    for label, policy in variants.items():
        out[label] = {}
        for name in PORTFOLIOS:
            overlay = Overlay(policy, data, models, views) if policy else None
            out[label][name] = {p: replay(data, name, overlay, funding, a, b, **kw) for p, (a, b) in periods.items()}
        print(label, json.dumps({n: {p: (v["return_pct"], v["sharpe"], v["max_drawdown_pct"], v["trades"])
                                     for p, v in r.items()} for n, r in out[label].items()}), flush=True)
    return out


def _mean(rows, period, key):
    values = [r[period][key] or 0.0 for r in rows.values()]
    return sum(values) / len(values)


def select(results: dict, baseline: str = "before") -> dict:
    """The predeclared switch rule, applied to the design years only."""
    base = results[baseline]
    verdict = {}
    for label, rows in results.items():
        if label == baseline:
            continue
        verdict[label] = {
            "design_sharpe": round(_mean(rows, "design", "sharpe"), 4), "design_max_dd": round(_mean(rows, "design", "max_drawdown_pct"), 4),
            "enabled": _mean(rows, "design", "sharpe") > _mean(base, "design", "sharpe") + 1e-9
            and _mean(rows, "design", "max_drawdown_pct") <= _mean(base, "design", "max_drawdown_pct") + 1e-9}
    return verdict


# ------------------------------------------------------------------ standalone sleeves
def sleeve_report(run_one) -> dict:
    """run_one(start, end, fee_side) -> metrics. Applies run.py's pass rule."""
    row = {"years": {y: run_one(ms(y), ms(y + 1), 0.0007) for y in YEARS},
           "all": run_one(ms(2022), ms(2027), 0.0007), "design": run_one(*DESIGN, 0.0007),
           "holdout": run_one(*HOLDOUT, 0.0007), "high_cost": run_one(ms(2022), ms(2027), 0.0012)}
    good = sum(1 for m in row["years"].values() if (m.get("profit_factor") or 0) >= 1.3)
    row["good_years"] = good
    row["pass"] = bool(good >= 3 and row["all"].get("max_dd_pct", 100) <= 25 and (row["high_cost"].get("return_pct") or -1) > 0)
    return row


def xsec_run(daily: dict, start: int, end: int, fee_side: float, allocation: float = 1000.0, gross: float = 0.6,
             funding: dict | None = None) -> dict:
    """Weekly rebalance at the next open; per-leg stop; fees each side; funding 1bp/8h on all open notional unless a
    signed daily funding proxy is given (longs pay positive funding, shorts receive it)."""
    universe = {k: v for k, v in daily.items() if k in xsec.UNIVERSE and v}
    index = {k: {c.ts: i for i, c in enumerate(v)} for k, v in universe.items()}
    times = sorted({c.ts for v in universe.values() for c in v if start <= c.ts < end})
    book: dict = {}            # inst -> [side, notional, entry, stop]
    realized, equity, trades, pending, since = 0.0, [], [], None, 10 ** 9
    last_px: dict = {}

    def close(inst, px):
        nonlocal realized
        side, notional, entry, _, cost = book.pop(inst)
        pnl = (1 if side == "long" else -1) * (px / entry - 1) * notional - cost - notional * fee_side
        realized += pnl
        trades.append(pnl)

    for ts in times:
        if pending is not None:
            for inst in list(book):
                if ts in index[inst]:
                    close(inst, universe[inst][index[inst][ts]].o)
            for inst, side, weight, stop in pending:
                i = index[inst].get(ts)
                if i is None or inst in book:
                    continue
                o = universe[inst][i].o
                if (side == "long" and o <= stop) or (side == "short" and o >= stop):
                    continue
                dist = abs(o - stop) / o + 0.0014
                notional = min(weight * gross * allocation, allocation * 0.0075 / dist)
                book[inst] = [side, notional, o, stop, notional * fee_side]
            pending, since = None, 0
        for inst, pos in list(book.items()):
            i = index[inst].get(ts)
            if i is None:
                continue
            c = universe[inst][i]
            side = pos[0]
            rate = (funding or {}).get(inst, {}).get(ts // DAY * DAY)
            pos[4] += pos[1] * (rate * (1 if side == "long" else -1) if rate is not None else 0.0003)
            if (side == "long" and c.l <= pos[3]) or (side == "short" and c.h >= pos[3]):
                close(inst, min(pos[3], c.o) if side == "long" else max(pos[3], c.o))
        for inst, rows in universe.items():
            if ts in index[inst]:
                last_px[inst] = rows[index[inst][ts]].c
        since += 1
        if since >= xsec.REBALANCE_DAYS:
            hist = {k: v[max(0, index[k][ts] - 60):index[k][ts] + 1] for k, v in universe.items() if ts in index[k]}
            pending = xsec.targets(hist) or None
        unreal = sum((1 if s == "long" else -1) * (last_px[k] / e - 1) * n - c for k, (s, n, e, _, c) in book.items())
        equity.append((ts, allocation + realized + unreal))
    for inst in list(book):
        close(inst, last_px[inst])
    if not equity:
        return {"trades": 0}
    equity[-1] = (equity[-1][0], allocation + realized)
    values = [e for _, e in equity]
    peak, mdd = allocation, 0.0
    for v in values:
        peak = max(peak, v)
        mdd = max(mdd, (peak - v) / peak)
    rets = [(b - a) / allocation for a, b in zip(values, values[1:])]
    mu = sum(rets) / len(rets) if rets else 0.0
    sd = math.sqrt(sum((r - mu) ** 2 for r in rets) / max(1, len(rets) - 1))
    losses = -sum(p for p in trades if p <= 0)
    return {"trades": len(trades), "profit_factor": round(sum(p for p in trades if p > 0) / losses, 2) if losses else None,
            "return_pct": round(100 * realized / allocation, 1), "max_dd_pct": round(100 * mdd, 1),
            "sharpe": round(mu / sd * math.sqrt(365), 2) if sd > 0 else None}


def binance_funding(instruments, cache: Path) -> dict:
    """PROXY ONLY: Binance USD-M public funding history (data.binance.vision), summed per UTC day."""
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    with httpx.Client(timeout=30) as client:
        for inst in instruments:
            symbol = inst.split("-")[0] + "USDT"
            path = cache / f"binance_funding_{symbol}.json"
            if not path.exists():
                days: dict[int, float] = {}
                for y in range(2021, 2027):
                    for m in range(1, 13):
                        url = (f"https://data.binance.vision/data/futures/um/monthly/fundingRate/{symbol}/"
                               f"{symbol}-fundingRate-{y}-{m:02d}.zip")
                        r = client.get(url)
                        if r.status_code != 200:
                            continue
                        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                            for row in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))):
                                if row and row[0].isdigit():
                                    day = int(row[0]) // DAY * DAY
                                    days[day] = days.get(day, 0.0) + float(row[2])
                path.write_text(json.dumps(days))
            out[inst] = {int(k): v for k, v in json.loads(path.read_text()).items()}
    return out


def sleeves(data: dict, overlay: Overlay, cache: Path, proxy: bool = True) -> dict:
    daily = data["1D"]
    out = {}

    def simple(strat, gate=None):
        d = {i: daily[i] for i in strat.instruments if daily.get(i)}
        return lambda a, b, fee: sim_metrics(sim_run([strat], d, start_ts=a, end_ts=b, gate=gate, fee_side=fee))

    mr = RegimeMeanReversion()
    out["meanrev_rsi2_old"] = sleeve_report(simple(MeanReversion()))
    out["meanrev_regime"] = sleeve_report(simple(mr, lambda s, sig, ts: mr.regime_allows(overlay.view(ts + DAY))))
    out["xsec_momentum_neutral"] = sleeve_report(lambda a, b, fee: xsec_run(daily, a, b, fee))
    if proxy:
        try:
            names = quant.BREADTH_UNIVERSE
            funding = binance_funding(names, cache)
            strat = FundingReversal(funding, names)
            out["funding_reversal (binance funding proxy)"] = sleeve_report(simple(strat))
            out["xsec_momentum_neutral (signed binance funding proxy)"] = sleeve_report(
                lambda a, b, fee: xsec_run(daily, a, b, fee, funding=funding))
        except Exception as e:
            out["funding_proxy_error"] = str(e)[:200]
    return out


VARIANTS = {
    "before": None,
    "regime_scaling": {"regime_scaling": True},
    "vol_target": {"vol_target": True},
    "correlation_limits": {"correlation_limits": True},
    "hedge_weights": {"hedge_weights": True},
    "meta_filter": {"meta_filter": True},
    "meta_sizing": {"meta_sizing": True},
    **{f"trail_buffer_{b}": {"trail_atr_buffer": float(b), "trail_strategies": ("trend", "momentum4h", "momentum4h_core")}
       for b in (0, 1, 2)},
    "trail_trend_only_1": {"trail_atr_buffer": 1.0, "trail_strategies": ("trend",)},
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default="bt_cache")
    ap.add_argument("--out", default="results_quant")
    ap.add_argument("--only", default="meta,overlay,sleeves")
    a = ap.parse_args()
    cache, out = Path(a.cache), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    data = load_data(cache)
    funding = {i: D.load_funding_history(i, WARMUP, cache) for i in sorted({n for v in data.values() for n in v})
               if any(data[b].get(i) for b in data)}
    views: dict = {}
    base = Overlay({}, data, views=views)
    report = {}
    samples = build_samples(data, base)
    report["meta"], models = evaluate_meta(samples)
    print(json.dumps(report["meta"], indent=1), flush=True)
    final = meta_model.fit_model(samples)
    if final:                  # copy to okx-bot/meta_model_weights.json to refresh the deployed (shadow) model
        meta_model.save(final, out / "meta_model_weights.json")
    if "overlay" in a.only:
        live = {k: v for k, v in quant.load_policy().items() if v}
        variants = {**VARIANTS, "live_policy": live} if live else VARIANTS
        results = ablate(data, funding, models, views, variants, {"design": DESIGN, "holdout": HOLDOUT})
        report["ablation"], report["switches"] = results, select(results)
        print(json.dumps(report["switches"], indent=1), flush=True)
    if "sleeves" in a.only:
        report["sleeves"] = sleeves(data, base, cache)
        for name, row in report["sleeves"].items():
            print(name, json.dumps(row), flush=True)
    (out / "results_quant.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
