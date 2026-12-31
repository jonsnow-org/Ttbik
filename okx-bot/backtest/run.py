"""Walk-forward research run: `python -m backtest.run --out results` (from okx-bot/).

Every candidate is replayed on 5 calendar years (2022 bear crash, 2023 recovery, 2024 bull, 2025, 2026) with the same pessimistic
fills and costs, then at a higher cost to see if the edge survives. The pass rule is fixed before looking at results:
profit factor >= 1.3 in at least 3 of the 5 years, max drawdown <= 25% over the whole run, and still profitable at the higher cost.
Nothing is tuned on these numbers; parameters are the round values written in the strategy files.
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import os
import statistics
from datetime import datetime, timezone
from pathlib import Path

import risk
from backtest import data as D
from backtest.sim import metrics, run
import quant
from backtest.portfolio import (
    Overlay, CURRENT_AUTO_CORE_WEIGHTS, PRO_AUTO_CANDIDATE_WEIGHTS, LIQUIDITY_STRESS_PARTICIPATION,
    metrics as portfolio_metrics, run_auto_core,
)
from strategies.lottery import BreakoutLottery
from strategies.momentum import UNIVERSE as MOMENTUM_UNIVERSE, TimeSeriesMomentum, TimeSeriesMomentum4H
from strategies.trend import TrendDonchian


def _cap_leverage(strategy, leverage=1.0):
    """Same strategy with its leverage capped (the no-leverage Auto path trades perps at 1x)."""
    strategy.max_leverage = float(leverage)
    return strategy


def ms(y, m=1, d=1):
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp() * 1000)


YEARS = [2022, 2023, 2024, 2025, 2026]
WARMUP = ms(2021, 3, 1)
MIN_LIQUIDITY_STRESS_COST_INCREASE_PCT = 25.0
# The portfolio replay sells the way the live bot does (risk.LOCK_RULES): shorts of the signal methods lock profit, late.
LIVE_SELL_RULES = {"profit_lock": {k: v for k, v in risk.LOCK_RULES.items() if v}, "lock_intrabar": True}


def promotion_assessment(row: dict) -> tuple[bool, list[str], dict]:
    """Strict, predeclared evidence gate for promoting the 4H challenger into Auto."""
    full = row.get("all") or {}
    high = row.get("all_high_cost") or {}
    stress = row.get("low_liquidity_stress") or {}
    late = row.get("late_period_robustness_2025_2026") or {}
    years = row.get("years") or {}
    annual_pf_count = sum(
        1 for year in YEARS
        if (years.get(year) or years.get(str(year)) or {}).get("profit_factor") is not None
        and float((years.get(year) or years.get(str(year))).get("profit_factor")) >= 1.30
    )
    checks = {
        "full_sample_trades_at_least_200": int(full.get("trades") or 0) >= 200,
        "full_sample_profit_factor_at_least_1_30": float(full.get("profit_factor") or 0) >= 1.30,
        "full_sample_max_drawdown_at_most_20_pct": float(full.get("max_drawdown_pct") or 100) <= 20.0,
        "at_least_4_of_5_years_profit_factor_at_least_1_30": annual_pf_count >= 4,
        "high_cost_profit_factor_at_least_1_15": float(high.get("profit_factor") or 0) >= 1.15,
        "high_cost_return_positive": float(high.get("return_pct") or 0) > 0,
        "low_liquidity_stress_at_least_100_trades": int(stress.get("trades") or 0) >= 100,
        "low_liquidity_stress_profit_factor_at_least_1_15": float(stress.get("profit_factor") or 0) >= 1.15,
        "low_liquidity_stress_return_positive": float(stress.get("return_pct") or 0) > 0,
        "2025_2026_holdout_at_least_100_trades": int(late.get("trades") or 0) >= 100,
        "2025_2026_holdout_profit_factor_at_least_1_30": float(late.get("profit_factor") or 0) >= 1.30,
        "2025_2026_holdout_return_positive": float(late.get("return_pct") or 0) > 0,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    return not blockers, blockers, {
        "annual_years_pf_ge_1_30": annual_pf_count,
        "full_sample": {key: full.get(key) for key in ("trades", "profit_factor", "max_drawdown_pct", "return_pct")},
        "high_cost": {key: high.get(key) for key in ("profit_factor", "return_pct")},
        "low_liquidity_stress": {key: stress.get(key) for key in ("trades", "profit_factor", "return_pct")},
        "holdout_2025_2026": {key: late.get(key) for key in ("trades", "profit_factor", "return_pct")},
    }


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


class MomentumAltcoins(TimeSeriesMomentum):
    """Daily momentum challenger on liquid alts, disjoint from the BTC/ETH/SOL Trend sleeve."""
    id = "momentum_alt"
    instruments = tuple(inst for inst in TimeSeriesMomentum.instruments
                        if inst not in TrendDonchian.instruments)
    max_positions = 5
    risk_per_trade = 0.01


class TrendWide(TrendDonchian):
    """Research only: the unchanged Trend rule (Donchian 55/20, 2xATR stop, downtrend 20-day short) on the
    10-coin liquid universe instead of BTC/ETH/SOL. Same id so the live quant overlay (trail, volatility target,
    correlation clusters) is replayed exactly as for Trend; only the instrument list differs."""
    instruments = MOMENTUM_UNIVERSE


CANDIDATES = [
    ("trend (current, Donchian 55/20, BTC/ETH/SOL)", [TrendDonchian()], "1D", False),
    ("momentum (10 coins, long+short, ATR trail)", [TimeSeriesMomentum()], "1D", False),
    ("momentum + BTC regime filter", [TimeSeriesMomentum()], "1D", True),
    ("momentum long only", [LongOnly()], "1D", False),
    ("momentum core (BTC/ETH/SOL)", [MomentumBTCETH()], "1D", False),
    ("momentum altcoins (1D, ATR trail)", [MomentumAltcoins()], "1D", False),
    ("momentum 4H (10 coins)", [TimeSeriesMomentum4H()], "4H", False),
    ("momentum 4H + BTC regime filter", [TimeSeriesMomentum4H()], "4H", True),
    ("momentum 4H core (BTC/ETH/SOL, live BTC gate)", [Momentum4HCore()], "4H", True),
    ("momentum 4H core + coin 1D confirmation", [Momentum4HCore()], "4H", "asset_daily"),
    ("momentum 4H core + coin 1D + volatility dampening", [Momentum4HCore()], "4H", "asset_daily_vol"),
    ("trend + momentum together", [TrendDonchian(), TimeSeriesMomentum()], "1D", False),
]





def asset_daily_consensus_gate(daily_by_inst: dict[str, list], four_hour_by_inst: dict[str, list] | None = None,
                               *, volatility_dampen: bool = False, timestamp_is_decision: bool = False):
    """Require the coin's own completed 1D trend to agree with its 4H signal.

    Optional volatility dampening only scales risk down when the last 20 completed
    4H returns are more volatile than the preceding 120-return reference window.
    It never increases risk above the baseline and uses no candle after the signal.
    """
    daily_closes = {
        inst: [int(c.ts) + D.BAR_MS["1D"] for c in rows]
        for inst, rows in daily_by_inst.items()
    }
    four_hour_closes = {
        inst: [int(c.ts) + D.BAR_MS["4H"] for c in rows]
        for inst, rows in (four_hour_by_inst or {}).items()
    }
    daily_rule = TimeSeriesMomentum()

    def gate(strat, sig, ts, history=None):
        if strat.bar != "4H":
            return True, 1.0
        decision_ts = int(ts) if timestamp_is_decision else int(ts) + D.BAR_MS["4H"]
        daily_rows = daily_by_inst.get(sig.inst) or []
        closes = daily_closes.get(sig.inst) or []
        daily_idx = bisect.bisect_right(closes, decision_ts) - 1
        if daily_idx < 0:
            return False, 0.0
        daily_history = daily_rows[max(0, daily_idx - 299):daily_idx + 1]
        if len(daily_history) < max(daily_rule.SLOW, daily_rule.EMA_N) + 3:
            return False, 0.0
        daily_side = daily_rule._state(daily_history)
        expected_side = 1 if sig.side == "long" else -1
        if daily_side != expected_side:
            return False, 0.0

        if not volatility_dampen:
            return True, 1.0

        if history is None:
            rows = four_hour_by_inst.get(sig.inst) or []
            stamps = four_hour_closes.get(sig.inst) or []
            idx = bisect.bisect_right(stamps, decision_ts) - 1
            history = rows[max(0, idx - 299):idx + 1] if idx >= 0 else []
        closes_4h = [float(c.c) for c in history[-121:] if float(c.c) > 0]
        if len(closes_4h) < 61:
            return True, 1.0
        returns = [math.log(b / a) for a, b in zip(closes_4h, closes_4h[1:]) if a > 0 and b > 0]
        if len(returns) < 120:
            return True, 1.0
        # Compare the most recent 20 bars with the preceding 100-bar baseline;
        # including the shock window in both terms would dilute the risk signal.
        fast_vol = statistics.pstdev(returns[-20:])
        reference_vol = statistics.pstdev(returns[-120:-20])
        if not math.isfinite(fast_vol) or not math.isfinite(reference_vol) or fast_vol <= 1e-12:
            return True, 1.0
        scale = max(0.35, min(1.0, reference_vol / fast_vol))
        return True, scale

    return gate


def momentum4h_research_gate(btc_daily: list, daily_by_inst: dict[str, list],
                            four_hour_by_inst: dict[str, list], *, volatility_dampen: bool = False):
    """Replay live BTC direction and per-coin 1D confirmation for the 4H research sleeve."""
    btc_direction = btc_gate(btc_daily, require_bias=True)
    asset_direction = asset_daily_consensus_gate(
        daily_by_inst, four_hour_by_inst,
        volatility_dampen=volatility_dampen, timestamp_is_decision=False,
    )

    def gate(strat, sig, ts):
        allowed, market_scale = btc_direction(strat, sig, ts)
        if not allowed:
            return False, 0.0
        allowed, asset_scale = asset_direction(strat, sig, ts)
        return bool(allowed), max(0.0, min(1.0, float(market_scale) * float(asset_scale)))

    return gate

def stress_entry_acceptance_pct(metrics: dict) -> float:
    """Share of filled entries among filled trades plus low-liquidity entry rejections."""
    accepted = max(0, int(metrics.get("trades") or 0))
    rejected = max(0, int(metrics.get("liquidity_rejections") or 0))
    attempted = accepted + rejected
    return round(100.0 * accepted / attempted, 2) if attempted else 0.0


def execution_cost_stress_increase_pct(baseline: dict, stressed: dict) -> float:
    """Percent rise in modeled fees plus slippage under the low-liquidity execution scenario."""
    try:
        base_cost = max(0.0, float(baseline.get("fees") or 0.0)) + max(
            0.0, float(baseline.get("estimated_slippage") or 0.0)
        )
        stress_cost = max(0.0, float(stressed.get("fees") or 0.0)) + max(
            0.0, float(stressed.get("estimated_slippage") or 0.0)
        )
    except (TypeError, ValueError):
        return 0.0
    if base_cost <= 0.0:
        return 0.0
    return round((stress_cost / base_cost - 1.0) * 100.0, 2)


def data_universe_by_bar() -> dict[str, list[str]]:
    """All standalone and Auto-research OHLCV instruments, separated by candle interval."""
    universe: dict[str, set[str]] = {"1D": set(), "4H": set()}
    for _, strategies, bar, _ in CANDIDATES:
        universe.setdefault(bar, set()).update(
            inst for strategy in strategies for inst in strategy.instruments
        )
    portfolio_strategies = {
        "1D": [TrendDonchian(), TrendWide(), BreakoutLottery(), MomentumBTCETH(), MomentumAltcoins()],
        "4H": [TimeSeriesMomentum4H(), Momentum4HCore()],
    }
    for bar, strategies in portfolio_strategies.items():
        universe.setdefault(bar, set()).update(
            inst for strategy in strategies for inst in strategy.instruments
        )
    return {bar: sorted(instruments) for bar, instruments in universe.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="results")
    ap.add_argument("--cache", default="bt_cache")
    a = ap.parse_args()
    out, cache = Path(a.out), Path(a.cache)
    out.mkdir(parents=True, exist_ok=True)
    universe = data_universe_by_bar()
    insts = sorted({inst for instruments in universe.values() for inst in instruments})
    data = {bar: {} for bar in universe}
    for bar, instruments in universe.items():
        for inst in instruments:
            try:
                data[bar][inst] = D.load(inst, bar, WARMUP, cache)
                print(f"{inst} {bar}: {len(data[bar][inst])} bars", flush=True)
            except Exception as e:
                data[bar][inst] = []
                print(f"{inst} {bar}: download failed: {e}", flush=True)
    # OKX exposes only the latest three months of settled funding history.
    # Older periods remain explicitly marked as conservative fallback in the simulator.
    funding = {}
    for inst in insts:
        try:
            funding[inst] = D.load_funding_history(inst, WARMUP, cache)
            print(f"{inst} funding settlements: {len(funding[inst])}", flush=True)
        except Exception as exc:
            funding[inst] = {}
            print(f"{inst} funding history unavailable; conservative fallback will apply: {exc}", flush=True)
    btc = data["1D"].get("BTC-USDT-SWAP", [])
    report = {"generated": datetime.now(timezone.utc).isoformat(), "candidates": []}
    for name, strats, bar, gated in CANDIDATES:
        d = {i: data[bar][i] for s in strats for i in s.instruments if data[bar].get(i)}
        if not d:
            continue
        if gated == "asset_daily":
            gate = momentum4h_research_gate(btc, data["1D"], data["4H"], volatility_dampen=False)
        elif gated == "asset_daily_vol":
            gate = momentum4h_research_gate(btc, data["1D"], data["4H"], volatility_dampen=True)
        else:
            gate = btc_gate(btc, require_bias=bool(gated))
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
    # Portfolio replay: same shared capital, sleeve allocation, portfolio stop-risk and
    # gross-exposure caps across mixed 1D/4H strategies. Copy/Grid are not fabricated:
    # no complete point-in-time leader-position/native-grid history exists in this dataset.
    portfolio_rows = []
    policy_live = quant.load_policy()          # replay the overlay exactly as the live bot applies it
    overlay = Overlay(policy_live, data)
    report["quant_policy"] = {k: v for k, v in policy_live.items()}
    portfolio_candidates = [
        ("current_auto_ohlcv_core", [TrendDonchian(), BreakoutLottery()], CURRENT_AUTO_CORE_WEIGHTS),
        ("trend_only_reference", [TrendDonchian()], {"trend": 0.50}),
        ("trend_wide_10_research", [TrendWide()], {"trend": 0.50}),
        ("momentum_1d_core_reference", [MomentumBTCETH()], {"momentum_core": 0.50}),
        ("trend_plus_momentum_alt_1d", [TrendDonchian(), MomentumAltcoins()], {"trend": 0.40, "momentum_alt": 0.40}),
        ("trend_plus_momentum_4h_core", [TrendDonchian(), Momentum4HCore()], {"trend": 0.40, "momentum4h_core": 0.40}),
        ("trend_plus_momentum_4h_daily_aligned", [TrendDonchian(), Momentum4HCore()], {"trend": 0.40, "momentum4h_core": 0.40}),
        ("trend_plus_momentum_4h_daily_vol_dampened", [TrendDonchian(), Momentum4HCore()], {"trend": 0.40, "momentum4h_core": 0.40}),
        ("auto_with_pro_research_candidate", [TrendDonchian(), TimeSeriesMomentum4H(), BreakoutLottery()], PRO_AUTO_CANDIDATE_WEIGHTS),
        # Predeclared 2026-12-26 (research only, nothing is wired to live): the no-leverage Auto path runs every perp at 1x,
        # and one weight variant moves share from the weak Meme sleeve to Trend. Three runs, fixed beforehand, no further tuning.
        ("current_auto_1x_no_leverage", [_cap_leverage(TrendDonchian()), _cap_leverage(BreakoutLottery())], CURRENT_AUTO_CORE_WEIGHTS),
        ("auto_trend60_meme4", [TrendDonchian(), BreakoutLottery()], {"trend": 0.60, "lottery": 0.04}),
        ("auto_trend60_meme4_1x_no_leverage", [_cap_leverage(TrendDonchian()), _cap_leverage(BreakoutLottery())], {"trend": 0.60, "lottery": 0.04}),
    ]
    for name, strats, weights in portfolio_candidates:
        research_entry_gate = None
        if name == "trend_plus_momentum_4h_daily_aligned":
            research_entry_gate = asset_daily_consensus_gate(
                data["1D"], data["4H"], volatility_dampen=False, timestamp_is_decision=True,
            )
        elif name == "trend_plus_momentum_4h_daily_vol_dampened":
            research_entry_gate = asset_daily_consensus_gate(
                data["1D"], data["4H"], volatility_dampen=True, timestamp_is_decision=True,
            )
        row = {"name": name, "weights": weights,
               "historical_coverage": "OHLCV strategies only; Copy and native OKX Grid excluded (no point-in-time replay dataset)",
               "low_liquidity_participation_pct_avg_volume": round(LIQUIDITY_STRESS_PARTICIPATION * 100, 5)}
        row["years"] = {}
        for y in YEARS:
            replay = run_auto_core(strats, data, start_ts=ms(y), end_ts=ms(y + 1), weights=weights, funding_history=funding, overlay=overlay, **LIVE_SELL_RULES, entry_gate=research_entry_gate)
            row["years"][y] = portfolio_metrics(replay)
        full = run_auto_core(strats, data, start_ts=ms(2022), end_ts=ms(2027), weights=weights, funding_history=funding, overlay=overlay, **LIVE_SELL_RULES, entry_gate=research_entry_gate)
        high = run_auto_core(strats, data, start_ts=ms(2022), end_ts=ms(2027), weights=weights, stress=True, funding_history=funding, overlay=overlay, **LIVE_SELL_RULES, entry_gate=research_entry_gate)
        tight = run_auto_core(strats, data, start_ts=ms(2022), end_ts=ms(2027), weights=weights,
                              stress=True, participation=LIQUIDITY_STRESS_PARTICIPATION, funding_history=funding, overlay=overlay, **LIVE_SELL_RULES,
                              entry_gate=research_entry_gate)
        oos = run_auto_core(strats, data, start_ts=ms(2025), end_ts=ms(2027), weights=weights, funding_history=funding, overlay=overlay, **LIVE_SELL_RULES,
                            entry_gate=research_entry_gate)
        row["all"] = portfolio_metrics(full)
        row["all_high_cost"] = portfolio_metrics(high)
        row["low_liquidity_stress"] = portfolio_metrics(tight)
        row["low_liquidity_acceptance_pct"] = stress_entry_acceptance_pct(row["low_liquidity_stress"])
        row["low_liquidity_cost_increase_pct"] = execution_cost_stress_increase_pct(
            row["all"], row["low_liquidity_stress"]
        )
        row["late_period_robustness_2025_2026"] = portfolio_metrics(oos)
        good_years = sum(1 for m in row["years"].values() if (m.get("profit_factor") or 0) >= 1.3)
        row["good_years"] = good_years
        row["research_screen_pass"] = bool(
            good_years >= 3
            and row["all"].get("max_drawdown_pct", 100) <= 25
            and (row["all_high_cost"].get("return_pct") or -1) > 0
            and (row["late_period_robustness_2025_2026"].get("return_pct") or -1) > 0
            and (row["low_liquidity_stress"].get("return_pct") or -1) > 0
            and (
                row["low_liquidity_stress"].get("liquidity_rejections", 0) > 0
                or (row["low_liquidity_stress"].get("avg_fill_ratio") or 1.0) < 0.90
                or row["low_liquidity_cost_increase_pct"] >= MIN_LIQUIDITY_STRESS_COST_INCREASE_PCT
            )
        )
        row["research_promotion_eligible"], row["research_promotion_blockers"], row["research_promotion_checks"] = promotion_assessment(row)
        row["promotion_eligible"] = row["research_promotion_eligible"]
        row["promotion_blockers"] = row["research_promotion_blockers"]
        row["promotion_checks"] = row["research_promotion_checks"]
        row["pass"] = row["research_screen_pass"]  # backward-compatible screen column; promotion is stricter
        portfolio_rows.append(row)
        print(json.dumps({"portfolio": name, "all": row["all"], "high_cost": row["all_high_cost"],
                          "low_liquidity": row["low_liquidity_stress"],
                          "late_period_2025_2026": row["late_period_robustness_2025_2026"],
                          "research_screen_pass": row["research_screen_pass"],
                          "promotion_eligible": row["promotion_eligible"],
                          "promotion_blockers": row["promotion_blockers"]}), flush=True)
    report["portfolio_candidates"] = portfolio_rows

    pro_row = next((row for row in portfolio_rows if row["name"] == "auto_with_pro_research_candidate"), None)
    pro_eligible, pro_blockers, pro_checks = promotion_assessment(pro_row or {})
    generated_at = datetime.now(timezone.utc)
    policy = {
        "schema_version": 1,
        "strategy_id": "momentum4h",
        "research_candidate": "auto_with_pro_research_candidate",
        "historical_eligible": bool(pro_row is not None and pro_eligible),
        "blockers": pro_blockers if pro_row is not None else ["candidate_missing_from_research_run"],
        "checks": pro_checks,
        "generated_at": generated_at.isoformat(),
        "generated_ts_ms": int(generated_at.timestamp() * 1000),
        "source_commit": os.getenv("GITHUB_SHA", ""),
        "policy_note": "Historical gate only. Live Auto promotion also requires independent forward-paper evidence and is automatically revoked on deterioration.",
    }
    report["promotion_policy"] = policy
    (out / "promotion_policy.json").write_text(json.dumps(policy, indent=2) + "\n")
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
    lines += [
        "",
        "## Shared-capital Auto portfolio replay",
        "",
        "The Auto replay compares current Auto, Trend-only and Trend+momentum challengers on one shared stop-risk budget and gross-exposure ceiling, with next-open fills, OHLCV-derived spread/impact, partial fills, fees and settled/fallback funding.",
        f"Low-liquidity stress caps participation at {LIQUIDITY_STRESS_PARTICIPATION * 100:.5f}% of trailing 20-bar quote volume; the same cap is used in both fill capacity and market-impact estimates.",
        "Research-only challengers are not enabled in live trading by these tests. A historical pass is not a promotion decision or evidence of future profit.",
        "Copy-trader and native OKX Grid are excluded from historical pass/fail because the repository has no complete point-in-time history to reconstruct those decisions without look-ahead.",
        "",
        "| portfolio candidate | trades | PF | return % | max DD % | Sharpe | Sortino | Calmar | high-cost % | low-liquidity % | stress entry acceptance % | execution cost stress % | late period 2025-26 % | actual funding events | fallback funding events | PF>=1.3 years | screen pass | auto-promotion |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for r in portfolio_rows:
        m, h, l, o = r["all"], r["all_high_cost"], r["low_liquidity_stress"], r["late_period_robustness_2025_2026"]
        lines.append(
            f"| {r['name']} | {m.get('trades')} | {m.get('profit_factor')} | {m.get('return_pct')} | "
            f"{m.get('max_drawdown_pct')} | {m.get('sharpe')} | {m.get('sortino')} | {m.get('calmar')} | "
            f"{h.get('return_pct')} | {l.get('return_pct')} | {r['low_liquidity_acceptance_pct']} | "
            f"{r['low_liquidity_cost_increase_pct']} | {o.get('return_pct')} | "
            f"{m.get('actual_funding_events')} | {m.get('conservative_fallback_funding_events')} | {r['good_years']}/5 | "
            f"{'yes' if r['research_screen_pass'] else 'no'} | {'yes' if r['promotion_eligible'] else 'no'} |"
        )
    lines += ["", "Portfolio per year (return % / PF / max DD %):", "",
              "| portfolio candidate | " + " | ".join(map(str, YEARS)) + " |", "|---|" + "---|" * len(YEARS)]
    for r in portfolio_rows:
        cells = [f"{m.get('return_pct')} / {m.get('profit_factor')} / {m.get('max_drawdown_pct')}" for m in r["years"].values()]
        lines.append(f"| {r['name']} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "Strategy correlation uses daily realized P&L observations and is included in results.json under each portfolio candidate's all.daily_strategy_correlation.",
        "The 2025-2026 window is a chronological robustness holdout, not a pristine blind out-of-sample test: earlier standalone research already inspected this period. It is not a point-in-time replay of unavailable Copy/Grid decisions.",
        "OKX history is capped at three months; only realizedRate is treated as observed. Missing/expired rates use a separately counted 1bp one-sided cost at the inferred instrument cadence (8h default).",
        "",
        "## Autonomous promotion policy",
        "",
        f"4H momentum historical eligibility: {'YES' if policy['historical_eligible'] else 'NO'}.",
        "A historical pass is not enough: the bot also requires at least 100 closed forward-paper trades, rolling and lifetime expectancy/PF gates, and a bounded forward drawdown before adding a strategy to Auto. It removes the sleeve automatically when the rolling evidence deteriorates or the policy becomes stale.",
        "Historical blockers: " + (", ".join(policy["blockers"]) if policy["blockers"] else "none"),
    ]
    (out / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
