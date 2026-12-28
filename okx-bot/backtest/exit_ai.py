"""AI exit, second design: `python -m backtest.exit_ai --out results` (from okx-bot/).

Question asked at each decision bar of an open position: is selling NOW better than what the bot would do anyway (hold until
the strategy's own exit or the stop)? Target = final net return of the unchanged position minus the net return of selling now.
Every position comes from the live entry rule, and both arms pay the same costs.

Fixed before the first run (nothing is added after seeing results):
  models    ridge regression (runs in the bot without any library) and shallow XGBoost
  scopes    any open position | only positions that are losing
  margins   sell when predicted (hold - sell now) < -m, m in {0, 0.005, 0.01, 0.02}
  rules     non-model baselines: sell a loser after 6 / 12 / 24 bars
  method    walk-forward: the model that judges year Y is trained only on positions closed before Y
  choose    the single best candidate by mean gain per position on 2023-2024
  confirm   it is adopted only if, on 2025 and on 2026 separately, the mean gain per position is positive, the 95% lower
            bound over 2025-2026 (day-clustered) is above zero, and the worst 5% of positions does not get worse
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

from backtest import data as D
from backtest.exit_ml import TRAINING_ONLY
from regime import bias_allows, classify_market
from strategies.base import adx, atr, ema
from strategies.momentum import UNIVERSE, TimeSeriesMomentum4H
from strategies.trend import TrendDonchian

DAY = 86_400_000
BARS = {"4H": DAY // 6, "1D": DAY}
COST = 0.0014
FUNDING_PER_DAY = 0.0003
MARGINS = (0.0, 0.005, 0.01, 0.02)
STEP = {"4H": 2, "1D": 1}                # judge every 8 hours / every day


def year_start(y: int) -> int:
    from datetime import datetime, timezone
    return int(datetime(y, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)


def features(history, side: int, entry: float, stop: float, age: int, best: float, btc, breadth: float) -> list[float]:
    close = [c.c for c in history]
    c = close[-1]
    risk_dist = abs(entry - stop) or entry * 0.01
    a, a_long = atr(history, 14), atr(history, 50) or 1e-12
    roc = lambda n: side * (c / close[-1 - n] - 1.0)
    gap = lambda n: side * (c / ema(close[-4 * n:], n) - 1.0)
    vols = [x.vq for x in history[-21:-1]]
    mu, sd = statistics.fmean(vols), statistics.pstdev(vols) or 1.0
    btc_close = [x.c for x in btc]
    btc_roc = lambda n: side * (btc_close[-1] / btc_close[-1 - n] - 1.0) if len(btc_close) > n else 0.0
    return [side, math.log1p(age), side * (c - entry) / risk_dist, best / risk_dist, (best - side * (c - entry)) / risk_dist,
            roc(3), roc(6), roc(12), roc(24), gap(8), gap(21), gap(55), a / c, a / a_long, adx(history, 14) / 100.0,
            max(-3.0, min(3.0, (history[-1].vq - mu) / sd)), btc_roc(6), btc_roc(24), roc(24) - btc_roc(24),
            side * (2.0 * breadth - 1.0)]


def build(strategy, data: dict, btc_daily: list, bar: str) -> list[dict]:
    """One row per (position, decision bar)."""
    above: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for candles in data.values():
        close = [c.c for c in candles]
        for i in range(55, len(candles)):
            above[candles[i].ts][0] += close[i] > statistics.fmean(close[i - 54:i + 1])
            above[candles[i].ts][1] += 1
    btc_bars = data.get("BTC-USDT-SWAP") or []
    btc_ts = [c.ts for c in btc_bars]
    daily_close = [c.ts + DAY for c in btc_daily]
    states: dict[int, object] = {}
    rows, position = [], 0
    for inst, candles in sorted(data.items()):
        i = 210
        while i < len(candles) - 2:
            signal = strategy.signal_from(inst, candles[max(0, i - 299):i + 1])
            if signal is None:
                i += 1
                continue
            k = bisect.bisect_right(daily_close, candles[i].ts + BARS[bar])
            if k not in states:
                states[k] = classify_market(btc_daily[max(0, k - 300):k])
            if states[k].name == "unknown" or not bias_allows(strategy, signal.side, states[k].btc_bias):
                i += 1
                continue
            e, side = i + 1, 1 if signal.side == "long" else -1
            entry, stop, entry_ts = candles[e].o, signal.stop, candles[e].ts
            if side * (entry - stop) <= 0:
                i += 1
                continue
            exit_idx = exit_px = None
            for j in range(e, len(candles) - 1):
                x = candles[j]
                if (x.l <= stop) if side > 0 else (x.h >= stop):
                    exit_idx, exit_px = j, (min(stop, x.o) if side > 0 else max(stop, x.o))
                    break
                if strategy.exit_for(signal.side, entry_ts, entry, candles[max(0, j - 299):j + 1])[0]:
                    exit_idx, exit_px = j, candles[j + 1].o
                    break
            if exit_idx is None:
                break                                  # still open at the end of the data: outcome unknown
            net = lambda px, bars: side * (px / entry - 1.0) - COST - FUNDING_PER_DAY * bars * BARS[bar] / DAY
            final = net(exit_px, exit_idx - e + 1)
            best = 0.0
            for j in range(e, exit_idx):
                best = max(best, side * (candles[j].c - entry))
                if (j - e) % STEP[bar]:
                    continue
                history = candles[max(0, j - 299):j + 1]
                m = bisect.bisect_right(btc_ts, candles[j].ts)
                up, n = above[candles[j].ts]
                now = net(candles[j + 1].o, j - e + 1)          # decided on this close, filled on the next open
                rows.append({"pos": position, "inst": inst, "ts": candles[j].ts + BARS[bar], "age": j - e + 1,
                             "exit_ts": candles[exit_idx].ts + BARS[bar], "now": now, "final": final,
                             "losing": side * (candles[j].c - entry) < 0,
                             "x": features(history, side, entry, stop, j - e + 1, best, btc_bars[max(0, m - 30):m],
                                           up / n if n else 0.5)})
            position += 1
            i = max(exit_idx, i + 1)
    return rows


def fit_ridge(rows, lam: float = 30.0) -> dict:
    import numpy as np
    x = np.array([r["x"] for r in rows], dtype=float)
    y = np.clip([r["final"] - r["now"] for r in rows], -0.30, 0.30)
    per_pos = defaultdict(int)
    for r in rows:
        per_pos[r["pos"]] += 1
    w = np.array([1.0 / per_pos[r["pos"]] for r in rows])              # every position counts once
    mean, std = x.mean(axis=0), x.std(axis=0)
    std[std < 1e-9] = 1.0
    z = np.column_stack([np.ones(len(x)), np.clip((x - mean) / std, -5, 5)])
    penalty = lam * np.eye(z.shape[1])
    penalty[0, 0] = 0.0
    coef = np.linalg.solve(z.T @ (z * w[:, None]) + penalty, z.T @ (w * y))
    return {"mean": mean.tolist(), "std": std.tolist(), "coef": coef.tolist()}


def ridge_predict(model: dict, x: list[float]) -> float:
    out = model["coef"][0]
    for v, mean, std, c in zip(x, model["mean"], model["std"], model["coef"][1:]):
        out += c * max(-5.0, min(5.0, (v - mean) / std))
    return out


def predictions(rows, kind: str) -> dict[int, float]:
    """row index -> prediction, walk-forward by calendar year."""
    out: dict[int, float] = {}
    for year in (2023, 2024, 2025, 2026):
        start, end = year_start(year), year_start(year + 1)
        train = [r for r in rows if r["exit_ts"] < start]
        test = [i for i, r in enumerate(rows) if start <= r["ts"] < end]
        if len(train) < 500 or not test:
            continue
        if kind == "ridge":
            model = fit_ridge(train)
            for i in test:
                out[i] = ridge_predict(model, rows[i]["x"])
        else:
            import numpy as np
            import xgboost as xgb
            per_pos = defaultdict(int)
            for r in train:
                per_pos[r["pos"]] += 1
            booster = xgb.train({"max_depth": 2, "eta": 0.03, "subsample": 0.8, "colsample_bytree": 0.8, "lambda": 10.0,
                                 "min_child_weight": 8, "seed": 7, "objective": "reg:pseudohubererror", "huber_slope": 0.03},
                                xgb.DMatrix(np.array([r["x"] for r in train]),
                                            label=np.clip([r["final"] - r["now"] for r in train], -0.30, 0.30),
                                            weight=np.array([1.0 / per_pos[r["pos"]] for r in train])), 200)
            for i, p in zip(test, booster.predict(xgb.DMatrix(np.array([rows[i]["x"] for i in test])))):
                out[i] = float(p)
    return out


def apply_policy(rows, sell) -> list[dict]:
    """Per position: the first bar where `sell(i, row)` is true ends it; otherwise the position is unchanged."""
    result: dict[int, dict] = {}
    for i, r in enumerate(rows):
        p = result.get(r["pos"])
        if p is None:
            p = result[r["pos"]] = {"ts": r["ts"], "base": r["final"], "new": r["final"], "sold": False}
        if not p["sold"] and sell(i, r):
            p["new"], p["sold"] = r["now"], True
    return list(result.values())


def score(positions, lo: int, hi: int) -> dict:
    p = [x for x in positions if year_start(lo) <= x["ts"] < year_start(hi)]
    if not p:
        return {"positions": 0}
    gain = [x["new"] - x["base"] for x in p]
    days = defaultdict(list)
    for x, g in zip(p, gain):
        days[x["ts"] // DAY // 5].append(g)                     # 5-day clusters: overlapping positions are not independent
    mean = statistics.fmean(gain)
    clusters = [sum(v - mean for v in g) for g in days.values()]
    se = math.sqrt(sum(c * c for c in clusters) / len(gain) ** 2)
    tail = lambda key: statistics.fmean(sorted(x[key] for x in p)[:max(1, len(p) // 20)])
    pf = lambda key: sum(max(0, x[key]) for x in p) / max(1e-12, -sum(min(0, x[key]) for x in p))
    return {"positions": len(p), "sold_early": sum(x["sold"] for x in p), "gain_pct": round(mean * 100, 4),
            "lcb95_pct": round((mean - 1.96 * se) * 100, 4), "base_mean_pct": round(statistics.fmean(x["base"] for x in p) * 100, 4),
            "new_mean_pct": round(statistics.fmean(x["new"] for x in p) * 100, 4), "base_pf": round(pf("base"), 3),
            "new_pf": round(pf("new"), 3), "base_tail_pct": round(tail("base") * 100, 3), "new_tail_pct": round(tail("new") * 100, 3)}


def study(rows) -> dict:
    candidates = {}
    for kind in ("ridge", "xgb"):
        pred = predictions(rows, kind)
        for scope in ("any", "losing"):
            for m in MARGINS:
                sell = lambda i, r, pred=pred, scope=scope, m=m: (i in pred and pred[i] < -m and (scope == "any" or r["losing"]))
                candidates[f"{kind}|{scope}|m={m}"] = apply_policy(rows, sell)
    for bars in (6, 12, 24):
        candidates[f"rule|sell loser after {bars} bars"] = apply_policy(rows, lambda i, r, b=bars: r["losing"] and r["age"] >= b)
    design = {name: score(p, 2023, 2025) for name, p in candidates.items()}
    chosen = max(design, key=lambda n: design[n].get("gain_pct", -1e9))
    p = candidates[chosen]
    confirm = {k: score(p, lo, hi) for k, lo, hi in (("2025", 2025, 2026), ("2026", 2026, 2027), ("2025_2026", 2025, 2027))}
    both = confirm["2025_2026"]
    adopted = bool(design[chosen]["gain_pct"] > 0 and confirm["2025"].get("gain_pct", -1) > 0
                   and confirm["2026"].get("gain_pct", -1) > 0 and both.get("lcb95_pct", -1) > 0
                   and both["new_tail_pct"] >= both["base_tail_pct"])
    return {"rows": len(rows), "positions": len({r["pos"] for r in rows}), "design_2023_2024": design, "chosen": chosen,
            "confirmation": confirm, "adopted": adopted}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="results")
    ap.add_argument("--cache", default="bt_cache")
    a = ap.parse_args()
    out, cache = Path(a.out), Path(a.cache)
    out.mkdir(parents=True, exist_ok=True)
    instruments = tuple(UNIVERSE) + TRAINING_ONLY
    btc_daily = D.load("BTC-USDT-SWAP", "1D", year_start(2021) - 120 * DAY, cache)
    report = {}
    for name, strategy, bar, since in (("momentum4h", TimeSeriesMomentum4H(), "4H", year_start(2022) - 120 * DAY // 6),
                                       ("trend", TrendDonchian(), "1D", year_start(2021) - 120 * DAY)):
        data = {}
        for inst in instruments:
            try:
                data[inst] = D.load(inst, bar, since, cache)
            except Exception as exc:
                print(f"missing {inst} {bar}: {exc}", flush=True)
        rows = build(strategy, data, btc_daily, bar)
        report[name] = study(rows)
        r = report[name]
        print(name, "positions", r["positions"], "rows", r["rows"], "| chosen", r["chosen"], "| adopted", r["adopted"])
        for k, v in r["design_2023_2024"].items():
            print(f"   design {k}: gain {v.get('gain_pct')}% sold {v.get('sold_early')}/{v.get('positions')}")
        for k, v in r["confirmation"].items():
            print("   confirm", k, v, flush=True)
    (out / "exit_ai.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
