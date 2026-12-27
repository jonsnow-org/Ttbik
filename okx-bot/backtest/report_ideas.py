"""Three rules from an outside report, tested exactly as written: `python -m backtest.report_ideas --cache bt_cache --out results`.

Fixed before the first run: rules below, 0.14% round-trip cost plus 0.01% per 8h funding charge, 30 liquid OKX perpetuals
(20 for pairs), and the acceptance rule: profit factor >= 1.3 in BOTH 2022-2024 and 2025-2026. Nothing is tuned afterwards.

A pairs     weekly, keep pairs whose 90-day log-price spread is stationary (Engle-Granger t < -3.34); enter |z| > 2,
            leave at z = 0, stop at |z| 3.5 or after 20 days.
B breakout  4H, only when ADX > 25 and ATR above its 50-bar mean: close beyond the 20-bar high/low, volume above average,
            VWAP(20) moving the same way; stop 1.5 ATR, target twice the risk.
C reversion 4H, only when ADX < 20 and the Bollinger band is narrower than its 100-bar median: fade a close outside the band,
            leave at the middle band, stop 1.5 ATR, 30 bars at most.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from itertools import combinations
from pathlib import Path

import numpy as np

from backtest import data as D
from backtest.exit_ai import year_start
from backtest.exit_ml import TRAINING_ONLY
from strategies.base import adx, atr
from strategies.momentum import UNIVERSE

DAY = 86_400_000
COST = 0.0014
FUNDING_PER_DAY = 0.0003


def stats(trades: list[tuple[int, float]]) -> dict:
    out = {}
    for name, lo, hi in (("2022_24", 2022, 2025), ("2025_26", 2025, 2027)):
        r = [x for ts, x in trades if year_start(lo) <= ts < year_start(hi)]
        loss = -sum(x for x in r if x < 0)
        out[name] = {"trades": len(r), "pf": round(sum(x for x in r if x > 0) / loss, 3) if loss else None,
                     "avg_pct": round(statistics.fmean(r) * 100, 3) if r else None,
                     "win_pct": round(100 * sum(x > 0 for x in r) / len(r), 1) if r else None}
    out["passes"] = all((out[p]["pf"] or 0) >= 1.3 and out[p]["trades"] >= 30 for p in ("2022_24", "2025_26"))
    return out


def four_hour(data: dict, rule: str) -> list[tuple[int, float]]:
    trades = []
    for candles in data.values():
        close = np.array([c.c for c in candles])
        width: list[float] = []
        i = 130
        while i < len(candles) - 1:
            hist = candles[i - 129:i + 1]
            a, x = atr(hist, 14), candles[i]
            strength = adx(hist, 14)
            window = close[i - 19:i + 1]
            mid, sd = float(window.mean()), float(window.std())
            width.append(4 * sd / mid)
            side = 0
            if rule == "breakout":
                if strength > 25 and a > statistics.fmean(atr(candles[i - k - 29:i + 1 - k], 14) for k in range(0, 50, 5)):
                    prev = candles[i - 20:i]
                    vwap = lambda bars: sum((b.h + b.l + b.c) / 3 * b.vq for b in bars) / max(1e-12, sum(b.vq for b in bars))
                    rising = vwap(candles[i - 19:i + 1]) - vwap(candles[i - 20:i])
                    if x.vq > statistics.fmean(b.vq for b in prev):
                        if x.c > max(b.h for b in prev) and rising > 0:
                            side = 1
                        elif x.c < min(b.l for b in prev) and rising < 0:
                            side = -1
            elif strength < 20 and len(width) >= 100 and width[-1] < statistics.median(width[-100:]):
                if x.c < mid - 2 * sd:
                    side = 1
                elif x.c > mid + 2 * sd:
                    side = -1
            if not side or a <= 0:
                i += 1
                continue
            entry = candles[i + 1].o
            stop = entry - side * 1.5 * a
            target = entry + side * 3.0 * a if rule == "breakout" else None
            j, price = i + 1, None
            while j < len(candles):
                b = candles[j]
                if (b.l <= stop) if side > 0 else (b.h >= stop):
                    price = min(stop, b.o) if side > 0 else max(stop, b.o)     # the stop is assumed first inside a bar
                elif target and ((b.h >= target) if side > 0 else (b.l <= target)):
                    price = target
                elif rule == "reversion" and (side * (b.c - close[j - 19:j + 1].mean()) >= 0 or j - i >= 30):
                    price = b.c
                if price is not None:
                    break
                j += 1
            if price is None:
                break
            days = (j - i) / 6
            trades.append((x.ts, side * (price / entry - 1) - COST - FUNDING_PER_DAY * days))
            i = j + 1
    return trades


def stationary_t(spread: np.ndarray) -> float:
    lag, step = spread[:-1], np.diff(spread)
    X = np.column_stack([np.ones(len(lag)), lag])
    coef, *_ = np.linalg.lstsq(X, step, rcond=None)
    resid = step - X @ coef
    cov = resid @ resid / (len(step) - 2) * np.linalg.inv(X.T @ X)
    return float(coef[1] / math.sqrt(cov[1, 1]))


def pairs(daily: dict) -> list[tuple[int, float]]:
    prices = {i: {c.ts: c.c for c in cs} for i, cs in daily.items()}
    trades = []
    for a, b in combinations(sorted(prices), 2):
        ts = sorted(set(prices[a]) & set(prices[b]))
        x, y = np.log([prices[a][t] for t in ts]), np.log([prices[b][t] for t in ts])
        fit, active, i = None, None, 90
        while i < len(ts):
            if active is None:
                if (i - 90) % 7 == 0:                                   # re-select every week from the past 90 days only
                    X = np.column_stack([np.ones(90), y[i - 90:i]])
                    coef, *_ = np.linalg.lstsq(X, x[i - 90:i], rcond=None)
                    spread = x[i - 90:i] - X @ coef
                    fit = (coef, float(spread.std())) if stationary_t(spread) < -3.34 and spread.std() > 0 else None
                if fit:
                    z = (x[i] - fit[0][0] - fit[0][1] * y[i]) / fit[1]
                    if 2 < abs(z) < 3.5 and i + 1 < len(ts):
                        active = (i + 1, -1 if z > 0 else 1, fit)       # filled at the next close
                        i += 1
                        continue
            else:
                start, side, (coef, sd) = active
                z = (x[i] - coef[0] - coef[1] * y[i]) / sd
                if i > start and (side * z >= 0 or abs(z) >= 3.5 or i - start >= 20):
                    gross = side * ((math.exp(x[i] - x[start]) - 1) - (math.exp(y[i] - y[start]) - 1)) / 2
                    trades.append((ts[start], gross - COST - 0.0001 * (i - start)))
                    active, fit = None, None
            i += 1
    return trades


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="results")
    ap.add_argument("--cache", default="bt_cache")
    a = ap.parse_args()
    out, cache = Path(a.out), Path(a.cache)
    out.mkdir(parents=True, exist_ok=True)
    coins = tuple(UNIVERSE) + TRAINING_ONLY
    load = lambda bar, names, since: {i: d for i in names if (d := D.load(i, bar, since, cache))}
    daily = load("1D", coins[:20], year_start(2021))
    bars = load("4H", coins[:30], year_start(2022) - 120 * DAY // 6)
    report = {}
    for name, run in (("A pairs", lambda: pairs(daily)), ("B breakout", lambda: four_hour(bars, "breakout")),
                      ("C reversion", lambda: four_hour(bars, "reversion"))):
        report[name] = stats(run())
        print(name, report[name], flush=True)
    (out / "report_ideas.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
