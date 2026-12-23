"""Meta-labelling: should a primary strategy signal be taken? Pure stdlib.

* Triple-barrier labels: entry at the NEXT bar's open, stop from the signal, take-profit at TP_R times the stop distance,
  time barrier MAX_BARS. A bar touching both barriers counts as the stop. y = 1 only when the take-profit is hit first.
* L2-regularised logistic regression (Newton / IRLS) with Platt calibration fitted on a later, purged slice.
* Purged walk-forward validation: a model that scores a test block is trained only on labels that had already ended
  (plus an embargo) before that block began. There is no look-ahead anywhere: features use bars up to the signal bar.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from strategies.base import atr, ema

TP_R = 2.0
MAX_BARS = 40
L2 = 5.0
EMBARGO_MS = 5 * 86_400_000
FEATURE_NAMES = ("p_aligned", "p_against", "p_stress", "p_chop", "p_cp", "vol_ratio", "efficiency", "atr_pct",
                 "ema_dist", "xs_rank", "direction", "is_4h")


# ------------------------------------------------------------------ features / labels
def features(history, side: str, view: dict | None, xs_rank: float | None, bar: str = "1D") -> list[float] | None:
    """Inputs known at the signal bar's close. None when there is not enough history."""
    if len(history) < 61 or view is None:
        return None
    d = 1.0 if side == "long" else -1.0
    closes = [c.c for c in history[-200:]]
    last = closes[-1]
    a14 = atr(history, 14)
    a50 = atr(history, 50)
    if last <= 0 or a14 <= 0 or a50 <= 0:
        return None
    path = sum(abs(y - x) for x, y in zip(closes[-21:], closes[-20:]))
    er = d * (closes[-1] - closes[-21]) / path if path > 0 else 0.0
    dist = d * (last - ema(closes, 50)) / a14
    probs = view["probs"]
    up, down = probs.get("trend_up", 0.0), probs.get("trend_down", 0.0)
    rank = 0.5 if xs_rank is None else xs_rank
    return [up if d > 0 else down, down if d > 0 else up, probs.get("stress_vol", 0.0), probs.get("range_chop", 0.0),
            view.get("p_cp", 0.0), math.log(a14 / a50), er, min(0.5, a14 / last), max(-10.0, min(10.0, dist)),
            d * (rank - 0.5), d, 1.0 if bar == "4H" else 0.0]


def triple_barrier(candles, i: int, side: str, stop: float, tp_r: float = TP_R, max_bars: int = MAX_BARS,
                   cost: float = 0.0014) -> tuple[int, float, int] | None:
    """Label a signal issued at the close of candles[i]. -> (y, net R multiple, index of the exit bar).
    None when the label is not yet known (not enough future bars) or the entry gapped through the stop."""
    if i + 1 >= len(candles):
        return None
    d = 1 if side == "long" else -1
    entry = candles[i + 1].o
    risk_px = d * (entry - stop)
    if risk_px <= 0 or entry <= 0:
        return None
    target = entry + d * tp_r * risk_px
    cost_r = cost * entry / risk_px
    end = min(len(candles) - 1, i + max_bars)
    for j in range(i + 1, end + 1):
        c = candles[j]
        if (c.l <= stop) if d > 0 else (c.h >= stop):
            fill = min(stop, c.o) if d > 0 else max(stop, c.o)
            return 0, d * (fill - entry) / risk_px - cost_r, j
        if (c.h >= target) if d > 0 else (c.l <= target):
            return 1, tp_r - cost_r, j
    if end < i + max_bars:
        return None
    return 0, d * (candles[end].c - entry) / risk_px - cost_r, end


# ------------------------------------------------------------------ logistic regression
def _solve(a, b):
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            m[piv][col] = 1e-12
        m[col], m[piv] = m[piv], m[col]
        for r in range(col + 1, n):
            f = m[r][col] / m[col][col]
            if f:
                for k in range(col, n + 1):
                    m[r][k] -= f * m[col][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))) / m[r][r]
    return x


def sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def fit_logistic(X, y, l2: float = L2, iters: int = 25):
    """-> weights [intercept, w1..wd]; the intercept is not penalised."""
    d = len(X[0]) + 1
    w = [0.0] * d
    rows = [[1.0] + list(x) for x in X]
    for _ in range(iters):
        g = [0.0] * d
        h = [[0.0] * d for _ in range(d)]
        for x, t in zip(rows, y):
            p = sigmoid(sum(a * b for a, b in zip(w, x)))
            e, s = p - t, max(p * (1 - p), 1e-6)
            for i in range(d):
                g[i] += e * x[i]
                sx = s * x[i]
                for j in range(i, d):
                    h[i][j] += sx * x[j]
        for i in range(d):
            for j in range(i):
                h[i][j] = h[j][i]
        for i in range(1, d):
            g[i] += l2 * w[i]
            h[i][i] += l2
        h[0][0] += 1e-9
        step = _solve(h, g)
        w = [a - b for a, b in zip(w, step)]
        if max(map(abs, step)) < 1e-7:
            break
    return w


def _standardize(X):
    d = len(X[0])
    mean = [sum(x[i] for x in X) / len(X) for i in range(d)]
    sd = [math.sqrt(sum((x[i] - mean[i]) ** 2 for x in X) / len(X)) or 1.0 for i in range(d)]
    return mean, sd


def _apply(x, mean, sd):
    return [max(-5.0, min(5.0, (v - m) / s)) for v, m, s in zip(x, mean, sd)]


def fit_model(samples: list[dict], l2: float = L2, embargo_ms: int = EMBARGO_MS) -> dict | None:
    """samples: {'t0', 't1', 'x', 'y', 'r'}. LR on the first 75% (purged), Platt on the last 25%."""
    rows = sorted(samples, key=lambda s: s["t0"])
    if len(rows) < 200:
        return None
    cut = rows[int(len(rows) * 0.75)]["t0"]
    train = [s for s in rows if s["t1"] < cut - embargo_ms]
    calib = [s for s in rows if s["t0"] >= cut]
    if len(train) < 100 or len(calib) < 50 or len({s["y"] for s in train}) < 2:
        return None
    mean, sd = _standardize([s["x"] for s in train])
    w = fit_logistic([_apply(s["x"], mean, sd) for s in train], [s["y"] for s in train], l2)
    scores = [w[0] + sum(a * b for a, b in zip(w[1:], _apply(s["x"], mean, sd))) for s in calib]
    platt = [1.0, 0.0]
    if len({s["y"] for s in calib}) == 2:
        b, a = fit_logistic([[z] for z in scores], [s["y"] for s in calib], l2=1.0)
        platt = [max(0.0, a), b]          # a non-positive slope means the score carries no usable information
    wins = [s["r"] for s in rows if s["y"] == 1]
    rest = [s["r"] for s in rows if s["y"] == 0]
    return {"features": list(FEATURE_NAMES), "mean": mean, "sd": sd, "w": w, "platt": platt,
            "win_r": sum(wins) / len(wins) if wins else 0.0, "loss_r": sum(rest) / len(rest) if rest else -1.0,
            "base_rate": len(wins) / len(rows), "n": len(rows), "trained_through": max(s["t1"] for s in rows)}


def predict(model: dict, x: list[float]) -> tuple[float, float]:
    """-> (calibrated P(TP before stop), expected R multiple)."""
    z = model["w"][0] + sum(a * b for a, b in zip(model["w"][1:], _apply(x, model["mean"], model["sd"])))
    p = sigmoid(model["platt"][0] * z + model["platt"][1])
    return p, p * model["win_r"] + (1 - p) * model["loss_r"]


def payoff_ratio(model: dict) -> float:
    return model["win_r"] / -model["loss_r"] if model["loss_r"] < 0 else 0.0


def walk_forward(samples: list[dict], block_starts: list[int], embargo_ms: int = EMBARGO_MS):
    """For each block [start, next start) train on labels that ended before start - embargo, then score the block.
    -> (list of (sample, p, er), {block start: model or None})."""
    out, models = [], {}
    edges = list(block_starts) + [float("inf")]
    for lo, hi in zip(edges, edges[1:]):
        model = fit_model([s for s in samples if s["t1"] < lo - embargo_ms], embargo_ms=embargo_ms)
        models[lo] = model
        if model is None:
            continue
        for s in samples:
            if lo <= s["t0"] < hi:
                out.append((s,) + predict(model, s["x"]))
    return out, models


def auc(scored) -> float | None:
    """scored: [(p, y)]; rank-based AUC with tie handling."""
    rows = sorted(scored)
    pos = sum(y for _, y in rows)
    neg = len(rows) - pos
    if not pos or not neg:
        return None
    rank_sum, i = 0.0, 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j][0] == rows[i][0]:
            j += 1
        rank_sum += (i + j + 1) / 2 * sum(y for _, y in rows[i:j])
        i = j
    return (rank_sum - pos * (pos + 1) / 2) / (pos * neg)


def brier(scored) -> float:
    return sum((p - y) ** 2 for p, y in scored) / len(scored)


def save(model: dict, path: Path) -> None:
    Path(path).write_text(json.dumps(model, indent=1) + "\n")


def load(path: Path) -> dict | None:
    """Fail closed to 'no model' on anything malformed."""
    try:
        m = json.loads(Path(path).read_text())
        d = len(FEATURE_NAMES)
        if m["features"] != list(FEATURE_NAMES) or len(m["w"]) != d + 1 or len(m["mean"]) != d or len(m["sd"]) != d:
            return None
        nums = m["w"] + m["mean"] + m["sd"] + m["platt"] + [m["win_r"], m["loss_r"]]
        if not all(math.isfinite(float(v)) for v in nums) or any(float(v) <= 0 for v in m["sd"]):
            return None
        return m
    except (OSError, ValueError, KeyError, TypeError):
        return None
