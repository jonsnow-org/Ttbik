# OKX bot strategy research (2026-12-21)

This report is the successful GitHub Actions walk-forward run for commit `1b346807ee6c000ba3edcf8bf578071f8c76791e`. It reruns the simulator after the professional risk-engine update. It is historical research, not a live result or a promise of future profit.

## Research design

- Public OKX perpetual-swap OHLCV candles; separate calendar-year windows 2022, 2023, 2024, 2025 and 2026.
- Signal at a closed candle; enter at the next candle open. Stops are checked before targets inside a candle; gaps through a stop fill at the next open.
- Legacy standalone-strategy cost scenario: 0.07% per side for fees plus slippage, and a conservative one-sided 0.01% funding charge every eight hours on open positions. Stress scenario: 0.12% per side. These older single-strategy results do not credit funding receipts. The new shared-capital portfolio replay uses actual signed `realizedRate` settlements when observed, and a separately counted one-sided fallback at the inferred settlement cadence.
- The current simulator uses the same BTC daily regime classifier and confidence-derived risk scale, cost-inclusive sizing, 3% aggregate portfolio stop-risk budget and 3x gross-exposure ceiling as the current engine. It keeps a fixed 1,000 USDT allocation; total five-year return is a simple return on that fixed allocation, not a compounded CAGR.
- Pass rule: PF >= 1.3 in at least three of five years, full-window maximum drawdown <=25%, and positive return under the higher-cost scenario.
- The backtest uses current listed instrument histories and does not include delisted assets in a historical constituent universe. Survivorship and strategy-selection bias remain limitations.

## Current walk-forward results

| Candidate | Bar | Trades | Win % | PF | Total return % | Mean annual %* | Max DD % | Sharpe | High-cost return % | Years PF >= 1.3 | Pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Trend — Donchian 55/20, BTC/ETH/SOL | 1D | 79 | 42 | 2.79 | 61.2 | 12.3 | 15.1 | 0.73 | 59.6 | 4/5 | Yes |
| Momentum — 10 coins, long/short, ATR trail | 1D | 233 | 30 | 1.56 | 24.2 | 4.9 | 13.5 | 0.56 | 22.9 | 4/5 | Yes |
| Momentum + BTC regime filter | 1D | 213 | 25 | 1.38 | 15.9 | 3.2 | 11.9 | 0.38 | 14.8 | 2/5 | No |
| Momentum long-only | 1D | 147 | 20 | 1.48 | 15.6 | 3.1 | 8.8 | 0.44 | 14.7 | 2/5 | No |
| Momentum core — BTC/ETH/SOL | 1D | 174 | 28 | 1.76 | 41.6 | 8.4 | 14.1 | 0.83 | 39.8 | 3/5 | Yes |
| Momentum — 10 coins | 4H | 1,279 | 32 | 1.22 | 47.4 | 9.5 | 13.8 | 0.66 | 33.9 | 2/5 | No |
| Pro — 4H momentum + BTC regime filter | 4H | 945 | 32 | 1.34 | 54.5 | 11.0 | 16.0 | 0.74 | 44.8 | 3/5 | Yes |
| Momentum core — BTC/ETH/SOL | 4H | 897 | 32 | 1.34 | 71.5 | 14.4 | 12.5 | 0.86 | 56.8 | 3/5 | Yes |
| RSI(2) mean reversion | 1D | 132 | 55 | 0.57 | -4.1 | -0.8 | 4.6 | -0.74 | -4.4 | 1/5 | No |
| Trend + momentum | 1D | 224 | 31 | 1.37 | 17.4 | 3.5 | 14.2 | 0.40 | 16.1 | 3/5 | Yes |

*Mean annual return is the five-year simple return divided by five; it is not an annualized compound return.

## Calendar-year results

Values are `return % / profit factor / max drawdown %`.

| Candidate | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|
| Trend Donchian | 2.9 / 1.33 / 8.2 | 23.4 / 3.45 / 14.1 | 8.3 / 2.10 / 15.2 | 1.2 / 1.18 / 6.3 | 14.5 / 5.40 / 5.9 |
| Pro 4H + BTC filter | 6.3 / 1.24 / 7.0 | 12.5 / 1.38 / 8.9 | 25.1 / 1.79 / 18.1 | 1.6 / 1.05 / 7.7 | 10.6 / 1.31 / 10.3 |
| 4H momentum core | -7.0 / 0.83 / 12.0 | 39.5 / 1.93 / 11.8 | 17.5 / 1.43 / 10.9 | -1.6 / 0.96 / 9.1 | 23.4 / 1.58 / 12.9 |
| 1D momentum core | 5.5 / 1.62 / 6.2 | 22.8 / 3.29 / 10.1 | 4.9 / 1.28 / 16.9 | 2.1 / 1.21 / 6.6 | 11.0 / 2.41 / 5.9 |

## Automatic promotion policy

The historical `Pass` column above records the legacy research screen; it is not an instruction to enable a strategy. In particular, Pro 4H's 3/5 annual PF result (2022 and 2025 below 1.30) does not meet the new four-of-five-year promotion requirement. The new portfolio challenger is assessed independently in every current research run.

A candidate can enter Auto only when all predeclared historical conditions pass: at least 200 full-sample trades; full-sample PF >= 1.30 and max drawdown <= 20%; PF >= 1.30 in at least four of five calendar years; high-cost PF >= 1.15 with positive return; low-liquidity stress has at least 100 trades, PF >= 1.15 and positive return; and the 2025-2026 robustness holdout has at least 100 trades, PF >= 1.30 and positive return. The 2025-2026 period is a robustness holdout, not a pristine blind out-of-sample dataset.

The daily GitHub Actions workflow publishes `strategy_promotion_policy.json` only after the unit suite and complete walk-forward run succeed. The bot then requires a separate 100-trade Pro paper-forward sample (PF >= 1.30, net positive, max drawdown <= 10%), a latest-50 PF >= 1.10 with positive net P&L, and lifetime PF >= 1.15 with both realized and marked-to-market drawdown <= 12%. After activation it automatically removes the sleeve if latest-50 PF falls below 1.0 or net P&L turns negative, lifetime PF falls below 1.05, realized or marked-to-market drawdown exceeds 15%, or the policy/observer becomes stale.

This governor is deterministic and evidence-based; it does not claim to be a trained neural network. It never changes per-user mode, login, capital, consent or start state. It only adds/removes the strategy sleeve for users who already chose Auto, with all existing position sizing and live safety gates unchanged. A missing, failed or stale research run fails closed and leaves the candidate out of Auto.

## Interpretation and operating implications

- **Trend is the strongest quality result in this run:** PF 2.79, 15.1% maximum drawdown and positive higher-cost return. Its sample is only 79 trades, so the attractive PF must be treated cautiously.
- **Pro passes the predeclared rule but is not a high-confidence statistical edge yet:** 945 trades, PF 1.34, 16.0% maximum drawdown and 44.8% higher-cost five-year return. The annual PF fell below 1.3 in 2022 and 2025; the filter is not uniformly effective.
- The 4H core momentum variant has the highest five-year return among the listed 4H variants and a lower drawdown than Pro, but it lost in 2022 and 2025. It should remain a research candidate, not silently replace the user-facing Pro method.
- Daily BTC-regime filtering did not pass for the 1D 10-coin variant; do not assume a filter always improves a strategy.
- RSI(2) mean reversion remains rejected.
- These results support controlled paper-forward validation, not automatic increases in leverage or allocations. Use low allocations and compare realized fills, funding, fees and slippage against the simulator before expanding.

## Shared-capital Auto portfolio replay (2026-12-21)

The research workflow now runs a mixed-timeframe 1D/4H portfolio replay in addition to the legacy single-strategy replays. It reuses the strategy implementations, BTC regime classifier and live risk sizing rules, and applies one common portfolio stop-risk budget, one gross-exposure ceiling and the maximum open-position limit across all sleeves. The core candidates are:
- **Current Auto OHLCV core:** Trend + Meme breakout, with dynamic allocation only to sleeves with a contemporaneous eligible signal.
- **Auto + Pro research candidate:** the same core plus 4H Pro as a challenger. This is a research candidate, not automatically promoted to live Auto.

The simulator enters/exits at the next bar open, checks stop gaps against the opening price, estimates spread from the last completed candle's range, estimates market impact from order size versus prior rolling quote volume, caps participation, simulates partial fills and rejects very small fills. It charges taker fees and funding and includes higher-cost and lower-liquidity stress runs. Metrics include expectancy, PF, max drawdown, Sharpe, Sortino, Calmar, partial-fill/rejection counts, fee/funding/slippage estimates, per-strategy results and daily realized-P&L correlation. The 2025-2026 window is reported separately as a chronological holdout for this portfolio simulator. It is not a pristine blind test: the standalone strategy research previously inspected this period, so interpretation must account for that selection history. OKX's public funding-history endpoint is limited to three months. The simulator uses the actual `realizedRate` field at its exact settlement timestamp; it never treats the predicted `fundingRate` as a settled value. Outside the observed window, it charges a conservative one-sided cost at the instrument's inferred settlement cadence (8h default when there are no observed timestamps). History rows missing `realizedRate` are also charged the fallback. The report distinguishes actual settlements from fallback events.

**Forward dataset collection:** While the bot engine is running with active users, it now records a non-user-specific market context snapshot every five minutes (funding, OI, OI change, bid/ask spread, executable-side depth and book timestamp), Auto decisions and weights, current public Copy-leader position snapshots and the followed-leader selection, plus native Grid opportunity parameters. This builds a point-in-time SQLite research dataset without storing credentials or private account data. The collector runs asynchronously so it cannot delay stop reconciliation or position management.

**Coverage boundary:** Copy-trader decisions cannot be replayed point-in-time from a current public leaderboard/history response, and a native OKX Grid's complete internal order/fill path is not in the OHLCV archive. These sleeves are therefore excluded from historical portfolio pass/fail rather than fabricated. They need timestamped forward snapshots before a future full Auto replay can include them. Historical OHLCV cannot reconstruct historical order-book depth; spread/impact are explicit proxies, not observed L2 execution. This report does not authorize increasing leverage or capital.

## Live-only market intelligence not proven by this OHLCV backtest

Funding crowding, current top-of-book spread and the rolling ten-minute open-interest change are checked by the live signal path. The research data does not provide a reliable point-in-time history of those fields across all tested instruments, so the effect of these live filters is **not represented** in the results above.

After a process restart, each instrument's OI sample needs approximately ten minutes to build. During that warm-up the live signal is blocked; it is not treated as neutral. Continue recording timestamped funding, spread and OI snapshots before attempting a future historical replay of these filters.

## Limitations

- Only a limited set of variants was tested; selection bias remains.
- The current instrument list reflects instruments available now. Delisted-token survivorship bias is not removed.
- Candle backtests cannot fully model queue position, order-book depth, partial fills, API outages, liquidation mechanics or the exact execution of native OKX grid bots.
- Funding is conservatively charged only; actual funding can be positive or negative and varies over time.
- The Auto confidence score is a deterministic weighted indicator score (ADX 40%, 20-day momentum 35%, EMA alignment 25%, volatility adjusted). It is not a trained neural network or a calibrated probability of profit.
- The live funding/OI/spread filters remain operational safeguards until timestamped data and out-of-sample validation establish their effect.
- Past performance does not guarantee future results. This system is experimental and can lose the entire allocated amount.

## Quant engine study (2026-12-23)

Rule fixed before reading results: a component is switched on only if on 2022-2024 it raises the mean Sharpe of three
portfolios (current Auto, Auto with Pro, trend + 4H) without raising their mean max drawdown. 2025-2026 may only veto.
That window was already inspected by earlier research, so it is a robustness check, not a blind test.
Reproduce: `python -m backtest.research_quant --cache bt_cache --out quant_results`.

### Full replay before and after (PF / return % / max DD % / Sharpe), 2022-2026

"Before" = no overlay. "After" = the final live policy (volatility targeting, correlation cap, trend-only trailing stop).

| Portfolio | Before | After |
|---|---|---|
| Current Auto | 2.30 / 23.71 / 9.39 / 0.684 | 2.44 / 24.36 / 8.99 / 0.713 |
| Trend only (sleeve in the earlier study) | 2.70 / 30.46 / 9.60 / 0.765 | 2.84 / 30.93 / 9.68 / 0.786 |
| 1D momentum core | 1.73 / 20.76 / 8.35 / 0.842 | 1.75 / 20.82 / 8.23 / 0.856 |
| Trend + 1D momentum alts | 1.33 / 6.83 / 9.27 / 0.328 | 1.26 / 5.21 / 9.63 / 0.261 (worse) |
| Trend + 4H momentum | 1.38 / 17.67 / 9.11 / 0.671 | 1.39 / 17.71 / 8.69 / 0.698 |
| Auto with Pro | 1.35 / 16.90 / 6.84 / 0.707 | 1.37 / 17.02 / 6.13 / 0.745 |

2025 stays weak: current Auto PF 0.66 -> 0.61 (-1.07% -> -1.15%), trend + 4H PF 0.66 -> 0.68 (-3.72% -> -3.34%),
Auto with Pro PF 1.08 -> 1.12 (+0.83% -> +1.23%).
4H momentum is still not eligible for promotion (4-of-5 years and holdout PF >= 1.3 both fail).

Re-run after the cleanup (`rq_clean/results_quant.json`), same data:

| Portfolio | No overlay: PF / return % / max DD % / Sharpe (2025 return %) | Final live policy |
|---|---|---|
| Current Auto | 2.30 / 23.71 / 9.39 / 0.684 (-1.07%) | 2.44 / 24.36 / 8.99 / 0.713 (-1.15%) |
| Trend + 4H momentum | 1.38 / 17.67 / 9.11 / 0.671 (-3.72%) | 1.39 / 17.71 / 8.69 / 0.698 (-3.34%) |
| Auto with Pro | 1.35 / 16.90 / 6.84 / 0.707 (+0.83%) | 1.37 / 17.02 / 6.13 / 0.745 (+1.23%) |

The cleanup removed only parts that were switched off, so the live result is unchanged by it.

### Single-method Trend user and the correlation cap

In the three Auto portfolios above the correlation cap never binds (identical results with and without it), because the Auto
sleeves split the budget. For a user who runs Trend alone the whole budget sits in one strategy, and the cap does bind:

| Single Trend (whole budget) | PF | Return % | Max DD % | Sharpe | Trades | 2025 return % |
|---|---:|---:|---:|---:|---:|---:|
| Live policy with correlation cap | 2.83 | 57.67 | 14.96 | 0.82 | 79 | +1.96 |
| Same without correlation cap | 2.58 | 37.49 | 15.06 | 0.63 | 47 | +1.23 |
| Single Pro with cap | 1.40 | 32.31 | 15.05 | 0.64 | 503 | +1.18 |
| Single Pro without cap | 1.40 | 32.31 | 15.05 | 0.64 | 503 | +1.18 |

The cap is kept on.

### Component decisions

- Volatility targeting: passes on design, not vetoed: **on**.
- Correlation cap: **on** (see above).
- Trailing stop: applying it to every strategy fails; applying it to trend only passes: **on for trend**. That narrowing was
  chosen after seeing the all-strategy result, so treat it with extra caution.
- HMM regime scaling (`regime_hmm.py`): design Sharpe up, holdout Sharpe down. Re-tested on the final policy: holdout Sharpe
  0.5815 -> 0.4684, all-period return 19.70% -> 17.98%. Stress-state brake variants gave holdout Sharpe 0.5795-0.5911, i.e. no
  reliable gain. **Removed.**
- Meta-labeller (`meta_model.py`): out of sample over 6952 signals AUC 0.559. On the final policy every variant lowered holdout
  Sharpe (filter 0.5284, sizing 0.5187, veto bottom 20% 0.5395) except halving below base, which raised it to 0.6173 but cut the
  all-period return from 19.70% to 15.25%. **Removed.**
- Hedge sleeve weighting: lowered design Sharpe; on the final policy holdout Sharpe 0.5815 -> 0.4961 (slow variant 0.5734).
  **Removed.**
- Post-only (maker) entries (`execution.py`): never verified on a real order, and the most it could save is bounded by the
  modelled entry costs of Trend: 72 Trend trades, 3,454 USDT entry notional over 4.97 years, fee saving 1.04 USDT plus modelled
  slippage 3.43 USDT = at most 4.47 USDT on 1,000, about **0.09% a year**. **Removed.**
- Delta-neutral funding carry (`funding_arb.py`): see the funding study below; about +0.36% a year on top of Auto, and the
  spot + swap path was never verified on a real account. **Removed.**

### Alpha candidates (none added to the live registry; all removed)

- Range mean reversion: yearly PF 2022-2025 = 1.06, 0.55, 0.57, 0.59. Re-test even with zero fees: PF 0.56, -9.9%.
  Long-only above SMA200 with RSI < 5: PF 0.90, -1.7%.
- Cross-sectional momentum: PF 1.05, +9.4%, max DD 8.0%, Sharpe 0.41; holdout -2.3% (PF 0.97). Re-test variants (7-day without
  hysteresis, 7-day and 4-day with hysteresis, optimistic maker fees) all had holdout returns between -1.6% and -5.0%.
- Funding reversal (Binance funding as a proxy, OKX keeps 3 months): yearly PF 2022-2025 = 1.02, 1.58, 0.67, 0.23. The
  with-trend variant: 36 trades, PF 1.71, +4.1%, but 2025 -0.3% (PF 0.74) on 7 trades; too small a sample.
- Wider Trend universe and ensembles: Trend on 10 coins PF 1.66 / 18.39% / DD 11.59% / Sharpe 0.51; Trend on 5 coins
  PF 2.15 / 24.51% / DD 12.17% / Sharpe 0.66; fast+slow ensemble on 3 coins PF 2.05 / 31.63% / DD 11.20% / Sharpe 0.75 with
  2025 -1.92%; on 10 coins Sharpe 0.67, 2025 -2.76%. Current Auto: PF 2.44 / 24.36% / DD 8.99% / Sharpe 0.71. None beat it
  on drawdown and Sharpe together.
- Squeeze breakout, 4H: standalone PF 1.02, +2.16%; added to Auto PF 1.40, +14.40%, Sharpe 0.60 (Auto alone Sharpe 0.71).
- Intraday 1H (10 coins): 1H breakout standalone PF 1.11, +15.95%, Sharpe 0.35; added to Auto PF 1.14, +8.94%, Sharpe 0.37.
  1H squeeze standalone PF 0.94, -3.49%; added to Auto PF 1.23, +27.48%, Sharpe 0.62, DD 14.18%, and under stress costs
  -10.57% (PF 0.78). None beat current Auto.

### Not provable by this backtest

Order-book, order-flow and taker filters and exchange stop amendment have no point-in-time history.
Copy ranking was checked forward on 46 public traders (rank on the past, measure later): at split points 0.4 / 0.6 the new
ranking had PF 9.6 / 10.6 vs 2.2 / 3.3 for the old mean-return ranking, at 0.5 it was equal (2.59 vs 2.60). It selects only
4-6 traders and the public list suffers from survivorship bias, so this is weak evidence.

## Delta-neutral funding carry study (2026-12-23, module removed afterwards)

Long spot + short the same base amount of the USDT perpetual at 1x, capital split 50/50, so the yield on capital is about
half the funding rate on the contract. The code (`funding_arb.py`, `backtest/research_funding.py`, `backtest/funding_data.py`)
was deleted in the cleanup; the measured results are kept here as the record of why.

**Data.** OKX settled funding (official monthly files + recent REST history) and OKX spot and swap 4H candles, 2022-01
to 2026-12-23, ten coins (BNB starts later on OKX). Binance settled funding is shown only as a separate cross-check.
**Method.** Decisions use rates already settled; fills at the next 4H open plus slippage; basis drift is real. Fees are
OKX regular tier: spot 0.10% taker / 0.08% maker, swap 0.05% / 0.02%, so one round trip of both legs costs 0.30% taker
or 0.20% maker before slippage. Maker is hypothetical (maker legs are not built). Stress = slippage 7 bp per fill and
positive funding cut by 25%. Fixed 1,000 USDT allocation, no compounding; Sharpe/Sortino from daily returns.
**Parameters** were chosen from 144 combinations on 2022-2024 only (14-day lookback, breakeven <= 14 days, exit when the
7-day funding sum is negative, 3-day minimum hold, at most 3 pairs). All 144 were positive on 2022-2024.

### Funding by coin (annualised %, sum of settled rates, on the contract)

| Coin | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---:|---:|---:|---:|---:|
| BTC | 1.6 | 6.0 | 11.5 | 4.9 | 3.6 |
| ETH | -4.2 | 6.6 | 12.2 | 3.4 | 2.6 |
| SOL | -40.9 | -0.1 | 14.9 | 0.4 | 0.6 |
| XRP | -2.1 | 6.3 | 13.8 | 3.1 | 2.4 |
| BNB | -29.1 | -11.0 | -1.2 | 0.5 | 4.2 |
| DOGE | 2.5 | 9.6 | 14.3 | 5.0 | 4.3 |
| LINK | -0.4 | 6.8 | 12.2 | 3.9 | 4.1 |
| ADA | -5.4 | 3.4 | 12.7 | 3.9 | 2.3 |
| AVAX | -12.3 | 6.0 | 4.4 | -1.2 | 1.4 |
| LTC | 2.2 | 8.8 | 13.4 | 4.8 | 4.2 |

### Funding carry alone (100% of the allocation)

| Scenario | 2022 | 2023 | 2024 | 2025 | 2026 | Total % | CAGR % | Sharpe | Sortino | Max DD % | PF | Turnover/yr | Fees USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Taker | 0.20 | 2.63 | 5.01 | 0.57 | -0.03 | 8.38 | 1.63 | 4.36 | 8.73 | 0.41 | 12.4 | 5.8 | 21.8 |
| Maker (hypothetical) | 0.54 | 3.57 | 5.90 | 1.42 | 0.90 | 12.35 | 2.37 | 6.12 | 14.32 | 0.31 | 24.8 | 10.1 | 25.0 |
| High-cost stress | 0.04 | 1.44 | 2.77 | 0.07 | 0.00 | 4.32 | 0.85 | 2.65 | 4.46 | 0.42 | 19.2 | 3.0 | 11.0 |
| Taker, Binance funding | 0.35 | 3.45 | 6.11 | 1.06 | -0.04 | 10.94 | 2.11 | 6.52 | 16.27 | 0.20 | 69.4 | 4.5 | 16.7 |

2025-2026 holdout on its own (taker): +0.54% total, Sharpe 1.16, only 4 closed pairs; stress: 0.00%.

### Current Auto + funding sleeve (the sleeve only uses capital Auto leaves idle, inside the 80% budget)

| Portfolio | 2022 | 2023 | 2024 | 2025 | 2026 | Total % | CAGR % | Sharpe | Sortino | Max DD % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Current Auto | 1.71 | 6.05 | 9.87 | -1.14 | 7.86 | 24.36 | 4.48 | 0.71 | 1.08 | 8.99 |
| + sleeve, taker | 1.73 | 6.67 | 11.28 | -0.97 | 7.85 | 26.57 | 4.84 | 0.77 | 1.17 | 8.93 |
| + sleeve, maker | 1.82 | 6.98 | 11.70 | -0.68 | 8.05 | 27.88 | 5.06 | 0.81 | 1.23 | 8.58 |
| + sleeve, stress | 1.72 | 6.40 | 10.55 | -1.14 | 7.86 | 25.40 | 4.65 | 0.74 | 1.12 | 8.94 |
| + sleeve, Binance funding | 1.81 | 7.06 | 11.63 | -0.90 | 7.84 | 27.44 | 4.99 | 0.80 | 1.21 | 8.40 |

### Verdict

- The carry is positive and very smooth, but **small**: about 1.6% a year on its own capital after taker fees, well under
  1% a year as an Auto sleeve. It is not a leap: combined Sharpe 0.71 -> 0.77, CAGR 4.48% -> 4.84%.
- It does **not** fix 2025 (-1.14% -> -0.97%): funding was low in 2025-2026, and almost all of the gain came from 2023-2024.
- The high Sharpe of the standalone sleeve reflects a flat, mostly hedged curve. It does not include exchange failure,
  auto-deleveraging, forced liquidation inside a 4H bar, or a leg failing to fill.
- Closed-pair PF by year is >= 1.3 in 2023-2025 and below it in 2022 and 2026 (very few pairs in 2025-2026).
- Decision after the cleanup: **removed**. The gain is too small to justify a second, unverified spot + swap order path.

## Professional-technique study (2026-12-23)

Rule: parameters judged on 2022-2024, then checked on 2025-2026 and the full window; a part stays only if it beats the
baseline on both, also with fees and slippage doubled. Data: OKX daily candles, Binance 8h funding as a proxy for the
missing OKX history, live overlay on, permanent kill-switch halt off so every variant trades the whole window.

Cells are `return % / PF / max DD % / Sharpe`.

| Portfolio | Window | Before | With the downtrend 20-day short |
|---|---|---|---|
| Auto (Trend + Meme) | 2022-2024 | 17.7 / 2.43 / 8.8 / 0.77 | 19.8 / 2.55 / 8.5 / 0.85 |
| Auto | 2025-2026 | 7.8 / 2.98 / 3.5 / 0.75 | 9.6 / 3.27 / 3.6 / 0.95 |
| Auto | 2022-2026 | 25.5 / 2.56 / 8.8 / 0.75 | 29.4 / 2.73 / 8.5 / 0.85 |
| Auto | 2022-2026, 2x costs | 24.2 / 2.45 / 8.9 / 0.72 | 28.0 / 2.60 / 8.7 / 0.82 |
| Trend only | 2022-2024 | 41.1 / 2.85 / 15.1 / 0.87 | 46.0 / 3.08 / 14.3 / 0.97 |
| Trend only | 2025-2026 | 18.5 / 3.29 / 5.0 / 0.93 | 21.6 / 3.45 / 5.0 / 1.06 |
| Trend only | 2022-2026 | 59.6 / 2.97 / 15.1 / 0.85 | 67.6 / 3.19 / 14.3 / 0.94 |
| Trend only | 2022-2026, 2x costs | 56.7 / 2.83 / 15.3 / 0.82 | 64.5 / 3.04 / 14.4 / 0.91 |

**Kept.** The result holds for short channels of 20-40 days, and only when gated by a confirmed downtrend (ungated or
EMA100-gated versions were worse). Limits: 2025 taken alone is slightly worse (Auto -0.7% -> -1.1%, Trend 2.9% -> 2.1%),
only a handful of portfolio trades differ, and on coins never used for selection the per-trade result was flat in
2022-2024. It is a modest improvement, not a promise.

**Rejected:** ATR profit-locking stops (higher Sharpe in one setting, but lower PF and return); breakeven stop at 1R (helps
only at exactly 1R, worse at 0.5-0.75R); time stops; pyramiding (lower 2025-2026 PF); top-K relative strength on 3 or 10
coins (clearly worse); funding-rate vetoes (no effect out of sample); breakout buffer, volume, ATR-expansion and
close-location filters (none better on both windows); trading only with the BTC EMA100; an early long in uptrends;
a bear rally-rejection short sleeve (lower PF, deeper drawdown).

**Small accounts.** A minimum contract is now accepted when its stop loss fits the strategy's unscaled sleeve budget, still
inside the 3% portfolio, correlated-cluster and 1.5% per-trade caps. On a simulated 65 USDT Auto account with lot sizes,
2022-2026 return went from 24.5% to 29.6% (56 -> 76 trades), max drawdown from 7.9% to 9.4% (the 1000 USDT account: 8.8%),
PF from 3.62 to 2.92, Sharpe from 0.79 to 0.82. It trades more like the tested strategy; it also risks more than before.

## New-idea screen (2026-12-24)

Question: which techniques used by professional desks and published research are not yet in the bot, and do they pass the same
rule (profit factor >= 1.3 in both the early and the late half, after costs)? Rules, windows and costs were fixed before looking.
Data: OKX public daily candles. Scripts were run once from a session scratchpad and are not part of the repository, so treat the
numbers as a record of what was tried, not as a reproducible artefact.

**Reference found (not copied):** Zarattini, Pagani and Barbon, "Catching Crypto Trends" (2025): an equal-weight ensemble of nine
Donchian lookbacks with volatility sizing, run on a rotating top-20 universe; they report a Sharpe above 1.5 at 10 bps costs.
The bot's Trend is the same family (single 55/20 channel, ATR stop, three coins). The wider-universe and fast+slow ensemble
variants were already tested above and did not beat the current Auto on drawdown and Sharpe together, so nothing was changed.

| Idea | Rule (fixed beforehand) | Result | Decision |
|---|---|---|---|
| Fade new listings | Short a newly listed crypto perp at the open of day 1, 3 or 7 after listing, 25% stop, hold 7/14/30 days, 0.5% round-trip cost; 220 perps listed 2022-2026 (delisted ones are missing, which understates a short edge) | Naked: listed before 2025 PF 0.41-0.83 in all nine variants; listed 2025-26 PF 1.13-1.87. About half of the trades hit the 25% stop. BTC-hedged: best variant (day 7, 30 days) PF 1.29 overall, 1.36 / 1.25 by half, still under 1.3 | **Rejected.** Works only in the 2025-26 bear market |
| Daily Donchian 55/20 on stock, ETF and commodity perps | Same entry, exit and 2 ATR stop as Trend, 0.21% round-trip cost, 143 instruments listed on OKX since 2025-04 (about 220 daily bars each) | 348 trades, PF 0.30, win rate 20%; halves PF 0.31 and 0.30. The same simulator gives PF 1.6 / 1.8 / 4.3 on ETH / BTC / SOL over 2021-2026, so the code is not the cause | **Rejected.** Also under one year of history |
| Dollar-neutral pair mean reversion | 30-day z-score of the log price ratio, enter at |z| > 2, exit at |z| < 0.5, stop at 3.5, 20-day cap, 0.3% for two legs; 30 pairs of large caps against BTC and ETH | Pooled PF 0.76, median pair PF 0.75, 20% of pairs above 1, none at 1.3 in both halves. A first look at five pairs showed XRP/ETH at PF 1.64; it did not survive the 30-pair test and was selection | **Rejected** |
| LLM trading agents | Public live results only (Alpha Arena, season 1 and 1.5) | Most models lost money; the winners differ between seasons and the organiser says one run proves nothing | **Not added** |

Coverage of the Auto mode (which of the five registered strategies it can use): Trend, Meme breakout, Copy traders and the short
grid are in its allocation; the 4H momentum sleeve is excluded until the promotion policy passes; the short grid needs a confirmed
BTC downtrend and an account large enough for OKX's grid minimum; Meme breakout is off in a downtrend or high volatility.


### Spot "never sell at a loss" study (2026-12-24)
Rule fixed beforehand: buy every day at the close of 16 large coins (OKX daily candles, 2021-03 to 2026-12, 33,096 entries), sell at the first close at least +1% above the entry, never sell at a loss, no stop. Spot, so no liquidation.
- 95.5% of entries reached +1%: median 2 days, 90th percentile 46 days, longest 1,382 days (ETH).
- 4.5% never did by the end of the data (BTC 3.0%, ETH 3.6%, SOL 3.2%); those were at a median -61% (BTC -46%, SOL -54%).
- Entries made in 2025 H2 / 2026 H1 / 2026 H2 are still stuck 11% / 8% / 20% of the time (falling market), so the stuck share was not constant over time.
- Deepest dip endured by entries that did recover: median -0.8%, worst -96%.
Conclusion: usable as an opt-in method with hard limits on how much money it may lock (implemented in `patient.py`), not as a promise of profit; coins that were delisted are missing from the sample, which flatters the numbers.


## Predictive loss-recovery exit challenger (research only)

The manual-exit control is intentionally absent: position management remains autonomous. The XGBoost challenger is being evaluated as an internal decision aid for positions whose executable mark is currently net-negative. It estimates both (1) the probability of reaching a net-positive recovery target before the original protective stop within 12 four-hour bars and (2) the **incremental net return from waiting rather than exiting now**. The regression target is the difference between those two executable outcomes, and it may only recommend waiting when the recovery probability clears a threshold calibrated on 2025 validation data and the estimated incremental return clears a fixed cost-aware margin. The report also includes probability-band calibration diagnostics.

The research dataset uses trend-aligned synthetic position states from public 4H OKX candles. It uses a chronological split (2022–2023 training, 2024 classifier/regression calibration and regression-model selection, 2025 policy threshold selection, 2026 untouched holdout), round-trip cost assumptions, a conservative funding proxy, and conservative stop-gap fills. Mean and lower-tail regressors must each beat constant training baselines by at least 1% on 2024 and produce non-constant predictions before policy selection can proceed; the final 2026 holdout must also beat the training-constant baselines. The samples overlap in time, so this remains a diagnostic screen, not a portfolio backtest. A positive result must still be confirmed with portfolio-level replay and independent forward-paper shadow evidence before the model can influence any live exit.

The model is not loaded by the live engine and cannot send orders. Exchange-side protective stops, liquidation, ADL, account kill switches and emergency risk controls remain authoritative. No algorithm can guarantee that every position closes at a profit; preserving margin and preventing catastrophic loss take priority over waiting for break-even.

## Independent forward-paper recovery-exit dataset (2026-12-25)

The bot now records point-in-time recovery-exit observations from the separate `pro_4h` virtual portfolio. At the same 3/6/12/24-bar decision ages used by the historical challenger, it stores feature vectors only while a paper position is still open and net-negative after the conservative fee/funding reserve. Each observation is settled only after the complete next 12 closed 4H candles are available, using the same stop-first, cost-aware recovery-target simulation as the historical research code. Incomplete candle windows expire as invalid observations rather than being assigned fabricated labels.

This collector runs inside the already isolated five-minute forward-paper task. It reads public OHLCV and the synthetic Pro paper book only; it never reads live user positions, API credentials or account identifiers. It does not load an XGBoost model, make live exit recommendations, modify a virtual or real position, or submit orders. Samples at multiple ages from one paper position are repeated measures, not independent trades; downstream evaluation must group by `dependence_group` (and also account for common decision timestamps) when splitting, weighting or estimating uncertainty. Its purpose is to accumulate a genuinely forward, point-in-time dataset so a future model can be evaluated on market conditions it did not see during historical fitting. The existing historical model remains disabled until both regression calibration and an untouched holdout pass, followed by independent forward evidence.

## XGBoost regression calibration and model selection

A prior exit-model run showed a useful classifier AUC but constant mean and q20 regression predictions. This is not a usable exit policy. The revised workflow selects a small predeclared regression grid using only 2024 calibration observations: the mean model is scored with timestamp-balanced MAE and the q20 model with timestamp-balanced pinball loss. Constant baselines are estimated from 2022–2023 training data. Both regressors must beat their own constant baselines by at least 1% and produce non-constant predictions; otherwise the model export and research gate fail closed. The selected regressors are frozen before 2025 policy selection and 2026 untouched holdout. The holdout must beat both training-constant baselines as well as pass the existing positive incremental-return, HAC confidence, and classifier gates. No selection uses 2026 data.



## New Momentum 4H and recovery-exit experiments (2026-12-25)

These are pre-deployment research candidates. They do not change the live Momentum 4H entry rule or load any exit model. Results are published only after the public-data research workflow completes; no historical screen alone authorizes a live promotion.

### 4H multi-timeframe confirmation and shock-aware risk

The previous 4H portfolio failed the predeclared 2025-2026 holdout PF gate (1.2636 versus 1.30). The gate is not lowered. Two matched challengers are now replayed against the same 4H core and common-capital Trend+4H reference:

1. **Coin-level daily consensus:** accept a 4H long only if that same coin's last fully closed daily candle set is in positive 20/60-bar time-series momentum and above its EMA50; mirror the test for shorts. The BTC daily direction filter remains in place. An incomplete daily candle, insufficient lookback, neutral state or disagreement rejects the entry.
2. **Consensus plus volatility shock dampening:** apply the same daily confirmation, then compare the last 20 completed 4H log returns with the preceding 100 returns. When short-term realized volatility exceeds the prior baseline, reduce the entry risk by their ratio, floored at 0.35 and capped at 1.0. It can never raise the strategy's risk budget.

Both challengers use the same point-in-time candle cut, next-open fill, existing ATR stop, slippage/fee/funding model, common portfolio stop-risk and gross-exposure ceilings, liquidity participation stress, and chronological year-by-year, higher-cost and 2025-2026 robustness reporting. The full 4H core is also replayed with its live BTC direction filter enabled, so the reference does not receive an advantage from omitting a live gate. The new candidates remain research-only unless the strict historical gate, forward-paper gates and production-parity tests all pass.

### Recovery-exit data and model redesign

The former recovery-exit challenger was trained from synthetic states based on a different EMA/ROC trend generator than the deployed Momentum 4H entry rule. Its classifier and return regressors also saw multiple age observations from the same hypothetical position; a simple time split could therefore place repeated observations from one position on both sides of a boundary. The revised data builder now:

- creates entries only from the live TimeSeriesMomentum4H state flip (ROC30/ROC90, EMA100, ADX14 >= 20) and next 4H open;
- applies the BTC daily direction filter once at the entry signal timestamp, matching live order eligibility;
- simulates the original strategy exit and protective stop, and captures negative-net observations only while the synthetic position is still open;
- groups repeated ages 3/6/12/24 by (instrument, entry_ts), balances model/evaluation weight per originating position, and uses Newey-West HAC on daily cross-sectional incremental returns;
- purges the full maximum 24-bar observation age plus the 12-bar outcome horizon before the next chronological partition; and
- requires at least 30 distinct held positions—not just 30 repeated observations—plus 20 active days, positive incremental return and a positive 95% HAC lower confidence bound.

A separate **classifier-only challenger** now tests whether calibrated probability of “waiting beats exiting now by the required net edge” can outperform immediate exit without relying on the two return regressors that previously collapsed to constant predictions. It is calibrated on 2024, selects one threshold on 2025, and is evaluated on untouched 2026. It must beat prevalence Brier error, exceed the AUC floor and show positive incremental-return confidence bounds. If it passes, only a standalone shadow artifact is exported. The combined classifier + mean + q20 policy still requires both regressors to beat their constant baselines. Neither artifact is wired into the live engine.

### Learning-data integrity

Realized-trade learning now ignores positions closed with an explicit missing-settlement/estimated reason. Estimated P&L must not train strategy risk multipliers or change Auto sleeve weights. Paper, live, user and Patient ledgers remain isolated. The learning overlay remains risk-reducing only.

### External evidence and caveats

Recent crypto momentum research supports testing volatility-managed trend exposure, but also documents severe momentum crash/tail risk; a volatility scaler is therefore a risk limiter, not a reason to raise leverage or relax stops. The daily confirmation hypothesis is a falsifiable filter, not an assumption that longer horizons are always superior. These alternatives must demonstrate net improvement after execution costs and stress, not merely a better raw PF on one window.


## Adaptive multi-factor selector — research-only implementation (2026-12-25)

The offline adaptive-factor experiment is implemented in `backtest/adaptive_factors.py` and runs after the standard walk-forward backtest. It uses the same portfolio simulator, sleeve weights, common stop-risk and gross-exposure limits, strategy definitions, quant overlay, next-open execution, fees, funding treatment and liquidity participation assumptions for the baseline and every challenger. The only variant-level change is an additional risk-reducing factor gate in the research simulator. The module does not import the live engine, exchange order clients, user credentials or live position management, and it cannot submit an order or publish strategy promotion eligibility.

### Predeclared ablation set

- Multi-timeframe trend: compare the same instrument's last fully completed 1D and 4H trend states (EMA50 and 20/60-bar momentum); unresolved history is unavailable.
- Perpetual basis: same-timestamp completed mark/index candles; side-aware basis penalty. Mark and index bars must share the exact opening timestamp and be complete.
- Settled funding: uses only actual settled rates (`realizedRate`) dated no later than the decision. Predicted `fundingRate` is never relabelled as settled. The archive downloader records its source/coverage, and the existing REST history refresh is merged for recent settlements.
- Liquidity proxy: trailing completed 20-bar quote volume and high-low range. It is labelled a proxy, not actual spread, depth or fill slippage.
- L2 depth and spread: only point-in-time public market-context snapshots at or before the decision, and no older than 15 minutes. Missing forward snapshots are counted; this factor is not silently backfilled from OHLCV.
- Actual slippage: only prior live fills with a fresh top-of-book execution reference (not last-trade fallback), grouped by strategy/instrument; requires at least eight fills in the trailing 90 days and uses the trailing p90. The research loader discards the pseudonymous user prefix from the snapshot key.
- Recent strategy performance: up to 20 prior closed simulator trades from the trailing 90 days, using net P&L after modeled fees, slippage and settled/conservative funding; requires at least eight completed trades. A trade closed after the decision cannot affect the factor.
- Correlation/exposure: trailing completed daily returns, same-direction open positions and a 1.5% account allocation cluster stop-risk cap; missing return history is reported as unavailable.

Every factor is tested individually, basis + funding are also tested as a carry pair, and all factors are tested together. Baseline, single-factor and combined results include 2022–2026 full sample, 2022–2024 design period, separate 2025/2026 slices and the 2025–2026 chronological robustness period. High-cost and severe liquidity-participation stress are compared for the baseline and combined set. This 2025–2026 period is not described as a pristine blind holdout because it was inspected in previous research.

All factor scales are clamped to 0–1 and can only reduce risk. Missing data does not create an artificial penalty or benefit: the factor is recorded as unavailable. Forward L2 and execution samples are loaded only when an explicitly supplied read-only SQLite snapshot database is available; without it, the report must show zero/insufficient coverage and these two factors are not considered validated. No positive backtest delta alone permits live use. Independent forward shadow evidence and the existing strict project gates remain mandatory.

## Trend universe and Meme sleeve check (2026-12-26)

Reproducible in `backtest/run.py` (portfolio candidates `trend_wide_10_research` and `trend_only_reference`, PR #2187 research run). Shared-capital replay, same overlay, costs and 0.50 Trend weight. Cells are `return % / PF / max DD %`.

| Portfolio | 2022-2026 | 2022 | 2023 | 2024 | 2025 | 2026 | 2025-26 |
|---|---|---|---|---|---|---|---|
| Current Auto (Trend + Meme) | 27.7 / 2.57 / 9.0 | 3.3 / 1.72 / 4.3 | 6.1 / 2.07 / 6.0 | 3.7 / 1.87 / 8.8 | -1.6 / 0.54 / 3.6 | 10.3 / 10.5 / 2.9 | 8.2 |
| Trend only | 34.2 / 2.95 / 9.4 | 2.9 / 1.58 / 4.7 | 10.9 / 3.33 / 7.0 | 3.2 / 1.81 / 8.5 | -0.3 / 0.92 / 3.2 | 9.8 / 7.42 / 3.1 | 9.0 |
| Trend rule on 10 coins | 17.6 / 1.55 / 12.0 | -1.8 / 0.81 / 6.5 | 9.2 / 2.59 / 6.3 | 2.6 / 1.33 / 11.9 | 0.7 / 1.19 / 4.2 | 4.1 / 1.80 / 4.8 | 4.5 |

- **Wider Trend universe: rejected.** The same rule on 10 coins halves the PF and deepens the drawdown; this now reproduces the earlier scratchpad finding.
- **Meme sleeve inside Auto: weak.** Without it the full window has higher return, PF, Sharpe (0.86 vs 0.80) and Calmar, 0.4 points more drawdown, and a better 2025-26 result. By year the sleeve helped slightly in 2022, 2024 and 2026 (under 0.5 points each) and cost 4.8 points in 2023 and 1.2 in 2025. Evidence for removing it is modest; any live change is the owner's decision.

## Sell rules and capital management (`python -m backtest.exit_capital`, 2022-2026)

The live profit lock (from +1R, staying 1R behind) had never been replayed. Intrabar, it cut the Auto core return from 27.4% to
13.5% and the Auto-with-Pro return from 19.3% to 3.5%. Now each strategy has its own rule (`risk.LOCK_RULES`): none for daily
trend/lottery, from +2R and 2R behind for momentum4h (Auto with Pro: 25.6% return, drawdown 7.9%, profit factor up in both
2022-2024 and 2025-2026). copy and grid keep the old rule: they are not measured. The per-strategy variant was added after
seeing the first run, so its evidence is weaker than a predeclared one. Compounding on equity and a drawdown brake did not
improve return/drawdown in both periods and were not adopted. Momentum4h alone still has holdout PF about 1.07: it stays in probation.

### Auto risk level, exit model (same date)

- Plain rule (x1.5 in a clear BTC trend, drawdown < 3%): better 2022-2024, worse 2025-2026. Adding "latest 20 trades net
  positive" (second and last attempt, so weaker evidence): Auto with Pro 29.2% vs 25.6% return, 2025-2026 about unchanged
  (4.75% vs 4.80%, drawdown 3.75% vs 3.58%); current Auto unchanged. The gain is small; it mostly stays at x1.
- Exit model: with 14 training-only coins the sample minimums are now met (218/136/151/141). It still fails its own gate at
  classifier calibration (no usable skill on 2024), so it stays unconnected to orders.

Correction: the momentum4h late lock was removed again. With it inside the official acceptance replay, Auto with Pro had only
3 of 5 years at profit factor 1.30 (4 without), a second failed gate. `backtest/run.py` now replays `risk.LOCK_RULES`, so the
acceptance test and the live sell rule cannot drift apart again.

## AI exit, second design (backtest/exit_ai.py, backtest/exit_stale.py)

Target changed to "sell now vs keep the bot's own exit". Ridge and shallow XGBoost, walk-forward, 3,896 momentum4h and 712
trend positions on 17 perpetuals. Every model version lost against doing nothing on 2023-2024 (momentum4h -0.5% to -0.8% per
position), so no AI exit is connected.

Stale-loser rule on the live portfolio replay (return% / max drawdown%, 2022-24 | 2025-26):

| portfolio | unchanged | 6 days (candidate) | 12 days (seen after) |
|---|---|---|---|
| current Auto | 19.5/9.0 \| 8.0/4.0 | 17.9/8.0 \| 7.9/3.5 | 19.7/7.9 \| 8.7/3.6 |
| Auto with Pro | 15.2/6.0 \| 4.1/3.6 | 14.2/5.8 \| 3.4/3.6 | 15.5/5.8 \| 3.9/3.6 |

The 6-day candidate fails the acceptance rule (Auto with Pro is worse). 12 days was not the pre-chosen value and is slightly
worse on Auto with Pro in 2025-26, so it was put to the owner, who chose on 2026-12-26 to adopt 12 days
(`TrendDonchian.stale_days`). It applies to every daily trend position, paper and live, including ones already open.

## Outside report: three rules tested as written (backtest/report_ideas.py, 2026-12-27)

Acceptance fixed before the run: profit factor >= 1.3 in both 2022-2024 and 2025-2026 after 0.14% round trip and funding.

| Rule | 2022-2024 trades / PF | 2025-2026 trades / PF |
|---|---|---|
| Cointegration-selected pairs, weekly, 20 coins | 771 / 0.80 | 644 / 0.86 |
| 4H breakout with ADX>25, ATR, volume, VWAP; 1.5 ATR stop, 2R target | 2480 / 1.01 | 1815 / 1.00 |
| 4H Bollinger reversion when ADX<20 and band narrow | 1099 / 0.83 | 835 / 0.85 |

All rejected. The report's funding example (0.05% per 8h): on 2026-12-27, none of 27 liquid USDT perpetuals averaged even
0.15% a day over its last 21 settlements (median 0.008%, highest one coin 0.126%); the carry study above stands.

## Position-count caps (2026-12-27, official replay, same cache)

The count caps (3 open in total, 2 copy trades) filled up with tiny positions using about 1% of the amount and blocked
every other entry, while the money limits (1.5% per trade, 3% portfolio, correlated cluster, 3x gross) were nowhere near.

| Total cap | Current Auto: return % / PF / max DD % | Auto with Pro: return % / PF / max DD % |
|---|---|---|
| 3 (before) | 28.4 / 2.98 / 9.0 | 19.4 / 1.43 / 6.2 |
| 6 for every method | 36.2 / 3.27 / 8.8 | 25.8 / 1.32 / 8.6 (4H momentum fails a second gate) |
| 6, 4H momentum only while fewer than 3 open (adopted) | 36.2 / 3.27 / 8.8 | 27.1 / 1.69 / 6.1 (4H momentum passes every gate) |

The third row was chosen after seeing the second, so treat its 4H figures with caution. The copy cap (2 -> 4) has no
history to test it; its bound remains the money limits.

## Market-regime size trimming (2026-12-27, official replay, same cache)

The regime multiplier often cut a trade to about 40% of its planned size, leaving most of the account idle.

| Smallest multiplier | Current Auto: return % / PF / max DD % | Auto with Pro: return % / PF / max DD % |
|---|---|---|
| none (before) | 36.2 / 3.27 / 8.8 | 27.1 / 1.69 / 6.1 |
| 0.60 | 43.7 / 3.40 / 9.8 | 32.0 / 1.65 / 6.2 |
| 0.75 (adopted) | 51.1 / 3.43 / 11.0 | 35.6 / 1.61 / 7.1 |
| 1.00 (no trimming) | 66.4 / 3.41 / 12.9 | 44.4 / 1.58 / 9.3 |

The number of trades does not change; only their size. Drawdown grows with size, and 1.00 comes close to the 15% kill
switch, so it was not adopted. 0.75 was chosen after seeing these results. Sizing each trade from the whole amount
instead of its method's share was also tried: max DD 14.0% and 4H momentum fails its low-liquidity gates.

Owner decision (2026-12-28): full size (1.00) adopted, accepting the larger drawdown (12.9% against 11.0% on current
Auto). Money limits, the 15% kill switch and stops are unchanged.

## Indicator consensus: hourly loses, daily kept with a small size

Study of 384 variants (timeframe, threshold, BTC-independent daily-trend and ADX filters, fresh-signal only, stop/target,
long-only) on the 15 card markets, costs 0.15% round trip, stop-first on ambiguous bars, split at 2025-07-01.

| rule | trades before / after | profit factor before / after |
|---|---|---|
| hourly card rule (score 4, stop 1.5 ATR, 2R) | 8074 / 9254 | 0.95 / 0.89 |
| daily, fresh score 4, stop 2 ATR, 3R (adopted) | 224 / 254 | 1.35 / 1.40 |

Adopted rule by year: 2023 1.67, 2024 1.23, 2025 1.22, 2026 1.51. Only 3 of 384 variants passed 1.3 in both periods, all
daily, so selection luck cannot be ruled out. Funding fees are not in the figures and it was not replayed inside the Auto
portfolio. Trades: stocks and gold have short histories (most from 2026); TSLA lost money overall.

## OKX platform bots: DCA and Smart Portfolio (2026-12-28)

DCA / martingale, simulated on OKX 1H candles (BTC, ETH, SOL, XRP, DOGE, 2023-05 to 2026-12; 0.15% round trip; 240 variants:
3 or 5 safety orders, 2% or 4% steps, size multiplier 1 or 1.5, target 1-4%, stop 3% or 10% past the last order, long, short
or with the daily trend). A first pass showed 45 variants profitable every year; that was an artefact (a target counted in the
same hour a safety order filled, assuming the low came first). Corrected: **0 of 240 profitable every year**; the settings best
on 2023-2024 lost 23-56% of their capital in 2025 and in 2026. **Not added.**

Smart Portfolio (rebalancing, 2% band, daily check) against holding, three mixes with 30-50% cash, 2023-2026: results follow
the market (+29% to +73% in 2023-2024, -3% to -33% in 2025-2026), never far from plain holding. OKX's own backtest of its
popular "Bitcoin Core" mix shows -23% over two years. **Not added.** Signal bot, iceberg and TWAP are execution tools, not
sources of return.


## 2026-12-28: external engineer's packs, and the 4H channel breakout

The engineer's candidates had only been run on synthetic candles. Replayed on OKX data 2022-2026 with fees, slippage and
funding (own simulator, same costs for all), none passed as written: trend_ensemble 4H PF 1.21, trend_v2 1D PF 1.68 on 83
trades, momentum_v2 4H PF 0.94, volatility breakout 4H PF 1.17 (0.81 in 2025-2026).

Developed from trend_ensemble: 55-bar 4H close breakout with EMA50, BTC daily EMA100 direction, 2xATR stop, no target,
6xATR trailing stop, BTC/ETH/SOL. Added as `breakout4h`.
- Bot simulator: 268 trades, PF 1.98, win rate 30%, max drawdown 15.7%, 2025-2026 PF 1.84, high-cost PF 1.91, all 5 years
  above 1.3. With the trail applied intrabar (own simulator): PF 1.74, 2025-2026 PF 1.53, 4 of 5 years.
- Neighbouring settings (trail 4-8, stop 1.5-3, window 40-90) keep PF 1.68-2.07; the seven unused momentum coins PF 1.88.
- Rejected: all 10 coins (drawdown 28%, 2025-2026 PF 1.29).
- Limits: chosen among 384 variants, and 2025-2026 was looked at when picking among the best five, so expect less than the
  backtest. The low-liquidity portfolio stress replay has not been run. No forward trades yet.

Not adopted: brain (needs 100 forward trades per method, which would stop all live entries), capital (falls to 0.10% risk
without history, below the exchange minimum on small accounts), network/speed/diagnostics (the bot already caps clusters,
scans concurrently and explains decisions), execution (limit-order handling and its saving are unmeasured), patient/grid v2
(helpers only, no complete rules; not tested).

## 2026-12-28 (second round): developing what was left out of the engineer's packs

Each family was searched widely; the variant was picked on 2022-2024 only, then read once on 2025-2026.
- volume4h (from volatility breakout): 20-bar 4H high on 3x median volume, long only with BTC, 1.5xATR stop, 8xATR trail,
  10 coins. Bot simulator: 276 trades, PF 2.15, win rate 18%, max drawdown 23.6%, 2025-2026 PF 1.28 (bar is 1.30), 2025 alone
  0.93. 35 of the 40 best 2022-2024 variants passed 2025-2026. Added on the same terms as momentum4h: half sleeve (5%),
  0.5% risk, under watch.
- momentum_x (momentum v2) 4H: PF 2.52, 2025-2026 1.27, only 15 of 40 passed. trend_x (trend v2) 4H: 2025-2026 1.07.
  1D versions of all three failed 2025-2026. momentum_x and trend_x are signal cards only.
- Patient: target +1.2% to +4%. Simulated on 70 USDT: 2023 +20 (was +11), 2024 +15 (+8), 2025 -4 (-8), 2026 -16 (-17). The
  engineer's RSI<35 filter and BTC-downtrend pause were not chosen by the search. Still negative in 2025-2026.
- Brain (scale down a method after a weak run) and capital (scale down in drawdown): both lowered return/drawdown on
  2025-2026 (4.5 to 3.3 and to 2.8) for every one of the ten best variants. Not switched on.
- Spot grid with a BTC-downtrend exit: 2023 +9, 2024 +15, 2025 -1, 2026 -1 on 70 USDT (engineer's version: +2, +6, -4, -9).
  Those runs let the grid use up to 80% of the account.
- Cost-eats-edge filter: round-trip cost is under 10% of the risk of these 4H/1D stops, so a 25% filter rejects nothing.

## 2026-12-28 (third round): every method is reachable from Auto (owner's decision)

momentum_x and trend_x (half sleeve 5%, 0.5% risk, under watch) and the spot grid (15% sleeve) joined Auto although their
evidence is below the bar (momentum_x 2025-2026 PF 1.27, trend_x 1.07). The spot grid reuses Patient's order path. Re-simulated
at its live limit of 15% of 70 USDT: 2023 +3.3, 2024 +2.9, 2025 -3.9, 2026 +0.6 (30%: +7.8, +4.1, -3.7, -0.4). The much larger
+9/+15 quoted earlier needed up to 80%. With a small account and many active sleeves it holds only one or two lots.

## 2026-12-28 (fourth round): idleness

Measured on a 72 USDT account. With BTC under its EMA100 and no confirmed downtrend, no price-driven method is allowed, so the
bot waits for breakout signals. trend and lottery had no account floor, so a small sleeve could not buy the smallest contract:
floors added (0.75% and 0.5% of the account). breakout_alt (the 4H breakout on 7 more coins, own sleeve, 0.5% risk): PF 1.84
since 2022, 1.30 in 2025-2026, max drawdown 26%. Rejected: the same 10 coins in one sleeve (2025-2026 PF 1.01-1.29); selling
bounces under EMA100 (486 variants, none profitable 2022-2024); widening the short-grid gate (PF 0.85-0.91; the current gate
itself is 0.89 over 2023-2026 in this simulation).

## 2026-12-28 (fifth round): developing the short grid

Simulator on BTC/ETH/SOL hourly data, June 2022 on; sum of per-grid profit as a share of notional. Old rule (EMA50, 0.8% cells,
no target): 2022-2024 PF 0.62, -40%; 2025-2026 PF 1.18, +17%. New (EMA20, 1.5% cells, take profit 2%): 2022-2024 PF 1.13, +12%
(drawdown 50%); 2025-2026 PF 1.43, +55% (drawdown 26%). By year: 2022 +29, 2023 +11, 2024 -27, 2025 -10, 2026 +65. Weak point:
7 days matters (5 or 10 days lose on 2022-2024). A second search of 4000 variants with EMA200-type bear filters and loss pauses
found none profitable on 2022-2024, so those were not used. Funding is not modelled.

## 2026-12-29: loss controls on all signal methods together

72 USDT, live risk sizes, April 2023 to December 2026. Picked on 2023-2024, checked on 2025-2026.
Baseline: 2023-24 avg +5.31/month, worst month -10.8, drawdown 33%; 2025-26 +1.05, -11.5, 18%.
Break-even stop after +1R with at most 4 positions per side: 2023-24 +4.59, -6.9, 25%; 2025-26 +1.54, -5.9, 15%.
Break-even values 0.75 to 1.5 all helped. Partial profit taking and a monthly halt did not improve both periods.
Limits: the simulator moves the stop at bar close (as the bot does); copy trading and the grids are not included; the
methods themselves were chosen on this data, so absolute results are optimistic.

## 2026-12-29: position counts were the idle cause

On the owner's account all 6 slots were full and 4 shorts were open from 2026-12-28 21:26 to 29 03:35 UTC, so nothing new
could open, while open positions risked under 2% (limit 3%). Joint simulation of all signal methods, 72 USDT, one book,
portfolio risk 3%: 6 positions / 4 per side: 2023-24 +3.20/month, 2025-26 -0.62; 12 / 8 (same as 10/6 and 14/8):
+4.52 and -0.22, 22.5 trades a month against 20.6, worst month -7.9 against -6.8, drawdown about the same.
Changed to 12 / 8. The money-at-risk limit is unchanged. The joint simulation is harsher than the earlier per-group one:
with current rules 2025-26 is slightly negative, not +1.5.

## 2026-12-29: two blockers that dropped real signals

Replay of 72 hours: momentum4h gave 6 signals that passed the BTC gate and breakout_alt 5, while trend (32% share) gave 0.
Two rules discarded them on a small account:
1. momentum4h opened only while fewer than 3 positions of ANY kind were open, so it never ran with a normal book.
   Now it counts its own positions (up to 5). Joint simulation, 12/8, 3% risk: trades 22.5 -> 27.6 a month;
   2023-24 +4.52 -> +4.24; 2025-26 -0.22 -> +0.01, drawdown 29% -> 20%.
2. The sleeve's exposure cap (share x amount x leverage) could be smaller than one contract (LTC: 4 USDT against 2.3).
   The single smallest order now uses the account-wide room; its loss at the stop is still capped as before.

## 2026-12-29: idle share goes to the methods that have a signal (cap x2)

Owner's request. Replay that sizes trades like the engine (sleeve share, smallest order, portfolio 3%, 12/8 slots),
months since 2023-04, x1 -> x2 per month (2023-24 | 2025-26): 72 USDT +1.08 -> +1.13 | +0.35 -> +0.33;
200 USDT +1.72 -> +1.97 | +0.47 -> +0.42; 500 USDT +2.49 -> +3.70 | +1.50 -> +1.21. x3 widens both.
The number of trades does not change (28.6 / 31.2 a month): this changes size, not how often the bot trades.
Copy and indicators were not in the replay and are not enlarged.

## 2026-12-29: more coins, to give the 4-hour methods more chances

35 liquid perps tested per method. momentum_x and breakout_alt lost money on new coins in 2025-26 (PF 0.97, 0.99).
Whole-portfolio replay (engine sizing), trades a month and 2025-26 avg/month for 72 | 200 | 500 USDT:
now 29: +0.38 | +0.38 | +1.04; 15 coins on momentum4h+volume4h 44: -0.11 | -0.21 | +0.01 (rejected);
7 coins (2023-24 PF >= 2) on both 37: +0.24 | +0.23 | +0.63; 7 coins on volume4h only 32: +0.35 | +0.44 | +0.97.
Adopted the last. Several variants were compared on 2025-26, so read its numbers as optimistic.

## 2026-12-29: Crash catcher (`deepdip`) — the one fast idea that stayed positive after fees

Asked for a fast method that nets a profit after fees. 80 mean-reversion/breakout variants and 30 grid variants on 15m
bars, 16 coins, 2025 and 2026: none was positive in both years; high-frequency ones averaged -0.07% to -0.11% a trade.
Market orders on closed bars were never positive in all of 2024-2026. What stayed positive: buying an extreme drop
(16 x ATR96 under the 1-day EMA) within a minute, long only, stop 12 ATR, leave on a close above the EMA or after 48 h.

Replay with 1-minute candles, 36 coins (20 of them unseen when the rule was found), fees+slippage+funding deducted,
random coin order under a 4-position limit, 0.5% risk per trade, per 1000 USDT: 2024 about +51, 2025 +13, 2026 +56
USDT (5th percentile +38/+5/+35), worst drawdown about 43 USDT, about 4 trades a month, +2.9% net per trade.

Limits: the threshold was chosen after looking at 13/15/16/18 (13 was positive per trade but lost money once sized).
Without the 10 best days the result is about zero: it earns from rare crashes. Shorting spikes lost and is not traded.
Books of thin coins fail the depth check and are skipped. No future profit is implied.

## 2026-12-29: momentum 4H made cost-resistant; weekend grid added

**momentum4h.** The promotion gate kept it out because the replay lost under higher costs (PF 0.94) and thin liquidity (0.91).
Eleven variants were replayed with the repository's own simulator, overlay and weights (Trend + momentum + Meme, 2022-2026).
Adopted: long only, BTC/ETH/SOL/XRP/DOGE, 3.5xATR initial and trailing stop: PF 2.19 (high cost 2.12, thin liquidity 2.08,
2025-26 1.92), every year above 1.1, 481 trades, max drawdown 8%, against 3.31 PF and 47% without momentum at all, 52% with it.
Chosen among variants on the same data, so expect less live. The gate and the forward-evidence rules are unchanged.

**Weekend grid (`wgrid`).** Neutral OKX grid on 14 gold, gas and stock perps, Friday 21:00 to Sunday 21:00 UTC, range
1.5 x the average daily range, 6 cells, stops 1.5 half-widths beyond each edge. All-week grids (128 settings) had no edge.
Weekend settings: 10 of 54 positive in both halves; the best averaged about +0.03% of notional per contract-weekend, worst
-2%, 15 losing weeks of 87. Hourly bars, about ten months for most contracts, funding approximated, best of many settings:
the edge is very small and may be zero live.

## 2026-12-29: short grid sized from the whole balance, 4 cells

The grid never reached the exchange minimum from its 12% sleeve, even at 1000 USDT. It is now sized from the whole balance
(1.5% at the stop, times the regime scale), and may open the exchange-minimum grid if the stop then costs at most 2%.
Hourly replay 2022-2026 with the live entry rule: 4 cells vs the old 2w/1.5% (about 18): BTC+ETH+SOL PF 1.25 vs 1.11
(1.08 vs 0.95 with 0.2% extra cost per grid), better on each of BTC, ETH, SOL and DOGE; DOGE added. 2023 lost and 2024 was
flat to losing in every variant. Cell count chosen on the same data.

## 2026-12-30: wider Auto book (owner chose all three options)

Three fixed-risk sleeves join Auto after the original methods (`strategies/expansion.py`):
`trend_x_wide` (6 slots) and `momentum4h_wide` (4 slots, only while 4H momentum is approved or on probation) run the
unchanged rules on 20 more coins; `breakout1h` (5 slots) trades a close beyond the 120-hour range on the 10 core coins
with EMA200 and the BTC filter, 2.5 ATR initial stop and a 4 ATR trailing stop resting on the exchange.

As tested, every Auto signal method and `indicators` now risk a fixed share of the account (trend 0.5%, others 0.15%,
new sleeves 0.1%) and the smallest exchange order may risk up to 0.75% (was 0.5% for most methods). Auto may hold 16
positions (was 12), 10 per side (was 8), and open 8 a day (was 6). Per-trade, portfolio, daily-loss, kill-switch,
exposure and leverage caps are unchanged. Copy, grids, crash catcher and spot sleeves keep their sizing; single-method
users are unaffected.

Joint replay, 70 USDT, 0.07% (core) / 0.09% (extra coins) per side plus funding, real minimum contracts, mean of five
orderings, hourly trades generated by the shipped code. Trades a month / PF / return a month / max drawdown:
2023-03..2024: 43.9 / 1.94 / +2.61% / 15.3% (before: 20.5 / 3.45 / +2.90% / 11.9%).
2025..2026-12: 43.8 / 1.36 / +1.01% / 10.2% (before: 19.6 / 1.32 / +0.39% / 7.5%).
Doubled costs 2025-26: PF 1.26, +0.79%. 2025 alone +0.07% a month, 2026 +1.89%. Fixed sizing alone gave +0.62%.
`breakout1h` alone: PF 1.28 / 1.15. The smallest contract blocked 22 of 989 wide momentum signals (UNI, PEPE) and none
elsewhere.

Limits: variants were compared on 2025-26 and the coins are survivors, so expect less live. Copy and grids share the
live slots but were not replayed; the volatility overlay, derivatives gates, regime scale, learning, the x1.5 raise,
the stop-out pause and the 15% kill switch were not modelled (the 2023-24 drawdown reaches that level). The earlier
expansion above (2026-12-29) was rejected with engine sizing and before the momentum rule changed.

Copy leaders: the open-loss rule of #2394 scored PF 1.77 against 1.71 for the alternative filter and 0.89 without one
(56 days, weekly reselection), so it is kept. A leader whose open book cannot be read is no longer followed unchecked,
and one-way (posSide "net") longs are no longer copied as shorts.

`momentum4h_wide` was then replayed alone on its 20 coins (2022-2026, promotion stress tests): PF 1.49, high cost 1.44,
thin liquidity 1.07 (needs 1.15), 2025-26 1.07 (needs 1.30), only 2 of 5 years at 1.30 (needs 4). The momentum4h approval
was earned on five liquid coins and does not carry over, so Auto does not trade it (`regime.AUTO_HELD`); manual-mode users
still get its signals. All three wider sleeves are now offered as manual signals.

## 2026-12-30: residual momentum live in Auto (owner decision Dec 30 2026)

`resmom` (`resmom.py`) is a permanent live sleeve of the three Auto modes on OKX accounts. It does **not** pass the full
acceptance rule (PF >= 1.30 in only 2 of 5 years). The owner decided on Dec 30 2026 to run it live anyway; the exception
covers this method alone (`strategy_governor.OWNER_EXEMPT`).

**Rule.** Daily UTC bars. Universe: the 40 most liquid crypto USDT perpetuals (OKX instCategory 1) by 30-day median quote
volume, above 2M USDT, listed at least 90 days; pegged and legacy tickers excluded; LAB is ranked but never held.
Market = equal-weight mean log return (clipped at 50%) of the previous day's 20 most liquid. Residual = return minus the
previous day's 60-day beta times the market. Score = 28-day sum of residuals / their 30-day standard deviation.
Weekly: long the top 4, short the bottom 4; a holding stays while inside the top 8 of its side. Fixed stop at 3x the
30-day daily volatility, between 3% and 50%. A stopped or missed target is retried on the next day.

**Size.** 0.15% of the account per position, 1.2% for the sleeve, smallest contract allowed up to 0.5%. The other Auto
perpetual methods (including copy and deepdip) get 60% of their risk budget and of their smallest-contract allowance.
Grids, spot sleeves, single methods and manual trades are unchanged. Daily loss cap, kill switch, leverage cap, the 3%
portfolio risk cap and the gross exposure cap are unchanged and shared.

**Evidence** (OKX archive including delisted coins, fees, slippage, funding and contract minimums, 70 USDT, mean of the
seven weekdays). At 0.3% risk: 2025-26 PF 1.44, 0.84%/month, drawdown 9.2%, 17 trades/month; 2022-24 PF 1.28. Yearly PF
0.83, 1.70, 1.11, 1.15, 1.80. At the live 0.15%: 2025-26 PF 1.40, 0.38%/month, drawdown 5.9%, 14 trades/month.
On the bot's own coin list alone PF was 1.09, which is why the full universe is used. All 2025-26 profit came from shorts,
and 28 days was the best of its neighbours.

**Combined estimate.** 0.6 x the equity curve of the wider book of PR #2396 plus the sleeve curve: 0.98%/month in both
cases, drawdown 10.1% -> 7.9% (2025-26); 2.75% -> 2.19%/month, 15.7% -> 9.9% (2023-24). That baseline is #2396's
configuration (including momentum4h_wide, which #2400 later held back) and it ignores shared coins and the shared 3% cap.

Replaying the cut with real contract sizes (other methods only, 2025-26): before #2396 0.39% -> 0.34%/month, drawdown
7.5% -> 6.3%; with #2396 1.01% -> 0.51%, 10.2% -> 9.3%. In 2023-24: 2.90% -> 1.45% and 2.61% -> 2.57%.

**Differences from the replay.** One weekday (decide on Wednesday's close). Coins delisted inside the lookback are absent
from the market factor. Leverage is lowered so liquidation stays about twice as far as the stop. Spread, funding and OI
entry checks apply, with a depth floor scaled to the order. The volatility and correlation overlay is not applied to this
sleeve. Loss guards are shared with the account; slots and the daily trade count are separate. No future profit is implied.

## 2026-12-30: residual momentum checked independently, stop capped at 30%, wide momentum back in Auto

Independent replay of the shipped ranking code on 281 currently listed coins (survivors; 70 USDT, contract minimums,
flat funding charge, mean of the seven weekdays): 2025-26 PF 1.41, +0.52%/month, drawdown 6.9%; doubled costs PF 1.37;
2022-24 PF 1.21 (2022 alone 0.84). This agrees with the figures above. Capping the stop at 30% instead of 50% gave PF
1.45, +0.58% in 2025-26 and left 2022-24 unchanged; adopted. Universe 30/60, a 10M liquidity floor, 21-day momentum and
skipping wild coins were not better on both periods.

`momentum4h_wide` still fails alone (thin liquidity PF 1.01, 2025-26 PF 0.96; liquidity floors made it worse). It is
back in Auto because the book draws down less with it (five orderings: 15.3% -> 13.6% in 2023-24, 12.3% -> 10.2% in
2025-26 against the book without it).

Whole book, this change against the previous base (closed-trade equity for the other methods, mean of four orderings;
copy, grids, crash catcher and spot sleeves not replayed): 2025-26 +0.40% -> +0.86% a month, drawdown 11.4% -> 7.6%;
2023-24 +2.77% -> +2.15%, drawdown 11.1% -> 7.5%. Past results, not a promise.

Manual mode now receives the weekly book as cards; a tapped card opens at the sleeve's size and closes on rank exit.

## 2026-12-30: more trades by relaxing limits (not adopted)
Portfolio replay of the current methods, 2023-24 / 2025-26, monthly return and max drawdown. Now: +1.69% / +0.37%, DD 9.0 / 6.4.
Raising entries per day (8->14), open positions (16->24), method slots (x2) or total open risk (3%->4.5%) changes little or
lowers 2025-26. Same-side 10->16: more trades (41->48 a month), 2025-26 +0.30%. All together: 56 trades, +0.25%, DD 9.7.
Only the size factor on existing methods raises return (0.8: +2.50% / +0.46%, DD 11.6 / 8.5; 1.0: +3.02% / +0.60%, DD 14.5 /
10.6). That is more risk, not a better edge; left at 0.6 pending the owner's decision.

## 2026-12-30: hourly breakout initial stop 2.5 -> 4 ATR
Live small stop-outs prompted a test of wider stops (portfolio replay, 2023-24 / 2025-26). Hourly breakout at 4 ATR: monthly
return +1.69/+0.37% -> +1.81/+0.39%, PF 2.07/1.22 -> 2.28/1.26, max drawdown 9.0/6.4% -> 8.3/5.3%; size stays risk-based,
so the position is smaller. Trades fall about 3-5%. 3.5 ATR points the same way. A stop floor for every method was worse.
Spot grid, not adopted: dropping the sale on a BTC downturn helped 2023-24 but lost more in 2022 and 2026 in all 36 settings.
## 2026-12-30: Patient never ran in a range
Auto required confidence >= 35 for Patient in "uptrend or sideways", but that score measures trend strength: of 169 sideways
days in 2022-2026 none reached it. Range days now need BTC above its 100-day average instead. Patient-only replay on
BTC/ETH/SOL 1H (share of the account): 2022-24 +10.96% -> +11.86%, 2025-26 -4.69% -> -4.51%, max drawdown unchanged
(3.15% / 7.09%), about 9% more buys. Wider gates (transition too) added more buys with a deeper 2022-24 drawdown: not taken.

## 2026-12-31: in-place method fixes, performance-weighted risk, and maker-first entry (all methods active in Auto)

Owner instruction (Dec 31 2026): keep every method active in all three Auto sub-modes (`auto_smart`, `auto`, `auto1x`;
`regime.AUTO_HELD = ()`) and fix weak methods in place instead of removing them.

In-place fixes validated on live-faithful $70 replay (real OKX `minSz`/`ctVal`/`lotSz`, 0.07%/0.09% per-side fee+slippage,
0.01%/8h funding, `EXISTING_AUTO_RISK_SCALE = 0.6`, `BREAKEVEN_AT_R = 1.0`, `SHORT_LOCK = (2.0, 2.5)`, 16 slots, 3%
shared portfolio risk cap):
- `breakout4h` (BTC/ETH/SOL 4H): `EMA_N 50 -> 200`, `STOP_K 2.0 -> 3.0` (`AltBreakout4H` keeps `EMA 50, STOP 2.0`).
  Standalone OOS PF 1.36 -> 1.83 (+$3.34 -> +$5.08), 2x-cost PF 1.26 -> 1.72; joint OOS PF 0.72 -> 1.78 and unblocks `trend` (PF 5.68 -> 6.25).
- `momentum4h_wide` (20 mid-caps 4H): `ADX_MIN 20 -> 25`, `EMA_N 100 -> 200`, `STOP_K 3.5 -> 4.0`, `TRAIL_K 3.5 -> 5.0`.
  Standalone OOS PF 0.80 -> 1.17 (-$2.14 -> +$1.34), 2x-cost PF 0.74 -> 1.11; joint OOS PF 0.71 -> 1.21.
- `breakout1h` (10 core coins 1H): `TRAIL_K 4.0 -> 6.0`, `ADX_MIN = 22`, `VOL_X = 1.3`.
  Standalone OOS PF 1.05 -> 1.39 (+$1.44 -> +$9.33; shorts -$1.49 -> +$1.06), 2x-cost PF 0.96 -> 1.29; joint OOS PF 0.87 -> 1.03.
- `trend_x_wide`: tested wider stops (2.5/3.0 ATR) — degraded OOS PF (1.39 -> 1.10/1.28), so kept at `S1.5, T4`.
- `AUTO_FIXED_RISK` performance reweighting + safe post-only maker-first limit entry with market fallback (`okx_client.place_maker_first`).

Joint $70 portfolio results (all 11 signal methods active):
- 2023–24 IS: +1.57% -> **+1.77%/mo**, PF 1.53 -> **1.61**, Max DD 11.7% -> **10.4%**, 44.8 -> 39.7 trades/mo.
- 2025–26 OOS holdout: +0.66% -> **+0.94%/mo (+42%)**, PF 1.21 -> **1.32**, Max DD 11.1% -> **9.9%**, 45.1 -> 38.2 trades/mo.
- 2025–26 2x costs: +0.39% -> **+0.75%/mo (+92%)**, PF 1.11 -> **1.24**.
- Year-by-year PF: 2023 (1.37 -> **1.53**), 2024 (1.59 -> **1.67**), 2025 (1.06 -> **1.08**), 2026 (1.45 -> **1.70**).


## 2026-12-31: full Auto availability and opportunity-fair scheduling

Owner direction: no registered method that is already built should remain outside Auto solely because of the research-promotion gate. The 4H momentum method is included whenever its shipped signal is present; the governor still records historical and forward evidence but no longer acts as a silent availability switch. All three Auto modes share this path. Patient is available in every known BTC regime (10% sleeve in bullish/range states and 7.5% otherwise); the spot-grid sleeve remains in Auto in every regime but its own entry function still requires BTC above the daily EMA100. Native short-grid and weekend-grid entries retain their instrument/session-specific conditions.

The dedicated resmom sleeve is processed first so its 1.2% risk budget is not starved by other perps; the engine then reloads open positions and allocates the remaining shared risk to the rest of Auto. The Auto entry scheduler counts only unseen signal bars and visits methods with fewer fresh signals before methods with many signals, using the existing decision order to break ties. This gives rare methods such as DeepDip and the expanded sleeves a chance to use shared position and stop-risk capacity before a high-frequency method consumes it. The existing Auto risk multiplier is set to 0.8, with the shared 3% portfolio stop-risk cap, 5% daily loss cap, 15% peak-drawdown kill switch, 3x leverage ceiling, and 3x gross-exposure ceiling unchanged. These changes are deployment hypotheses; their incremental return contribution must be measured by the full research run and live forward results, not assumed from the earlier configuration. All three Auto submodes expose the same built-in method set; Auto1x holds perpetual and contract-grid leverage at 1x.

## 2027-01-01: fast 4H breakout sleeve (`breakout_fast`) and paper-demo check

Added as a new Auto/manual signal method so the book has more chances and stays active without loosening
any money or position limit. Rule: `strategies/breakout_fast.py`, a close above the previous 20-bar (4H)
high, price above EMA200, BTC daily EMA100 direction filter, long only, initial stop 2.5xATR(14), exit on
a close 4xATR(14) below the best close since entry. Auto sizes it by the existing fixed-risk table
(0.15% of the account per trade), 4 own slots; portfolio stop risk (3%), daily loss cap (5%), 15% kill
switch, 3x leverage and 3x gross-exposure caps are unchanged.

Evidence on public OKX 4H candles, 2022-2026, the repository simulator (next-bar-open fills, stop-first,
0.07% per side fee+slippage = 0.14% round trip, 0.01% per 8h funding always charged, BTC daily regime
gate with direction filter). Two instrument sets: the five liquid coins the parameters were chosen on
(BTC, ETH, SOL, XRP, DOGE) and five other liquid coins not used for the choice (BNB, LINK, ADA, AVAX,
LTC; BNB starts 2022-12). "Full" is one continuous replay; yearly rows start fresh each January.

| Rule / set | Trades | Win % | PF | Return % | Max DD % |
|---|---:|---:|---:|---:|---:|
| `breakout_fast` N20 S2.5 T4 — core 5 | 280 | 32.5 | 1.78 | 69.1 | 11.7 |
| `breakout_fast` N20 S2.5 T4 — other 5 | 276 | 31.2 | 1.82 | 72.3 | 18.1 |
| `breakout_fast` core, doubled costs | 280 | 31.8 | 1.71 | 62.4 | 12.0 |
| Existing `breakout4h` N55 S3 T6 — core 5 | 167 | 35.3 | 3.01 | 102.3 | 13.0 |
| Existing `breakout4h` — other 5 | 166 | 27.7 | 1.83 | 46.0 | 13.0 |

Yearly `breakout_fast` (core 5): 2022 7 trades PF 0.41 / -1.2% (most of 2022 had BTC below its EMA100, so
the long-only filter kept it out), 2023 84 trades PF 1.80 / +20.4%, 2024 82 / 2.33 / +35.9%, 2025 70 /
1.43 / +9.0%, 2026 37 / 1.38 / +5.1%. Other 5 coins: 2023 79 / 2.29, 2024 92 / 1.72, 2025 64 / 1.45,
2026 36 / 2.02. The shorter window adds trades against `breakout4h` (same five coins, longer 55-bar rule)
and is correlated with it; only one per coin can be open at a time. Limits: current listed coins only
(survivor bias), variants were compared on the same data, 2022 has very few trades, and this is a
standalone replay, not a full live-parity Auto replay. Past results are not a promise.

Earlier 4H pullback / MACD / RSI-cross candidates tested on the same data did not pass both halves
(PF 0.27-0.99 in 2025-2026) and were not added.

Paper/demo check: the repository tests drive paper entries with `DEMO_ENABLED=true`; the default stays
`false` in `config.py` (demo mode is not offered to live users). A local paper tick against public OKX
data on 2027-01-01 01:57 UTC, with `DEMO_ENABLED=true` only in that process and one paper Auto user
(100 USDT, OKX), processed 1 user: 183 strategy checks, 0 errors, 0 fresh price signals at that minute,
and the Patient sleeve bought one paper BTC lot (5 USDT at 49205.4, paper target 51173.7). No OKX order
was sent. No file was changed for the test, so the default remains `false`.

## 2027-01-01: fast 4H breakout on ten coins

Added BNB, LINK, ADA, AVAX and LTC (the set the rule was checked on but not chosen on) to `breakout_fast`.
Whole-book replay with all signal methods, Auto risk factor 0.8, late short lock:

| | 2023-24 return/month, max DD | 2025-26 return/month, max DD |
|---|---|---|
| 5 coins | 2.20%, 11.8% | 0.73%, 8.6% |
| 10 coins | 2.90%, 11.8% | 0.72%, 8.6% |

Trades per month: 34.6 -> 35.6 and 35.8 -> 35.9. At factor 0.6 it was mixed (2025-26 0.54% -> 0.45%).
A small gain in activity, not a large one. The replay is an approximation of the live engine.

## 2027-01-01: half size for stretched entries ("do not chase")

Idea: let the rest of the market judge a signal at entry. Ten entry conditions were measured on the replayed Auto trades
(12 signal methods, 1,541 trades; edges chosen on 2023-24, checked on 2025-26). A price far above the daily EMA50 (below,
for a short) had the lowest average R in both periods. Rule: gap above 7.5% -> half risk; the trade is still taken.

Whole portfolio, 70 USDT, risk factor 0.8 (return a month / max drawdown / profit factor):

| Year | Before | With the rule |
|---|---|---|
| 2023 (from March) | 2.20% / 11.5% / 1.73 | 2.15% / 10.7% / 1.83 |
| 2024 | 3.66% / 16.2% / 2.12 | 3.72% / 14.3% / 2.41 |
| 2025 | 0.44% / 9.8% / 1.16 | 0.69% / 8.1% / 1.32 |
| 2026 | 1.13% / 9.7% / 1.38 | 1.24% / 8.2% / 1.56 |

Thresholds of 5%, 10% and 15% gave the same direction. 500 USDT gave the same direction. Skipping these entries scored
higher but removed about a quarter of the trades, so it was not used. A size increase when two methods agree showed no
portfolio effect (size is capped) and was dropped. Limits: one rule picked from ten on the same history; daily averages in
the study used UTC days; the replay approximates the live engine. Past results are not a promise.

## 2027-01-01: short before large token unlocks (`unlock.py`), paper watch with automatic activation

Data: DefiLlama emission schedules (public dataset files), OKX daily perpetual candles. Rule tested: a cliff of at least
5% of circulating supply, at least half to team/investors; short at the daily open 3 days before, cover 7 days after,
30% stop, 0.14% round trip and 0.03% a day funding.

| Unhedged | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|
| Trades | 15 | 27 | 37 | 35 |
| Average per trade, on the position | -0.54% | +5.37% | +5.66% | +4.47% |
| Profit factor | 0.90 | 2.16 | 2.30 | 1.68 |

Placebo: with BTC hedged, the same rule on random dates of the same coins earned +0.8% (2023-24) and -0.2% (2025-26)
against +5.4% and +3.0% on real unlock dates (random beat real in 4% and 2% of 200 draws).

Limits that make forward evidence necessary: the schedules are today's documented ones and may have been revised after
the fact; delisted coins are missing; one coin (STRK) is about a fifth of the trades; the rule was chosen among many
variants. So it trades on paper first. Real Auto entries start by themselves after 15 closed paper trades with a positive
average and profit factor >= 1.3 over the latest 30, and stop by themselves when that no longer holds. Expect about three
qualifying events a month, so activation takes months.

## 2027-01-02: no buying against a BTC downtrend (`regime.LONG_GUARD`), and five ideas that failed

The owner's 32 closed trades since Dec 20: net -0.21 USDT. The 20 with the BTC daily trend made +0.21; the 12 against it
(all buys, BTC under its 100-day EMA) lost 0.42. Small sample. Replay (12 candle methods, 70 USDT, factor 0.8; % a month /
profit factor), blocking only buys under the EMA:

| Year | Before | After |
|---|---|---|
| 2023 | 2.16 / 1.73 | 2.16 / 1.73 |
| 2024 | 4.74 / 2.54 | 4.75 / 2.54 |
| 2025 | 0.11 / 1.04 | 0.11 / 1.04 |
| 2026 | 1.24 / 1.42 | 1.29 / 1.45 |

Most replayed methods already filter by BTC, so the historical effect is small; copy trading cannot be replayed and is where
the live buys came from. Auto only; manual choices are unchanged.

Not adopted: blocking both sides against BTC (worse in 2023, 2025, 2026); market breadth filter (better 2024, much worse
2023); the coin's own EMA50 filter (mixed); Kaufman efficiency ratio and Hurst exponent gates (mostly lower returns);
hour-of-day seasonality on 15m data of ten coins (signs flip from 2025 to 2026, and every mean is under the 0.14% cost).
