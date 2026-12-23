"""Delta-neutral funding carry on real data, alone and on top of the current Auto portfolio.

Same rules as the live/paper module (funding_arb): decisions use only rates settled at or before the bar being traded,
fills happen at that 4H bar's open plus slippage on real OKX spot and perpetual prices (so basis drift is real P&L).
Parameters are chosen on 2022-2024 (highest Sharpe); 2025-2026 is reported as the holdout.

Usage:
  python -m backtest.research_funding --cache fa_cache --auto-cache bt_cache --out funding_results.json
"""
from __future__ import annotations

import argparse
import bisect
import itertools
import json
import math
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import funding_arb as F
import regime
from backtest import funding_data

BAR = 4 * 3_600_000
DAY = 86_400_000
YEARS = [2022, 2023, 2024, 2025, 2026]
ALLOC = 1000.0

TAKER = {"spot_fee": 0.0010, "swap_fee": 0.0005, "slippage": 0.0002}
MAKER = {"spot_fee": 0.0008, "swap_fee": 0.0002, "slippage": 0.0001}    # hypothetical: maker legs are not built
STRESS = {"spot_fee": 0.0010, "swap_fee": 0.0005, "slippage": 0.0007}


def ms(y, m=1, d=1):
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp() * 1000)


def year_of(ts):
    return datetime.fromtimestamp(ts / 1000, tz=timezone.utc).year


def prepare(raw: dict, funding_key: str = "funding") -> dict:
    out = {}
    for coin, item in raw.items():
        spot = {r[0]: r for r in item["spot"]}
        swap = {r[0]: r for r in item["swap"]}
        out[coin] = {"spot": spot, "swap": swap, "times": sorted(set(spot) & set(swap)),
                     "funding": sorted(item[funding_key].items())}
        out[coin]["fts"] = [t for t, _ in out[coin]["funding"]]
    return out


def simulate(data: dict, p: F.Params, start: int, end: int, *, funding_haircut: float = 1.0,
             capital_at=None, blocked=None, cooldown_days: float = 1.0) -> dict:
    """capital_at(ts) -> (sleeve USDT, directional share in use); default: the whole allocation.
    blocked(ts, coin) -> True when a directional position already holds that instrument."""
    times = sorted({t for d in data.values() for t in d["times"] if start <= t < end})
    pairs: dict = {}
    realized = fees_paid = funding_got = traded = 0.0
    closed, equity, cooldown, invested = [], [], {}, []
    marks: dict = {}

    def history(coin, ts):
        d = data[coin]
        hi = bisect.bisect_right(d["fts"], ts)
        return d["funding"][max(0, hi - 200):hi]

    def close(coin, ts, spot_px, swap_px, reason):
        nonlocal realized, fees_paid, traded
        x = pairs.pop(coin)
        s, w = spot_px * (1 - p.slippage), swap_px * (1 + p.slippage)
        fee = x["qty_spot"] * s * p.spot_fee + x["base"] * w * p.swap_fee
        pnl = (x["qty_spot"] * s - x["cost_spot"]) - (w - x["swap_entry"]) * x["base"] + x["funding"] - x["fees"] - fee
        realized += pnl
        fees_paid += fee
        traded += x["qty_spot"] * s + x["base"] * w
        cooldown[coin] = ts
        closed.append({"coin": coin, "opened": x["opened"], "closed": ts, "pnl": pnl, "funding": x["funding"],
                       "reason": reason})

    for ts in times:
        sleeve, used = capital_at(ts) if capital_at else (ALLOC, 0.0)
        opens = {}
        for coin, d in data.items():
            if ts in d["spot"] and ts in d["swap"]:
                opens[coin] = (d["spot"][ts][1], d["swap"][ts][1])
        # 1) settlements at this bar's open, for pairs opened before it
        for coin, x in pairs.items():
            d = data[coin]
            lo, hi = bisect.bisect_right(d["fts"], x["last_funding"]), bisect.bisect_right(d["fts"], ts)
            if hi > lo and coin in opens:
                rate = sum(r for _, r in d["funding"][lo:hi])
                rate *= funding_haircut if rate > 0 else 1.0
                got = rate * x["base"] * opens[coin][1]
                x["funding"] += got
                funding_got += got
                x["last_funding"] = d["funding"][hi - 1][0]
        # 2) exits
        for coin in list(pairs):
            if coin not in opens:
                continue
            x, (s, w) = pairs[coin], opens[coin]
            reason = F.exit_reason(history(coin, ts), ts, x["opened"], w / x["swap_entry"] - 1, w / s - 1, p)
            if not reason and blocked and blocked(ts, coin):
                reason = "directional_needs_instrument"
            if reason:
                close(coin, ts, s, w, reason)
        # 3) the 20% cash buffer: hand capital back to directional sleeves, weakest pair first
        if capital_at:
            while pairs and sum(x["capital"] for x in pairs.values()) / ALLOC + used > 1.0 - regime.CASH_RESERVE + 0.02:
                coin = min(pairs, key=lambda c: pairs[c]["annual"])
                if coin not in opens:
                    break
                close(coin, ts, *opens[coin], "capital_needed_by_directional")
        # 4) entries
        n = F.pair_count(sleeve, p)
        if len(pairs) < n:
            found = []
            for coin, (s, w) in opens.items():
                if coin in pairs or ts - cooldown.get(coin, -10 * DAY) < cooldown_days * DAY:
                    continue
                if blocked and blocked(ts, coin):
                    continue
                annual = F.entry_yield(history(coin, ts), ts, p)
                basis = w / s - 1
                if annual is not None and basis >= p.min_entry_basis and abs(basis) <= p.max_basis / 2:
                    found.append((annual, coin, s, w))
            for annual, coin, s, w in sorted(found, reverse=True):
                free = sleeve - sum(x["capital"] for x in pairs.values())
                cap = min(sleeve / n, free)
                if len(pairs) >= n or cap < F.MIN_PAIR_USDT:
                    break
                sp, wp = s * (1 + p.slippage), w * (1 - p.slippage)
                base = cap / 2 * 0.995 / max(sp / (1 - p.spot_fee), wp)
                qty = base / (1 - p.spot_fee)                     # buy grossed up: the fee is taken in coin
                fee = base * wp * p.swap_fee
                spot_fee = qty * sp * p.spot_fee
                pairs[coin] = {"opened": ts, "capital": cap, "base": base, "qty_spot": base, "cost_spot": qty * sp,
                               "swap_entry": wp, "fees": fee, "funding": 0.0, "last_funding": ts, "annual": annual}
                fees_paid += fee + spot_fee
                traded += qty * sp + base * wp
        # 5) mark at the bar close
        for coin, d in data.items():
            if ts in d["spot"] and ts in d["swap"]:
                marks[coin] = (d["spot"][ts][4], d["swap"][ts][4])
        unreal = sum(x["qty_spot"] * marks[c][0] - x["cost_spot"] - (marks[c][1] - x["swap_entry"]) * x["base"]
                     + x["funding"] - x["fees"] for c, x in pairs.items())
        equity.append((ts + BAR, realized + unreal))
        invested.append(sum(x["capital"] for x in pairs.values()) / ALLOC)
    for coin in list(pairs):                                   # close what is left so every cost is counted
        d = data[coin]
        last = [t for t in d["times"] if t < end][-1]
        close(coin, last + BAR, d["spot"][last][4], d["swap"][last][4], "end")
    if equity:
        equity[-1] = (equity[-1][0], realized)
    return {"pnl": equity, "trades": closed, "fees": fees_paid, "funding": funding_got, "traded": traded,
            "invested": sum(invested) / len(invested) if invested else 0.0}


# ------------------------------------------------------------------ metrics
def daily(curve: list[tuple[int, float]]) -> list[tuple[int, float]]:
    """Last equity of each UTC day."""
    out: dict[int, float] = {}
    for ts, value in curve:
        out[(ts - 1) // DAY] = value
    return [(k * DAY, out[k]) for k in sorted(out)]


def stats(curve: list[tuple[int, float]], base: float = ALLOC) -> dict:
    """curve = (ts, equity). Fixed-allocation convention (same as the Auto replay): no compounding of position size."""
    if not curve:
        return {}
    days = daily(curve)
    prev, rets = base, []
    for _, v in days:
        rets.append(v / prev - 1 if prev > 0 else 0.0)
        prev = v
    peak, dd = base, 0.0
    for _, v in curve:
        peak = max(peak, v)
        dd = max(dd, (peak - v) / peak)
    n = len(rets)
    mean = sum(rets) / n
    sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / max(1, n - 1))
    down = math.sqrt(sum(min(0.0, r) ** 2 for r in rets) / n)
    total = days[-1][1] / base - 1
    years = n / 365.25
    by_year, start_value = {}, base
    for y in YEARS:
        rows = [v for t, v in days if year_of(t) == y]
        if rows:
            by_year[y] = round((rows[-1] - start_value) / base * 100, 2)
            start_value = rows[-1]
    return {"return_pct": round(total * 100, 2), "cagr_pct": round(((1 + total) ** (1 / years) - 1) * 100, 2) if total > -1 else None,
            "sharpe": round(mean / sd * math.sqrt(365), 2) if sd > 0 else 0.0,
            "sortino": round(mean / down * math.sqrt(365), 2) if down > 0 else None,
            "max_dd_pct": round(dd * 100, 2), "by_year_pct": by_year}


def arb_stats(res: dict, start: int, end: int) -> dict:
    out = stats([(t, ALLOC + v) for t, v in res["pnl"]])
    wins = sum(t["pnl"] for t in res["trades"] if t["pnl"] > 0)
    losses = -sum(t["pnl"] for t in res["trades"] if t["pnl"] < 0)
    years = (res["pnl"][-1][0] - res["pnl"][0][0]) / (365.25 * DAY) if len(res["pnl"]) > 1 else 1.0
    by_year = {}
    for y in YEARS:
        rows = [t["pnl"] for t in res["trades"] if year_of(t["closed"] - 1) == y]
        gain, loss = sum(v for v in rows if v > 0), -sum(v for v in rows if v < 0)
        by_year[y] = {"closed": len(rows), "pf": round(gain / loss, 2) if loss > 0 else None, "net_usdt": round(gain - loss, 1)}
    out["closed_by_year"] = by_year
    out.update({"pairs": len(res["trades"]), "profit_factor": round(wins / losses, 2) if losses > 0 else None,
                "turnover_per_year": round(res["traded"] / ALLOC / years, 1), "fees_usdt": round(res["fees"], 1),
                "funding_usdt": round(res["funding"], 1), "avg_invested_pct": round(res["invested"] * 100, 1)})
    return out


# ------------------------------------------------------------------ current Auto replay
def auto_replay(cache: Path):
    """The current Auto portfolio with the live quant policy, exactly as backtest.research_quant replays it."""
    import quant
    from backtest import data as D
    from backtest import research_quant as R
    from backtest.portfolio import Overlay, run_auto_core

    data = R.load_data(cache)
    funding = {i: D.load_funding_history(i, R.WARMUP, cache) for i in sorted({n for v in data.values() for n in v})
               if any(data[b].get(i) for b in data)}
    views: dict = {}
    base = Overlay({}, data, views=views)
    models = R.evaluate_meta(R.build_samples(data, base))[1]
    policy = {k: v for k, v in quant.load_policy().items() if v and not k.startswith("funding")}
    strats, weights = R.PORTFOLIOS["current_auto"]
    res = run_auto_core(strats, data, start_ts=ms(2022), end_ts=ms(2027), weights=weights, funding_history=funding,
                        overlay=Overlay(policy, data, models, views) if policy else None)
    return res, data["1D"]["BTC-USDT-SWAP"]


class Capital:
    """Sleeve capital and directional usage at each bar, from the Auto replay and the BTC regime known then."""

    def __init__(self, auto, btc_daily):
        self.btc, self.starts = btc_daily, [c.ts for c in btc_daily]
        self.trades = [(t.entry_ts, t.exit_ts or 10 ** 15, t.notional / ALLOC, t.inst) for t in auto.trades]
        self.states: dict = {}

    def state(self, ts):
        hi = bisect.bisect_right(self.starts, ts - DAY)          # only closed daily candles
        if hi not in self.states:
            self.states[hi] = regime.classify_market(self.btc[max(0, hi - 300):hi]).name
        return self.states[hi]

    def used(self, ts):
        return sum(n for a, b, n, _ in self.trades if a <= ts < b)

    def __call__(self, ts):
        used = self.used(ts)
        return regime.funding_weight(self.state(ts), used) * ALLOC, used

    def blocked(self, ts, coin):
        return any(a <= ts < b and i == f"{coin}-USDT-SWAP" for a, b, _, i in self.trades)


def combine(auto, arb) -> list[tuple[int, float]]:
    times = sorted({t for t, _ in auto.equity} | {t for t, _ in arb["pnl"]})
    a_ts, a_v = [t for t, _ in auto.equity], [v for _, v in auto.equity]
    b_ts, b_v = [t for t, _ in arb["pnl"]], [v for _, v in arb["pnl"]]
    out = []
    for t in times:
        i, j = bisect.bisect_right(a_ts, t), bisect.bisect_right(b_ts, t)
        out.append((t, (a_v[i - 1] if i else ALLOC) + (b_v[j - 1] if j else 0.0)))
    return out


GRID = {"lookback_days": [3, 7, 14], "entry_annual": [0.05, 0.10, 0.15, 0.20], "breakeven_days": [7, 14, 30],
        "exit_days": [3, 7], "min_hold_days": [3.0, 7.0]}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", default="fa_cache")
    ap.add_argument("--auto-cache", default="bt_cache")
    ap.add_argument("--out", default="funding_results.json")
    a = ap.parse_args()
    raw = funding_data.load(Path(a.cache))
    data = prepare(raw)
    start, end = ms(2022), ms(2027)
    report = {"data_end": max(d["times"][-1] for d in data.values())}

    report["funding_annual_pct"] = {
        coin: {y: round(sum(r for t, r in d["funding"] if year_of(t) == y) /
                        max(1, len({t // DAY for t, _ in d["funding"] if year_of(t) == y})) * 36500, 2) for y in YEARS}
        for coin, d in data.items()}

    grid = []
    for values in itertools.product(*GRID.values()):
        params = replace(F.PARAMS, **dict(zip(GRID, values)), **TAKER)
        m = arb_stats(simulate(data, params, ms(2022), ms(2025)), ms(2022), ms(2025))
        grid.append({"params": dict(zip(GRID, values)), "design": m})
    grid.sort(key=lambda r: (r["design"]["sharpe"], r["design"]["return_pct"]), reverse=True)
    chosen = grid[0]["params"]
    report["grid_size"] = len(grid)
    report["grid_design_positive"] = sum(r["design"]["return_pct"] > 0 for r in grid)
    report["grid_top5"] = grid[:5]
    report["chosen"] = chosen
    report["shipped"] = {k: getattr(F.PARAMS, k) for k in GRID}
    print("chosen", chosen, flush=True)

    auto, btc = auto_replay(Path(a.auto_cache))
    capital = Capital(auto, btc)
    report["auto"] = stats(auto.equity)

    binance = prepare(raw, "binance")
    report["scenarios"] = {}
    for label, params_over in (("chosen", chosen), ("shipped", report["shipped"])):
        rows = {}
        for name, costs, haircut, source in (("taker", TAKER, 1.0, data), ("maker", MAKER, 1.0, data),
                                             ("stress", STRESS, 0.75, data), ("binance_taker", TAKER, 1.0, binance),
                                             ("zero_cost", {"spot_fee": 0.0, "swap_fee": 0.0, "slippage": 0.0}, 1.0, data)):
            params = replace(F.PARAMS, **params_over, **costs)
            alone = simulate(source, params, start, end, funding_haircut=haircut)
            sleeve = simulate(source, params, start, end, funding_haircut=haircut, capital_at=capital, blocked=capital.blocked)
            row = {"alone": arb_stats(alone, start, end), "sleeve": arb_stats(sleeve, start, end),
                   "combined": stats(combine(auto, sleeve)),
                   "holdout_alone": arb_stats(simulate(source, params, ms(2025), end, funding_haircut=haircut), ms(2025), end)}
            rows[name] = row
            print(label, name, json.dumps(row), flush=True)
        report["scenarios"][label] = rows
    print("auto", json.dumps(report["auto"]))
    print("funding", json.dumps(report["funding_annual_pct"]))
    Path(a.out).write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
