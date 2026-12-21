# Strategy research (2026-12-19)

How the bot's methods were chosen. Re-run with `python -m backtest.run` (or the "OKX bot research" workflow); every number below
comes from that run on public OKX perpetual-swap candles. Nothing here promises future profit.

## What published research says (and what we took from it)
- **Trend / time-series momentum with a volatility trailing stop** is the crypto effect that survives costs most often. In
  [arXiv 2602.11708](https://arxiv.org/html/2602.11708v1) (2022-2024 out of sample, Binance perps, fees + slippage + funding) the ATR trailing
  stop was the most valuable part (removing it cut Sharpe 2.41 -> 1.68 and deepened drawdown to -22%); good results sat on a broad plateau
  for a 2.0-3.5 x ATR stop, and medium bars (6H) beat 1H and 1D. Our method: momentum + 2.5 x ATR trailing stop on 4H bars.
- **Cross-sectional (rank-the-coins) momentum is fragile**: a careful re-check ([arXiv 2611.01951](https://arxiv.org/pdf/2611.01951)) found the
  headline factor's Sharpe falls to about zero after fixing data errors, and net returns depend on fee level and illiquid coins. We do not rank coins.
- **Classic oscillator rules (RSI, Bollinger) usually fail after fees** in crypto. We tested RSI(2) mean reversion anyway: it lost in 4 of 5 years.

## Test design (fixed before looking at results)
- Signal on a bar's close, filled at the **next bar's open**; stop checked first inside each bar, a gap through the stop fills at the open.
- Costs: 0.07% per side (taker fee + slippage) and 0.01% funding per 8 h charged on all open positions; second run at 0.12% per side.
- Sizing for this historical baseline: the then-current `risk.size_trade` on a fixed 1000 USDT allocation, at most 3 open positions, leverage cap 3x. The current simulator now also applies portfolio stop-risk (3% maximum) and gross exposure (3x), with a round-trip cost reserve in sizing.
- Windows: each calendar year 2022 (crash), 2023, 2024, 2025, 2026; open trades are closed at each window end.
- Pass rule: profit factor >= 1.3 in at least 3 of 5 years, max drawdown <= 25% over 2022-2026, still profitable at the higher cost.

## Historical baseline results (pre-professional-risk-engine; not current performance)
The table below is the 2026-12-19 baseline run. It predates the cost-inclusive minimum-contract rule, the aggregate portfolio stop-risk cap, the gross-exposure cap and the new market-intelligence gates added on 2026-12-21. **Do not use these figures to describe the current engine.** The current code's authoritative results must come from a fresh successful `OKX bot research` workflow artifact after these changes. Until that run completes, current-strategy performance is unverified.

| candidate | trades | win % | PF | 5y return % | max DD % | high-cost 5y % | years PF>=1.3 | pass |
|---|---|---|---|---|---|---|---|---|
| **4H momentum + BTC regime filter (offered as "Pro")** | 945 | 32 | 1.38 | 116.8 | 20.0 | 100.4 | 4/5 | yes |
| 4H momentum, no filter | 1279 | 32 | 1.38 | 154.9 | 16.6 | 132.5 | 2/5 | no |
| 4H momentum, BTC/ETH/SOL only | 896 | 32 | 1.47 | 187.3 | 18.4 | 164.7 | 2/5 | no |
| 1D momentum, 10 coins | 233 | 30 | 1.70 | 62.0 | 21.0 | 60.0 | 4/5 | yes |
| 1D Donchian trend (existing "Trend") | 79 | 42 | 2.89 | 116.8 | 24.4 | 115.3 | 3/5 | yes |
| RSI(2) mean reversion | 132 | 55 | 0.52 | -11.1 | 11.9 | -12.0 | 0/5 | no |

Per year, Pro: 2022 +20.8%, 2023 +24.0%, 2024 +32.3%, 2025 +19.5%, 2026 +23.7% (max drawdown inside a year up to 26%).
Every 4H momentum variant was profitable in all five years; we offer the one that passed the fixed rule rather than the best-looking one.

## Current-engine validation boundary (2026-12-21)
- The current backtest simulator now applies the same BTC daily regime classification, confidence-derived risk scale, cost-inclusive position sizing, 3% aggregate stop-risk budget and 3x gross exposure ceiling as the live engine.
- Historical OHLCV data in this workflow does **not** reconstruct a reliable, point-in-time history of OKX funding rates, open interest changes or top-of-book spreads for every instrument. The new derivatives-intelligence gates (funding crowding, spread and short-horizon OI changes) therefore remain live safety filters, not historically proven alpha. Their measured impact must be evaluated prospectively from timestamped snapshots before any performance claim is made.
- The OI change sample is maintained in process memory and requires approximately ten minutes to warm up after a restart. A missing sample is treated as unknown, not as evidence of a safe market.
- The result table above is a pre-change baseline; a successful new research workflow must generate and publish the updated artifact before anyone describes the new engine's performance.

## Honest limits
- About ten variants were tested, so the best of them looks better than its true expectation (selection bias). The consistency of the
  whole 4H family across very different years is the main reason for confidence, not the top number.
- Only about a third of trades win; long runs of small stopped losses are normal.
- Backtests ignore order-book depth for larger sizes, exchange outages and liquidation mechanics; funding is charged, never credited.
- The table above is not a result for the 2026-12-21 engine revision. A fresh workflow run must replace it before any strategy-performance claims are made about the current sizing and market-intelligence code.
