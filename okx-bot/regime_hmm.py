"""Probabilistic regime view: a 4-state Gaussian HMM plus Bayesian online changepoint detection, pure stdlib.

Both are strictly causal: the output for bar t uses bars <= t only.

* HMM states are anchored by priors (MAP-EM), so "stress_vol" stays the high-volatility state after every refit instead of
  state indices being shuffled. Emissions are diagonal Gaussians over four features; the forward/backward recursions work
  from log densities with per-step normalisation, Viterbi in pure log space.
* BOCPD is Adams & MacKay (2007) with a Normal-Inverse-Gamma prior (Student-t predictive) and constant hazard. With a
  constant hazard P(run length = 0) always equals the hazard, so the changepoint risk reported is P(run length <= CP_WINDOW).
"""
from __future__ import annotations

import math

STATES = ("trend_up", "trend_down", "range_chop", "stress_vol")
# features: volatility-scaled 5-bar return, log(vol7/vol60), signed Kaufman efficiency (20), breadth mapped to [-1, 1]
PRIOR_MEAN = ((0.8, 0.0, 0.35, 0.6), (-0.8, 0.1, -0.35, -0.6), (0.0, -0.25, 0.0, 0.0), (-0.8, 0.6, -0.2, -0.5))
PRIOR_VAR = (1.0, 0.12, 0.06, 0.30)
PRIOR_STRENGTH = 30.0
SELF_PRIOR, CROSS_PRIOR = 40.0, 1.0
FIT_WINDOW = 250
FIT_ITER = 8
HAZARD = 1.0 / 100.0
CP_WINDOW = 5
MAX_RUN = 120
MIN_BARS = 90


# ------------------------------------------------------------------ features
def _std(xs):
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def log_returns(closes):
    return [math.log(b / a) if a > 0 and b > 0 else 0.0 for a, b in zip(closes, closes[1:])]


def efficiency_ratio(closes, n=20):
    """Signed Kaufman efficiency ratio in [-1, 1]: net move / path length over the last n bars."""
    w = closes[-(n + 1):]
    path = sum(abs(b - a) for a, b in zip(w, w[1:]))
    return (w[-1] - w[0]) / path if path > 0 else 0.0


def features(closes, breadth=None):
    """One row per bar from bar 60 on. `breadth` is an optional list aligned with closes (share of the universe above EMA50)."""
    rets = log_returns(closes)
    rows = []
    for t in range(60, len(closes)):
        long_sd = _std(rets[t - 60:t]) or 1e-9
        r5 = math.log(closes[t] / closes[t - 5]) if closes[t] > 0 and closes[t - 5] > 0 else 0.0
        z = max(-4.0, min(4.0, r5 / (long_sd * math.sqrt(5))))
        vr = math.log(max(_std(rets[t - 7:t]), 1e-9) / max(long_sd, 1e-9))
        er = efficiency_ratio(closes[:t + 1][-21:], 20)
        b = breadth[t] if breadth is not None and t < len(breadth) and breadth[t] is not None else 0.5
        rows.append((z, max(-2.0, min(2.0, vr)), er, 2.0 * b - 1.0))
    return rows


# ------------------------------------------------------------------ HMM
def _log_gauss(x, mean, var):
    return sum(-0.5 * (math.log(2 * math.pi * v) + (a - m) ** 2 / v) for a, m, v in zip(x, mean, var))


class GaussianHMM:
    def __init__(self):
        k = len(STATES)
        self.mean = [list(m) for m in PRIOR_MEAN]
        self.var = [list(PRIOR_VAR) for _ in range(k)]
        self.pi = [1.0 / k] * k
        total = SELF_PRIOR + CROSS_PRIOR * (k - 1)
        self.A = [[(SELF_PRIOR if i == j else CROSS_PRIOR) / total for j in range(k)] for i in range(k)]

    def _emissions(self, X):
        """Per-row emission likelihoods normalised by their row maximum (from log space, so no underflow)."""
        out = []
        for x in X:
            logs = [_log_gauss(x, self.mean[i], self.var[i]) for i in range(len(STATES))]
            top = max(logs)
            out.append([math.exp(v - top) for v in logs])
        return out

    def _forward(self, B):
        k = len(STATES)
        alpha, prev = [], None
        for b in B:
            if prev is None:
                row = [self.pi[i] * b[i] for i in range(k)]
            else:
                row = [b[j] * sum(prev[i] * self.A[i][j] for i in range(k)) for j in range(k)]
            s = sum(row)
            row = [v / s for v in row] if s > 0 else [1.0 / k] * k
            alpha.append(row)
            prev = row
        return alpha

    def _backward(self, B):
        k = len(STATES)
        beta = [[1.0] * k for _ in B]
        for t in range(len(B) - 2, -1, -1):
            nxt = [B[t + 1][j] * beta[t + 1][j] for j in range(k)]
            row = [sum(self.A[i][j] * nxt[j] for j in range(k)) for i in range(k)]
            s = sum(row) or 1.0
            beta[t] = [v / s for v in row]
        return beta

    def fit(self, X, n_iter=FIT_ITER):
        """MAP-EM with the anchoring priors."""
        k, d = len(STATES), len(PRIOR_VAR)
        if len(X) < 2:
            return self
        for _ in range(n_iter):
            B = self._emissions(X)
            alpha, beta = self._forward(B), self._backward(B)
            gamma = []
            for a, b in zip(alpha, beta):
                row = [a[i] * b[i] for i in range(k)]
                s = sum(row) or 1.0
                gamma.append([v / s for v in row])
            xi = [[0.0] * k for _ in range(k)]
            for t in range(len(X) - 1):
                m = [[alpha[t][i] * self.A[i][j] * B[t + 1][j] * beta[t + 1][j] for j in range(k)] for i in range(k)]
                s = sum(map(sum, m))
                if s > 0:
                    for i in range(k):
                        for j in range(k):
                            xi[i][j] += m[i][j] / s
            for i in range(k):
                row = [xi[i][j] + (SELF_PRIOR if i == j else CROSS_PRIOR) for j in range(k)]
                s = sum(row)
                self.A[i] = [v / s for v in row]
                n = sum(g[i] for g in gamma)
                for f in range(d):
                    mu0 = PRIOR_MEAN[i][f]
                    mu = (sum(g[i] * x[f] for g, x in zip(gamma, X)) + PRIOR_STRENGTH * mu0) / (n + PRIOR_STRENGTH)
                    ss = sum(g[i] * (x[f] - mu) ** 2 for g, x in zip(gamma, X))
                    self.mean[i][f] = mu
                    self.var[i][f] = max(1e-3, (ss + PRIOR_STRENGTH * (PRIOR_VAR[f] + (mu - mu0) ** 2)) / (n + PRIOR_STRENGTH))
        return self

    def filter(self, X):
        """Filtered P(state_t | x_1..x_t) for every t."""
        return self._forward(self._emissions(X))

    def viterbi(self, X):
        k = len(STATES)
        if not X:
            return []
        logA = [[math.log(max(v, 1e-300)) for v in row] for row in self.A]
        score = [math.log(max(self.pi[i], 1e-300)) + _log_gauss(X[0], self.mean[i], self.var[i]) for i in range(k)]
        back = []
        for x in X[1:]:
            ptr, new = [], []
            for j in range(k):
                best = max(range(k), key=lambda i: score[i] + logA[i][j])
                ptr.append(best)
                new.append(score[best] + logA[best][j] + _log_gauss(x, self.mean[j], self.var[j]))
            back.append(ptr)
            score = new
        path = [max(range(k), key=lambda i: score[i])]
        for ptr in reversed(back):
            path.append(ptr[path[-1]])
        return [STATES[i] for i in reversed(path)]


# ------------------------------------------------------------------ BOCPD
def bocpd(xs, hazard=HAZARD, window=CP_WINDOW, max_run=MAX_RUN):
    """-> list of P(run length <= window) after each observation (xs should be roughly unit scale)."""
    mu0, k0, a0, b0 = 0.0, 1.0, 1.0, 1.0
    # per run length: probability and NIG sufficient statistics
    probs, mu, kap, alp, bet = [1.0], [mu0], [k0], [a0], [b0]
    const = {}
    out = []
    for n, x in enumerate(xs):
        pred = []
        for i in range(len(probs)):
            a, k = alp[i], kap[i]
            scale2 = bet[i] * (k + 1.0) / (a * k)
            nu = 2.0 * a
            c = const.get(a)
            if c is None:
                c = const[a] = math.lgamma((nu + 1) / 2) - math.lgamma(nu / 2) - 0.5 * math.log(nu * math.pi)
            pred.append(math.exp(c - 0.5 * math.log(scale2) - (nu + 1) / 2 * math.log1p((x - mu[i]) ** 2 / (nu * scale2))))
        grow = [p * q * (1 - hazard) for p, q in zip(probs, pred)]
        cp = sum(p * q * hazard for p, q in zip(probs, pred))
        new = [cp] + grow
        total = sum(new)
        if total <= 0:
            new = [1.0] + [0.0] * len(grow)
            total = 1.0
        new = [v / total for v in new]
        nmu, nkap, nalp, nbet = [mu0], [k0], [a0], [b0]
        for i in range(len(probs)):
            k = kap[i]
            nmu.append((k * mu[i] + x) / (k + 1))
            nkap.append(k + 1)
            nalp.append(alp[i] + 0.5)
            nbet.append(bet[i] + k * (x - mu[i]) ** 2 / (2 * (k + 1)))
        if len(new) > max_run:          # fold the tail into the last kept run length
            new[max_run - 1] += sum(new[max_run:])
            new, nmu, nkap, nalp, nbet = new[:max_run], nmu[:max_run], nkap[:max_run], nalp[:max_run], nbet[:max_run]
        probs, mu, kap, alp, bet = new, nmu, nkap, nalp, nbet
        out.append(sum(probs[:window + 1]) if n > window else 0.0)
    return out


# ------------------------------------------------------------------ public view
def risk_multiplier(probs: dict, p_cp: float) -> float:
    """Continuous multiplier in [0.35, 1]. It can only shrink risk, never add it."""
    m = 1.0 - 0.5 * probs.get("stress_vol", 0.0) - 0.25 * probs.get("range_chop", 0.0) - 0.25 * max(0.0, min(1.0, p_cp))
    return max(0.35, min(1.0, m))


def breadth_series(reference, universe: dict, n: int = 50) -> list:
    """Share of universe instruments closing above their EMA(n), aligned by timestamp with `reference` candles (causal)."""
    k = 2 / (n + 1)
    above = {}
    for rows in universe.values():
        e = None
        for i, c in enumerate(rows):
            e = c.c if e is None else c.c * k + e * (1 - k)
            if i >= n:
                above.setdefault(c.ts, []).append(1.0 if c.c > e else 0.0)
    return [sum(above[c.ts]) / len(above[c.ts]) if c.ts in above else None for c in reference]


_cache: dict = {}


def assess(candles, breadth=None, fit_iter: int = FIT_ITER) -> dict | None:
    """-> {'probs': {state: p}, 'p_cp': float, 'risk_mult': float, 'state': str} or None with too little history."""
    if len(candles) < MIN_BARS:
        return None
    window = candles[-(FIT_WINDOW + 60):]
    b = breadth[-len(window):] if breadth is not None else None
    key = (window[-1].ts, len(window), window[-1].c, window[0].c, None if b is None else b[-1], fit_iter)
    hit = _cache.get(key)
    if hit is not None:
        return hit
    closes = [c.c for c in window]
    X = features(closes, b)
    if len(X) < 10:
        return None
    model = GaussianHMM().fit(X, fit_iter)
    last = model.filter(X)[-1]
    probs = dict(zip(STATES, last))
    rets = log_returns(closes)
    sd = _std(rets) or 1e-9
    p_cp = bocpd([max(-8.0, min(8.0, r / sd)) for r in rets])[-1]
    view = {"probs": probs, "p_cp": p_cp, "risk_mult": risk_multiplier(probs, p_cp), "state": max(probs, key=probs.get)}
    if len(_cache) > 4096:
        _cache.clear()
    _cache[key] = view
    return view
