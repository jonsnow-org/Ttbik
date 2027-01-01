"""Synthetic-data simulation of the OKX bot's daily Trend strategy.

IMPORTANT: the price data here is GENERATED LOCALLY (random, regime-switching
paths). It is NOT real OKX history and NO financial decision may be based on
it. It only shows how the bot's own backtest engine (backtest/sim.py, which
uses risk.size_trade and pays the bot's 0.14% round-trip cost + funding)
behaves on a known stochastic input. No network, no OKX credentials, no
orders. The bot's files are imported read-only and never modified.
"""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOT = HERE.parent.parent / "okx-bot"
sys.path.insert(0, str(BOT))

from marketdata import Candle                      # noqa: E402
from strategies import TrendDonchian               # noqa: E402
from backtest import sim                           # noqa: E402

DAY_MS = 86_400_000
SEED = 20270101
BARS = 1800


def synthetic_daily(symbol_seed: int, n: int = BARS, start_price: float = 100.0) -> list[Candle]:
    """Local synthetic daily OHLCV with alternating trend/chop regimes and jumps."""
    rng = random.Random(symbol_seed)
    ts0 = 1_700_000_000_000
    price = start_price
    out: list[Candle] = []
    regime_days = 0
    drift = 0.0
    vol = 0.018
    for i in range(n):
        if regime_days <= 0:
            regime_days = rng.randint(20, 90)
            drift = rng.choice([-0.006, -0.003, 0.0, 0.003, 0.006])
            vol = rng.choice([0.012, 0.018, 0.03])
        regime_days -= 1
        r = rng.gauss(drift, vol)
        if rng.random() < 0.01:                    # rare shock / crash day
            r = rng.choice([-0.15, -0.10, 0.12])
        o = price
        c = max(1.0, o * math.exp(r))
        wick = abs(rng.gauss(0, vol * 0.6))
        h = max(o, c) * (1 + wick)
        l = min(o, c) * max(0.01, 1 - wick)
        vq = abs(rng.gauss(1_000_000, 250_000)) * (1 + 30 * abs(r))
        out.append(Candle(ts0 + i * DAY_MS, o, h, l, c, vq))
        price = c
    return out


def streaks_and_worst(trades) -> tuple[int, float]:
    worst_streak = cur = 0
    worst_loss = 0.0
    for t in trades:
        worst_loss = min(worst_loss, t.pnl)
        if t.pnl < 0:
            cur += 1
            worst_streak = max(worst_streak, cur)
        else:
            cur = 0
    return worst_streak, worst_loss


def run_case(label: str, fee_side: float, assets: dict[str, list[Candle]]) -> dict:
    strat = TrendDonchian()
    allocation = 1000.0
    res = sim.run([strat], assets, allocation=allocation, fee_side=fee_side)
    m = sim.metrics(res)
    streak, worst = streaks_and_worst(res.trades)
    gross = sum(t.pnl + t.costs for t in res.trades)       # before fees/funding
    costs = sum(t.costs for t in res.trades)
    return {
        "label": label,
        "allocation_usdt": allocation,
        "synthetic_seed": SEED,
        "bars_per_asset": BARS,
        "assets": sorted(assets),
        "trades": m.get("trades", 0),
        "win_rate": m.get("win_rate"),
        "profit_factor": m.get("profit_factor"),
        "return_pct_net_of_costs": m.get("return_pct"),
        "max_drawdown_pct": m.get("max_dd_pct"),
        "largest_loss_usdt": round(worst, 4),
        "max_consecutive_losses": streak,
        "net_pnl_usdt_after_costs": round(sum(t.pnl for t in res.trades), 4),
        "gross_pnl_before_costs_usdt": round(gross, 4),
        "costs_and_funding_usdt": round(costs, 4),
        "cost_drag_usdt": round(gross - sum(t.pnl for t in res.trades), 4),
        "longs": m.get("longs"),
        "shorts": m.get("shorts"),
        "fee_per_side": fee_side,
    }


def main() -> dict:
    assets = {
        "BTC-USDT-SWAP": synthetic_daily(SEED + 1, start_price=30000.0),
        "ETH-USDT-SWAP": synthetic_daily(SEED + 2, start_price=1800.0),
        "SOL-USDT-SWAP": synthetic_daily(SEED + 3, start_price=90.0),
    }
    # 0.0007 per side = the bot's default 0.05% taker + 0.02% slippage (0.14% round trip)
    with_costs = run_case("bot_cost_0.14pct_round_trip", sim.FEE_SIDE, assets)
    zero_fee = run_case("zero_fee_reference", 0.0, assets)
    report = {
        "warning": "SYNTHETIC DATA ONLY - locally generated random price paths, not OKX history. No financial decision may be based on these numbers.",
        "strategy": "trend (TrendDonchian, daily Donchian 55/20 on BTC/ETH/SOL)",
        "engine": "okx-bot/backtest/sim.py (next-open fills, intrabar stop first, tax of fees+funding)",
        "runs": [with_costs, zero_fee],
    }
    out = HERE / "simulation_results.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


if __name__ == "__main__":
    main()
