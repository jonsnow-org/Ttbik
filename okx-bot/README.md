# OKX trading Telegram bot

A Telegram bot that links a user's OKX account with an **OAuth link + code** (no password, no API key), lets them pick an
allocation (10 / 20 / 50 / 75 / 100 USDT or a custom amount) and a **trading method**, and then trades automatically by programmed rules.
New users start in paper mode. Live trading remains available to every user when the operator's `LIVE_ON` switch is enabled; each user must still connect their own OKX account using the existing OAuth link-and-code flow, choose an allocation and explicitly confirm live mode. No user is switched to live automatically.

> Risk: this is an experimental robot. Nothing here guarantees profit and users can lose money. How the methods were chosen, with every
> backtest number and its limits: [RESEARCH.md](RESEARCH.md).

## Methods the user can choose (`/strategy`)
| Method | Rules | Historical evidence (pre-2026-12-21 risk model; not a current forecast) | Risk per trade |
|---|---|---|---|
| 🧠 **Pro** (`strategies/momentum.py`, `momentum4h`) | 4H momentum (30/90 bars agree + EMA100 + ADX>=20), long and short on 10 liquid perps, only with the BTC daily regime (EMA100), 2.5xATR stop then 2.5xATR trailing stop | passed the walk-forward rule: profitable in each year 2022-2026, PF 1.38, max DD 20% (RESEARCH.md) | 0.75%, leverage <= 3x |
| 📈 **Trend** (`strategies/trend.py`) | daily Donchian 55/20 on BTC, ETH, SOL; stop 2xATR; exit on 20-day channel; in a confirmed downtrend of the coin, shorts already on a 20-day low | historically PF 2.89; only 79 trades, low sample size | 1.5%, leverage <= 3x |
| 🎰 **Meme breakout** (`strategies/lottery.py`) | 20-day closing high on 2x volume, 11 liquid meme perps, stop 8%, exit below EMA10 | weak: ~30% win rate, median trade loses, lost money in 2026, survivor-biased list | 0.5%, leverage <= 2x |
| 👥 **Copy traders** (`copytrade.py`) | follows public OKX lead traders with at least 15 history trades and a positive price-return mean after estimated costs; 8% stop | limited 90-day sample; second half PF 1.29; hypothesis, not proven | 1.5% of its sleeve |
| 🐢 **Patient** (`patient.py`) | **spot, no leverage, no stop**: buys small lots of BTC/ETH/SOL on a 1% dip below the 24 h average and immediately places an exchange-side limit sell at +4% (about +3.8% net). Patient lots are never sold below the target. Auto keeps Patient available in every known BTC regime (10% in bullish/range states and 7.5% otherwise); its own dip and capital brakes decide when it actually buys. The spot grid is also an Auto sleeve in every known regime, but its entry function only buys above the BTC daily EMA100. | history 2023-2026: ~95% of entries reached +4% (median 3 days), ~5% never did (about -53% at the end of the data); positive in 2023-24, negative in 2025-26 | lot = 12% of the amount (min 5 USDT), max 2 lots per coin, max 50% of the amount invested, buying stops while unrealised loss > 10% of the amount |
| 🕸 **Spot grid** (`patient.grid_step`, Auto only) | spot, no leverage, BTC above daily EMA100 only: 6 levels one daily ATR apart, each sold one level up. **Sells at a loss** when BTC turns down, or a coin falls under the lowest level with its grid 5% down. | simulated on 70 USDT at the live 15% cap: 2023 +3.3, 2024 +2.9, 2025 -3.9, 2026 +0.6 | at most 15% of the amount, lots of 5 USDT or more |
| ✋ **Manual** | Signal cards only (they lost money in replay, and say so); the bot opens nothing by itself and manages stops | user decides |
| 🤖 **Auto, three choices** (`regime.py`; `auto_smart` selects leveraged mode only in a clear BTC trend with confidence >= 60, otherwise selects 1x) — **1x** (`auto1x`: eligible perpetual and contract-grid methods at 1x, plus Patient and Spot Grid) and **leveraged** (`auto`: perpetuals and contract grids up to 3x, plus Patient and Spot Grid); every built method competes when its own signal, regime and session rules allow it | all registered strategies, expansion methods, the dedicated Residual Momentum sleeve and both spot methods; at least 20% remains cash | deterministic and explainable; `/why` shows regime, allocation and risk scale | shared stop-risk, daily-loss, drawdown, leverage and gross-exposure limits |

## Quantitative validation and Auto portfolio research

The research workflow now tests both the existing Trend/Meme Auto OHLCV core and a separate Auto+Pro challenger on a mixed 1D/4H portfolio. It uses OKX's actual `realizedRate` at each observed settlement timestamp; the predicted `fundingRate` is not treated as a settled value. The public history covers up to three months. Missing actual-rate fields and expired history receive a separately counted one-sided fallback cost at the instrument's inferred settlement cadence (8h default with no observations). All sleeves share the same stop-risk and gross-exposure budgets. The replay adds next-open execution, OHLCV-derived spread/impact proxies, participation-limited partial fills and rejections, fee/funding charges, stress-cost and low-liquidity scenarios, a 2025-2026 chronological robustness holdout (not a blind test, because earlier standalone research inspected this period), and strategy P&L correlations.

## Independent forward-paper portfolios

While the engine process is running, a background observer updates three independent virtual books every five minutes: **Auto OHLCV** (Trend + Meme only), **Trend-only**, and **Pro 4H**. Each starts with a separate fixed virtual 1,000 USDT allocation; positions are sized with the shared stop-risk and gross-exposure limits, use confirmed hourly candles for stop/target checks, and are persisted in the existing SQLite research store. The observer also runs when there are no active bot users, so a maintenance pause on new live entries does not stop research collection. On scheduled hosts that execute `tick.py` as a one-shot process, the runner awaits this observer only after the tick has completed all existing-position management; the always-on bot loop leaves it non-blocking.

Paper fills use the observed public ticker at the observation time, a 0.14% round-trip execution-cost reserve, and a conservative one-sided 1 bp funding reserve per 8 hours. This funding reserve is an explicit fallback assumption, not a claim about the actual settled OKX rate. Summaries include closed trades, realized return, profit factor, realized-equity drawdown and open exposure; `forward_paper.report(store)` reads the latest comparison. Copy and native Grid are excluded from the Auto paper book because their current public signals and path-dependent fills are not reconstructed by the OHLCV observer. These books never create OKX orders, use credentials, alter users' positions, or authorize switching off maintenance.

The live engine now writes five-minute timestamped SQLite snapshots of market microstructure, Auto decisions, public Copy leader positions/selection, Grid opportunities, and the strategy-governor decision while it runs. Copy and native OKX Grid remain excluded from historical pass/fail until enough forward observations and exchange execution/fill history are accumulated; the historical OHLCV archive cannot recreate those decisions or past order-book depth. Every registered strategy is available to Auto when it emits a valid signal. 4H momentum is no longer withheld behind a promotion gate; it uses its explicit Auto risk allocation and remains independently measured by the research governor. The governor reports historical and forward evidence without silently removing an already-built strategy from Auto.

## Autonomous strategy decisions

The strategy research governor is an evidence-driven deterministic monitoring system, not a language model or an unsupervised learner. No operator action is required for routine evaluation: GitHub Actions runs walk-forward research daily at 02:17 UTC and publishes a commit-stamped evidence policy only after tests and the backtest finish successfully; a failed run writes a deny policy for research eligibility. This policy records evidence and does not silently remove an already-built method from Auto.

Historical eligibility requires at least 200 trades, overall PF >= 1.30, maximum drawdown <= 20%, PF >= 1.30 in at least four of five calendar years, positive high-cost return with PF >= 1.15, positive low-liquidity return with at least 100 trades and PF >= 1.15, and a positive 2025-2026 holdout with at least 100 trades and PF >= 1.30. A legacy research-screen pass is not sufficient.

The forward governor additionally requires 100 closed paper trades, PF >= 1.30 and max drawdown <= 10% over that window, PF >= 1.10 and positive net P&L over the latest 50 trades, and lifetime PF >= 1.15 with both realized and marked-to-market drawdown <= 12%. The governor continues to flag deteriorating evidence and stale research state for visibility. Auto availability is no longer silently switched off by this gate; strategy-level trade learning can reduce risk using each account's own settled outcomes. The 500-trade details list is only a display ring buffer; cumulative counts, P&L, PF and realized drawdown are retained separately.

Auto strategy availability changes only which built methods can compete for entries after a user has chosen Auto. It does not connect accounts, choose an allocation, change paper/live mode, start a user's bot, grant trading consent, or bypass any existing risk and exchange-side stop. The user still performs login, start and live-trading authorization.

**Residual momentum (`resmom.py`):** dedicated Auto sleeve at 0.15% risk per position and 1.2% total. Other Auto perpetual methods now use 80% of their calibrated risk budget before account-specific trade learning. See RESEARCH.md.

## Engine (`engine.py`)
`engine.tick()` evaluates every active user once (bounded parallelism). For each user: (1) manage open positions (paper: simulate stop/take-profit on
closed hourly candles; live: reconcile with the exchange, apply channel exits), (2) risk gates (5% daily loss cap, 15% peak drawdown kill switch, 3% aggregate open-stop-risk ceiling),
(3) look for fresh signals (only within 18 h of the daily close, once per bar and instrument) and open positions sized by `risk.size_trade`.
A live order always carries an exchange-side stop loss, never opens over an existing position in the same direction/instrument, and is skipped if the available balance
cannot cover the margin. Submissions use a deterministic client order ID; uncertain responses are reconciled without resubmitting. Live P&L is booked from OKX
position history when available; missing settlement or exchange/local position mismatches halt new entries rather than using an estimated live result.
Hosts that stay awake: `bot.py` runs the engine in a background loop (every 60 s). Hosts that sleep: run `python tick.py` from a scheduler.

## Menu (no typed commands)
The whole UI is a persistent bottom keyboard. «💰 Capital» is the **only capital control**: it shows the current allocation and sets the new total. Example: to change 10 USDT to 15 USDT, enter 15 (not 5). It never pauses/restarts, transfers funds to OKX, or resizes existing positions. In live mode, only the increase over the previous total is checked against free OKX balance; decreases remain available even if that endpoint is temporarily offline. The new total applies to future entries.
The menu also includes the strategy, paper/live mode, start/pause, status, positions, report, Auto explanation, prices, opt-in signal cards, the button guide, Quant Pro, language, disclaimer and managed-position close/logout actions. The guide explains every control. The bot sends a daily summary after 18:00 UTC.

## Commands (shortcuts only)
`/start` disclaimer + consent · `/connect` OKX link + code · `/amount` · `/strategy` · `/mode` (paper default; live remains available to all users while the owner switch is on, with per-user confirmation) · `/resume` `/pause` ·
`/status` · `/positions` · `/report` · `/why` · `/help` · `/analytics` · `/forward` (owner-only virtual paper report) · `/plans` · `/paysupport` · `/refund` (admin only) · `/panic` (pause new entries and close bot-managed positions) · `/logout` (blocked until bot positions/orders are reconciled) · `/lang` · `/disclaimer`.

## Command details
| Command | What it does |
|---|---|
| `/start` | shows the disclaimer; the user must accept before anything else works |
| `/connect` | starts the OKX OAuth device flow: bot replies with a link and a code, then confirms when approved |
| `/amount` | sets the total allocation (10/20/50/75/100 or custom); it replaces the previous cap and does not stop the engine. In live mode only a positive increase is checked against free OKX balance. |
| `/mode` | paper (default) or live; live must be available in operator configuration, with a connected account, an amount and explicit confirmation. All users are eligible while `LIVE_ALL_USERS=true`. |
| `/status` | link, mode, amount, trading state, and (read-only) balance and open positions |
| `/pause` `/resume` | stop / allow new positions |
| `/panic` | pause new entries and close only positions tracked by this bot; unrelated/manual OKX positions are not swept. Live closures are confirmed and reconciled; unresolved orders remain under monitoring. |
| `/logout` | blocked while bot-managed positions remain open or under reconciliation; then revokes OAuth and removes the user's OKX login state |
| `/plans` | buy an optional one-time 30-day Quant Pro analytics subscription using Telegram Stars |
| `/analytics` | view historical trade analytics while Quant Pro is active |
| `/disclaimer` `/lang` | disclaimer text, Arabic / English |

## How login works (verified)
`okx-auth login --site global --manual` registers an OAuth client and prints `{userCode, verificationUri, expiresIn}`;
the user opens the link on okx.com and types the code; `okx-auth status` flips from `pending` to `logged_in`.
Every Telegram user gets their own `HOME` (`DATA_DIR/users/<id>`), so each user has a separate OAuth client and
tokens; the bot never sees a password. The `okx` CLI is then run with that user's `HOME`.

## Security rules enforced in code
- Command allowlist (`okx_client.run_okx`): only account balance/positions/positions-history/config, public ticker/candles, and approved swap place/get/close/cancel/orders/leverage plus the restricted grid subcommands.
- Stop-loss watchdog (`engine._watch_stop`): every cycle each open live position must have a stop resting on OKX. A confirmed missing stop is restored reduce-only at the tracked price (the only algo order the bot places); if the price is already past it or OKX refuses it, the position is closed. A failed query never triggers an action. A take-profit cancelled together with the stop is not restored.
- API-key linking reads the key's permissions from OKX and refuses keys with Withdraw, without Trade, or with unreadable permissions. Docker redeploys let the engine finish its cycle (SIGTERM, 60s grace).
  There is no code path for withdrawals or transfers (tested).
- New users start in **paper** mode. Real mode is open to everyone by default (`LIVE_ENABLED=true`, `LIVE_ALL_USERS=true`) but each user must accept the disclaimer, link their own OKX account and press the live-confirm button. `LIVE_ENABLED=false` is the operator kill switch (forces everyone to paper); `LIVE_ALL_USERS=false` + `LIVE_ALLOWLIST=<ids>` restricts it.
  On Oracle both come from the repository file `deploy/okx-bot/LIVE_ON` (the code default is now open to all users; delete that file or set `LIVE_ENABLED=false` to force paper).
- `risk.py`: per-trade risk is cost-inclusive; portfolio stop-risk is capped at 3% of the user's allocation; gross notional is capped at 3x; daily loss cap 5%; peak drawdown kill switch 15%; leverage <= 3x; exchange-side stop loss mandatory; instrument allowlist; max 3 open positions. Minimum exchange contracts are refused if they exceed the strategy's own risk budget.
- `intelligence.py` + `marketdata.derivatives_context`: directionally crowded funding, wide top-of-book spreads and sharp OI unwinds can block entries; OI surges reduce risk.
- `regime.py`: uptrend/downtrend/sideways/transition/high-volatility/unknown classifier; missing BTC context blocks new Auto entries; the short-grid sleeve is only eligible in confirmed downtrends.
- `engine.py`: fixed `clOrdId` and persisted pending-order records recover uncertain submissions after restarts; OKX position IDs and settled history underpin live P&L; mismatches or missing settlement halt new entries.
- `analytics.py`: historical-only performance metrics by strategy. Quant Pro is a 30-day, non-recurring XTR subscription; it does not alter trade execution or access to core trading.
- Secrets only from environment variables (never committed). The httpx logger is muted because Telegram puts the
  bot token in request URLs.
- Known limits: the OAuth token OKX grants today also carries the `live:asset_transfer` scope and `okx-auth` has no
  option to request fewer scopes. Treat the host as holding sensitive tokens: dedicated machine, `chmod 700` data dir,
  no untrusted code on the same host, no auto-update from a branch.

## Run locally
```bash
pip install -r requirements.txt
export TELEGRAM_BOT_TOKEN=...   # from @BotFather
python bot.py
python -m unittest tests/test_all.py
```
Needs the OKX CLI on the machine: `npm i -g @okx_ai/okx-trade-cli` (downloads `okx-auth` for linux-arm64/x64).

## Deploy (free, does not sleep): Oracle Cloud Always Free
See `deploy/`. `sudo TELEGRAM_BOT_TOKEN=... ADMIN_IDS=... bash deploy/install-vm.sh` installs Docker, creates `/var/lib/okxbot` (700) and the compose
project; fill `deploy/bot.env` (copy of `bot.env.example`), run the script again. Update manually after reviewing the diff.
Do not use Render's free tier for this bot: it sleeps after 15 minutes and its 750 free hours are shared by the account.

## Roadmap
- **Next validation:** rerun the walk-forward research with the current cost-inclusive portfolio risk model; the performance table below is a historical baseline from before these sizing changes and must not be treated as the current engine's result.
- **Forward validation:** run the full current version in paper mode for several weeks, monitor execution slippage, funding, settlement mismatches, strategy-level expectancy and portfolio drawdown, and require independent out-of-sample evidence before increasing any sleeve's allocation.
- **Live access:** preserved for all users under the existing OAuth flow and explicit per-user opt-in while the operator's global switch is on. The service still needs jurisdiction-specific legal review before being marketed as a managed or regulated trading service.

## Current hosting (2026-12-19): Ample server `okxbot` (1 vCPU / 1 GB, x86_64)
- Set up with `deploy/ample-setup.sh` (Node 22 + OKX CLI + bot + venv under `/srv/okxbot`, data in `/var/lib/okxbot`). Verified there: unit tests pass and the OKX link+code login works.
- The plan gives only 50 "background hours" a month and idle servers freeze after 60 s, so the bot runs in **webhook mode**
  (`WEBHOOK_URL`, `WEBHOOK_SECRET`): Telegram's request wakes it. The login check is a button, not a background poll.
- Still needed to go live: a new bot token from @BotFather delivered **without pasting it in a chat**, then
  `ample service start` (kind web, public) with `TELEGRAM_BOT_TOKEN`, `WEBHOOK_URL`, `WEBHOOK_SECRET`, `ADMIN_IDS`, `LIVE_ENABLED=false`.
- Oracle Always Free is still the better long-term home (no sleep, persistent disk): see `deploy/install-vm.sh`.


## Market signal cards (like a signal-feed bot)
`signals_feed.py` scans gold, silver, oil, TSLA/NVDA/AAPL/SPX, HYPE, majors and memes on 1H candles (EMA 9/21/50, MACD, RSI, 24h momentum). Only strong consensus (|score| >= 4) becomes a card; flat markets (e.g. closed stock/gold perps at weekends) are skipped. The engine loop pushes at most one card per user every 3 h and 5 a day (05:00-22:00 UTC; "📡 Signal alerts" button turns it off). A card shows price, 24h change, indicator label, stop and target, with **Long/Short** and **Next signal** inline buttons. Tapping Long/Short opens a stop-protected trade in the user's mode (paper by default; live stays gated) with 1% risk of the user's amount, same risk gates as automatic trades, refused if the price moved > 0.4% since the card. Honest note: indicator consensus describes the current tape and was never shown profitable here.


## Entry protections (`protections.py`)
Modelled on Freqtrade's StoplossGuard / MaxDrawdown / CooldownPeriod / LowProfitPairs, plus a frequency cap (the LLM trading contests lost mostly to over-trading and leverage). They only block NEW entries, for automatic trades and signal-card taps alike: 2 stop-outs within 12h -> pause 12h; realized loss > 8% of the amount within 48h -> pause 24h; same instrument re-entry cooldown 24h; an instrument with 3+ trades and a net loss in 7 days -> blocked 48h; max 6 entries per 24h. The user is told once a day per reason, not every minute.


## Visibility, speed and real mode
- **Scan diagnostics:** `/why` also reports the latest strategy/instrument scan: how many checks ran, how many produced no setup, how many signals passed market filters, and how many were blocked by funding, spread, order-book depth, open-interest history or data errors. The counters are a single overwritten snapshot (not a growing log), contain no account data, and do not change entries, sizing or risk limits. Account-specific sizing/protection skips remain in **Activity**.
- **"📊 Status" is a dashboard**: running/paused, mode (paper/live, and whether live is locked), method, amount, OKX link, **engine heartbeat** (green with the age of the last scan and its duration, red if silent for 3 intervals), open positions with unrealized P&L, realized P&L today, active protections, alerts, last Auto decision and the OKX balance. Pressing "Start trading" now replies with the settings and what happens next. "📋 Activity" lists the last 10 events in plain language.
- **Speed (measured on the Linux dev host against live OKX):** a full cold signal scan of the 14 strategy instruments takes ~0.7 s (was 6.7 s sequential; now concurrent), the 15-instrument card scan ~0.6 s, a cached scan 2 ms. OKX CLI calls: login check 0.9 s, balance 1.3 s, set leverage 0.9 s, **market order with exchange-side stop + take profit 0.9 s**, close 0.9 s (each CLI call spawns a process). `ENGINE_INTERVAL` (default 20 s) is the engine tick, so a daily-bar signal is acted on within ~20 s + ~1 s of the scan.
- **Real mode:** the live path (leverage, market order with attached OCO, position read-back, close) was verified end to end on a real OKX account with the smallest contract. Code default is now open to all users (`LIVE_ENABLED=true`, `LIVE_ALL_USERS=true`); restrict with `LIVE_ALL_USERS=false` + `LIVE_ALLOWLIST=<ids>` or kill it with `LIVE_ENABLED=false`. Each user still needs a linked OKX account, an amount, a method and the live-confirm button (which states the risk of losing the money). Honest note: sub-second "instant" strategies are NOT enabled: at ~1 s execution and 0.14% round-trip cost a 1-second move (~0.002%) can never pay for itself; the bot is fast at reacting to signals, not at scalping.


## Methods, Auto portfolio and copy trading
- **Methods the user can pick:** Trend (Donchian), Meme breakout, **Copy traders**, and **Auto**. The experimental "Fast" method was **removed** (it lost money in every test).
- **Auto = the full portfolio manager (`regime.py`, `engine.py`).** Every registered signal strategy and expansion method is eligible when its signal passes its own market, regime and session conditions; Patient and Spot Grid are also included in every known BTC regime. The weekly Residual Momentum sleeve is filled first up to its 1.2% total-risk cap, then the other Auto perps compete for the remaining shared 3% portfolio stop-risk budget. The other perps use 80% of their calibrated risk, with account-specific trade learning still able to adjust their size. Patient receives a 10% sleeve in bullish/range regimes and 7.5% otherwise; Spot Grid has a 15% sleeve but only buys while BTC is above its daily EMA100. Auto retains at least 20% cash, and the 5% daily-loss cap, 15% drawdown kill switch, 3x leverage ceiling and 3x gross-exposure ceiling remain shared. The scheduler gives methods with fewer fresh signals first access to available positions and risk budget.
- **Copy traders (`copytrade.py`).** Uses OKX's *public* copy-trading API (no credentials): `public-lead-traders`, `public-subpositions-history`, `public-current-subpositions`. Every 6 h it rebuilds the followed list: >= 15 closed trades in the public history and a positive mean price return per trade after 0.24% round-trip cost, best 15 by that mean. When a followed trader opens a position (< 15 min old) on an allowed instrument, the bot opens its own position with its own sizing and a fixed **8% exchange-side stop**, and closes it when the lead closes theirs (never on a failed lookup) or after 5 days.
  - **Evidence (90 days of public histories, walk-forward: traders selected on the first half, tested on the second, price paths from OKX candles):** with the 8% stop the followed set had PF 1.56 over 589 trades (1.82 / 1.29 in the two halves) versus PF 1.02 for 15 random traders; with a 2-3% stop it vanished (PF about 0.96). The followed traders' own wins mostly come from holding through large drawdowns (averaging down), so a tight stop destroys the edge and the wide stop is mandatory. Sample is small, the last half is below the 1.3 bar used elsewhere, and survivor bias applies (lead lists only contain traders who have not blown up). It is a hypothesis with some support, not a proven method.
  - **Cannot copy closed bots** (Grok, Mira, etc.): they publish neither trades nor logic. Only OKX lead traders are public.
- **OKX built-in bots (Grid, DCA/Martingale, Recurring, Smart Portfolio) are NOT used, by test.** Grid was backtested (spot grid on BTC/ETH/SOL 1H, about 19 months, 0.08% fee per fill, 2% stop, 14-day cap): unfiltered it loses (PF 0.26-0.40, about -2.5% per episode). Entering only in a sideways regime (daily ADX14 < 20) gave 33 episodes with PF 1.76 and +0.9% mean per ~13-day episode, but the first half was negative (-0.13%), ETH was negative, the worst episode lost 9.2%, and with ADX < 25 PF fell to 1.09. That is about 0.07%/day on the grid's capital, too small and too unstable to justify the extra real-money failure modes (leftover bots, stuck orders). DCA/Martingale is averaging-down (the risk profile behind the lead traders' high win rates) and Recurring Buy is long-term accumulation, so neither fits a risk-capped bot. Revisit if a larger sample changes the picture. **Wider sweep (24 pre-listed variants: neutral / long / short contract-style grids, 2 widths, 2 cell sizes, 7 or 21 days, BTC/ETH/SOL/gold, same 19 months):** every long grid lost (PF 0.27-0.51 in all thirds); neutral grids were inconsistent (first third PF 0.2-0.4); only the SHORT grid in a confirmed downtrend (daily close < EMA50 and ADX14 >= 20, width 2.5 ATR, cell 0.8%, 7 days, 3% stop) passed the PF >= 1.3-in-every-third rule (167 episodes, +0.57% per 7-day episode on notional, PF 1.84; BTC 2.19, ETH 1.57, SOL 2.37, gold 1.10). **Caveat: that window was a bear market (BTC -55%, ETH -39%, SOL -65%) and gold, which did not fall, shows no edge, so this is most likely a disguised short-trend bet, unproven in rising markets; episodes across BTC/ETH/SOL are correlated, and it is the best of 24 variants.** Integrated only as the Auto short-grid sleeve below.
- **Short-grid sleeve (Auto only, `gridbot.py`, `strategies/grid.py`):** OKX native short contract grid, only during a confirmed BTC/ETH/SOL downtrend; range and cells are ATR-based, 2x leverage, exchange-side stop and 7-day maximum hold. Risk is bounded by the current portfolio/sleeve budget. Paper mode uses the grid simulator. **Live creation requires the exact current minimum investment returned by OKX plus 10% headroom; if the quote is unavailable the live grid is refused rather than sized from a guessed floor.** Grid details are reconciled and a failed stop/detail lookup never silently books a live estimate. The 19-month historical sweep was entirely bearish; it is not evidence for rising-market performance.
- **Monetisation hooks (optional, off until configured):** `OKX_AI_BUILDER_CODE` is attached to every real order (`--aiBuilderCode`) so OKX can attribute fees to the operator; `OKX_REFERRAL_URL` is shown to users without an OKX account. When either is set the disclaimer discloses it plainly (no extra charge to users, no profit share). Both need the operator's own OKX Broker/AI Builder registration and referral link; nothing is invented. Profit-sharing / performance fees are deliberately not implemented (possible licensing issues).


## Professional risk and decision systems (2026-12-21)
- Portfolio sizing reserves estimated round-trip costs and refuses a minimum contract that exceeds the strategy's original risk budget (the confidence, liquidity and volatility scales shrink normal orders but do not by themselves block the smallest contract on a small account). All open positions share a 3% total stop-risk budget and a 3x gross exposure ceiling.
- Market intelligence checks OKX funding rate, open interest and bid/ask spread. Missing data, extreme spreads, directionally crowded funding and sharp OI contractions block new entries; rapid OI surges reduce risk. The OI change sample is process-local and needs ten minutes of data after a restart; all new entries are blocked during this warm-up.
- The Auto evidence score is a transparent weighted score (ADX trend strength 40%, 20-day momentum 35%, EMA alignment 25%, adjusted for volatility); it scales risk and is shown to the user. It is a deterministic scoring model, not a trained neural network.
- Auto classifies the BTC daily regime (uptrend, downtrend, sideways, transition, high volatility, unknown), adjusts its risk scale and can remain in cash. These are deterministic rules, not a trained neural model.
- An uncertain live order is persisted before submission with a deterministic `clOrdId`. The next ticks query that same order and adopt the matching exchange position if filled; the bot never blindly resends it.
- Live position identity/direction/size is checked against OKX; P&L is recorded from OKX settled position history. When the exchange result is unavailable or inconsistent, new entries halt until reconciliation. Existing positions remain monitored even if a user selects paper mode later.
- Panic closes bot-managed positions only, and logout is blocked while bot-managed positions remain open or unreconciled.
- Quant Pro (30 days, one-time Telegram Stars invoice) provides historical win rate, profit factor, expectancy, average wins/losses, drawdown, losing streak and per-strategy results. Core trading is not paywalled. The price is configurable via `QUANT_PRO_STARS` (default 350 XTR).


## Capital changes while running
- The allocation is a bot-side risk budget, not an OKX deposit or transfer. The user must move/deposit USDT into the OKX trading account independently.
- The single Amount control always accepts the desired **new total**, not an increment. A change from 10 to 15 USDT means entering 15.
- The setting never pauses or restarts the engine. Existing positions and pending orders are not resized; only future entries use the new total.
- In live mode, the positive difference is checked against current free USDT. If the balance cannot be verified, an increase is rejected; a reduction is allowed. The total is checked against `MIN_AMOUNT` and `MAX_AMOUNT`.
- The allocation update is transactional and rebases the existing daily-loss baseline and equity peak by the same delta. This prevents new capital from being mistaken for trading profit or from accidentally tripping/resetting drawdown protections.
- Existing positions/orders are never resized by this operation. The new amount controls future entries only. Auto still holds its configured cash reserve and leaves inactive sleeves idle.



## Telegram streaming replies
- The bot uses Bot API `sendMessageDraft` in private chats while assembling longer connection, status, positions, report and live-price responses.
- Drafts are temporary previews; each completed response is still sent with regular `sendMessage` so it remains in chat.
- Groups/channels and unavailable draft endpoints safely fall back to normal messages. Draft API errors never block a final reply.
- This is native Telegram live-reply streaming, not paid broadcasting; no Telegram Stars are used.

## Quant engine (cleaned 2026-12-23)

Pure Python, no new dependencies. The overlay may only shrink or skip a trade, or tighten a stop; the hard limits in `risk.py` are unchanged.
Switches live in `quant_policy.json` (missing or malformed file = everything off). Every switch there belongs to a module that
is present and active; parts that failed their test were deleted, not left switched off. Evidence is in RESEARCH.md.

| Active part | File |
|---|---|
| Separate paper and live ledgers (equity, daily cap, kill switch, protections) | `engine.py`, `store.py` |
| Entry protections measured against the whole budget, not one Auto sleeve | `engine.py` |
| Exchange-side trailing stop (amend in place, read back, never loosen or cancel), `trend` only, 1 ATR buffer | `okx_client.py`, `engine.py` |
| Volatility targeting | `portfolio_opt.py`, `quant.py` |
| Correlated-cluster cap (never bound in the Auto replay; binds for single-method Trend users, see RESEARCH.md) | `portfolio_opt.py`, `quant.py` |
| Order book, order flow and taker filters (block or shrink only) | `intelligence.py`, `marketdata.py`, `ws_feed.py` |
| Risk-adjusted copy-trader ranking; copy signals pass the market filter | `copytrade.py`, `engine.py` |
| Fill-quality logging (slippage in bps per live entry) | `analytics.py`, `engine.py` |

Removed after testing (details and numbers in RESEARCH.md): HMM regime scaling (`regime_hmm.py`), meta-labeller
(`meta_model.py`, `meta_model_weights.json`), hedge sleeve weighting, post-only entries (`execution.py`), delta-neutral funding
carry (`funding_arb.py`, `backtest/research_funding.py`, `backtest/funding_data.py`), range mean reversion, cross-sectional
momentum and funding reversal (`strategies/`).

## Live market feed

`ws_feed.py` reads OKX public `books5` and `trades` over WebSocket (tornado, already installed): order book imbalance,
order flow imbalance, cumulative volume delta, taker buy ratio, micro-price and spread. The live signal filters use it
while it is under 10 seconds old and fall back to REST otherwise. A snapshot per instrument is stored every 5 minutes
(kept 120 days) to build point-in-time history. Set `WS_FEED=false` to disable it.


## Patient method: what it does and what it cannot do (2026-12-24)
- Spot only (`tdMode cash`, no borrowing, no leverage). Buys with a market order sized in USDT, reads the fill (OKX takes the buy fee in the coin, so the sell quantity is the net quantity rounded down to the lot size) and places a **limit sell** at `buy x 1.012`, rounded up to the tick. The exchange executes the sale; the bot being offline does not matter.
- It never sells at a loss: the only sell call is `okx.spot_sell_limit` at the target. There is no stop, no market sell and no kill-switch sale. The equity kill switch and the daily-loss cap are skipped for this method (they would force a sale at a loss); its own brakes are the invested-share cap, lots per coin, a 6 h cooldown per coin and the 10% unrealised-loss brake.
- Because it never sells at a loss, a lot bought before a long fall can stay open for years and its money is locked meanwhile. The method text says so in plain words, including the 4.5% figure. Logout is blocked while live lots exist, and /panic only pauses new buys (it does not sell lots).
- State is JSON in `meta` (`patient:<uid>:<ledger>`), written before the fill is read so a crash cannot lose a lot. A sell cancelled by hand on OKX is placed again at the same target; if placing keeps failing 5 times the user is told.
- Paper ledger: buys at the last price with a 0.1% fee and sells at the target only if a 1H candle that opened after the buy reached it (0.08% fee).
- Available in Auto and as a standalone method; its spot-only entry, lot, and deployment rules remain unchanged.

### Risk level

A multiplier on the risk per trade (x1, x1.5, x2), chosen with the menu button for single methods and manual cards. In the Auto
modes the bot sets it: x1, or x1.5 for trend/lottery only when the BTC trend is clear, the latest 20 closed trades are net
positive, the account is within 3% of its best and no market factor warns. Portfolio, daily-loss and kill-switch caps do not scale.

## Paid plan (Telegram Stars, monthly)

`plan.py`: 350 Stars every 30 days (`QUANT_PRO_STARS`). Unlocks with real money the «bot decides», copy-trading and 4H
momentum methods and the automatic risk level, plus the analytics screen. Paper mode, the other methods and every safety
action stay free. Ids in `ADMIN_IDS` are never charged; with no `ADMIN_IDS` nothing is locked or sold
(`PAYWALL_ENABLED=false` also turns it off).
