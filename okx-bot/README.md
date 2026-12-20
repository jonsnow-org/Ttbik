# OKX trading Telegram bot

A Telegram bot that links a user's OKX account with an **OAuth link + code** (no password, no API key), lets them pick an
allocation (10 / 20 / 50 / 75 / 100 USDT or a custom amount) and a **trading method**, and then trades automatically by programmed rules.
Real-money trading is **gated off by default** (`LIVE_ENABLED=false`): everyone starts in paper mode.

> Risk: this is an experimental robot. Nothing here guarantees profit and users can lose money. How the methods were chosen, with every
> backtest number and its limits: [RESEARCH.md](RESEARCH.md).

## Methods the user can choose (`/strategy`)
| Method | Rules | Evidence (3 y OKX data, after fees) | Risk per trade |
|---|---|---|---|
| 🧠 **Pro** (`strategies/momentum.py`, `momentum4h`) | 4H momentum (30/90 bars agree + EMA100 + ADX>=20), long and short on 10 liquid perps, only with the BTC daily regime (EMA100), 2.5xATR stop then 2.5xATR trailing stop | passed the walk-forward rule: profitable in each year 2022-2026, PF 1.38, max DD 20% (RESEARCH.md) | 0.75%, leverage <= 3x |
| 📈 **Trend** (`strategies/trend.py`) | daily Donchian 55/20 on BTC, ETH, SOL; stop 2xATR; exit on 20-day channel | the only one that passed (BTC, ETH); 3-7 trades per window | 1.5%, leverage <= 3x |
| 🎰 **Meme breakout** (`strategies/lottery.py`) | 20-day closing high on 2x volume, 11 liquid meme perps, stop 8%, exit below EMA10 | weak: ~30% win rate, median trade loses, lost money in 2026, survivor-biased list | 0.5%, leverage <= 2x |
| 🤖 **Auto** (`regime.py`) | enables Trend when BTC ADX14 >= 25 or a trend signal exists; enables Meme breakout only with a signal and BTC above its daily EMA50; otherwise stays in cash | rules are simple and public (not a trained model); `/why` explains each decision | as the chosen method |

## Engine (`engine.py`)
`engine.tick()` evaluates every active user once (bounded parallelism). For each user: (1) manage open positions (paper: simulate stop/take-profit on
closed hourly candles; live: reconcile with the exchange, apply channel exits), (2) risk gates (daily loss cap 5%, kill switch at 15% drawdown: close all and pause),
(3) look for fresh signals (only within 18 h of the daily close, once per bar and instrument) and open positions sized by `risk.size_trade`.
A live order always carries an exchange-side stop loss, never touches an instrument where the user already has a position, and is skipped if the available balance
cannot cover the margin. Paper trades use the same 0.14% round-trip cost as the backtests.
Hosts that stay awake: `bot.py` runs the engine in a background loop (every 60 s). Hosts that sleep: run `python tick.py` from a scheduler.

## Menu (no typed commands)
The whole UI is a persistent bottom keyboard (reply keyboard, like the other bots of this project), not inline buttons in the chat: link account, amount (10/20/50/75/100 or other), method, mode, start/pause, live prices (auto-refreshing message), status, positions, report, why (Auto), close-all and log-out (both ask to confirm), language, disclaimer. Every answer re-sends the keyboard; free text opens the menu; live confirmation is a button. The bot generates and executes its own signals every minute (engine loop) and sends a daily summary after 18:00 UTC.

## Commands (shortcuts only)
`/start` disclaimer + consent · `/connect` OKX link + code · `/amount` · `/strategy` · `/mode` (paper default; live is gated) · `/resume` `/pause` ·
`/status` · `/positions` · `/report` · `/why` (Auto reasoning) · `/panic` (stop + close all) · `/logout` (revoke + delete data) · `/lang` · `/disclaimer`.

## Command details
| Command | What it does |
|---|---|
| `/start` | shows the disclaimer; the user must accept before anything else works |
| `/connect` | starts the OKX OAuth device flow: bot replies with a link and a code, then confirms when approved |
| `/amount` | buttons 10/20/50/75/100 or "other" (typed amount, validated against min/max and the real balance) |
| `/mode` | paper (default) or live; live needs `LIVE_ENABLED=true`, the user in the allowlist, a connected account, an amount and typing `LIVE` |
| `/status` | link, mode, amount, trading state, and (read-only) balance and open positions |
| `/pause` `/resume` | stop / allow new positions |
| `/panic` | pause, switch to paper and close every open position (cancels attached TP/SL) |
| `/logout` | revokes the bot's access and deletes that user's data directory |
| `/disclaimer` `/lang` | disclaimer text, Arabic / English |

## How login works (verified)
`okx-auth login --site global --manual` registers an OAuth client and prints `{userCode, verificationUri, expiresIn}`;
the user opens the link on okx.com and types the code; `okx-auth status` flips from `pending` to `logged_in`.
Every Telegram user gets their own `HOME` (`DATA_DIR/users/<id>`), so each user has a separate OAuth client and
tokens; the bot never sees a password. The `okx` CLI is then run with that user's `HOME`.

## Security rules enforced in code
- Command allowlist (`okx_client.run_okx`): only balance/positions/ticker/candles and swap place/close/cancel/orders.
  There is no code path for withdrawals or transfers (tested).
- New users start in **paper** mode. Real mode is open to everyone by default (`LIVE_ENABLED=true`, `LIVE_ALL_USERS=true`) but each user must accept the disclaimer, link their own OKX account and press the live-confirm button. `LIVE_ENABLED=false` is the operator kill switch (forces everyone to paper); `LIVE_ALL_USERS=false` + `LIVE_ALLOWLIST=<ids>` restricts it.
  On Oracle both come from the repository file `deploy/okx-bot/LIVE_ON` (the code default is now open to all users; delete that file or set `LIVE_ENABLED=false` to force paper).
- `risk.py`: max loss per trade 1.5% of the allocation, daily loss cap 5%, kill switch at 15% drawdown, leverage <= 3x,
  an exchange-side stop loss is mandatory for every order, instrument allowlist, max 3 open positions.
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
- **Phase 2:** strategy interface + backtest harness (reuse `../tools`), paper engine, risk manager wired to every order,
  server-side OCO on every entry, daily report.
- **Phase 3:** forward paper test for 2-4 weeks. A strategy is only enabled if it passes the fixed rule
  (profit factor >= 1.3 in at least 2 of 3 windows after fees, drawdown <= 25%) **and** the paper test.
- **Phase 4:** live with a tiny cap for the operator only, then decide about wider access (needs legal review: running
  automated trading for other people's accounts may be a regulated activity in some countries).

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
- **"📊 Status" is a dashboard**: running/paused, mode (paper/live, and whether live is locked), method, amount, OKX link, **engine heartbeat** (green with the age of the last scan and its duration, red if silent for 3 intervals), open positions with unrealized P&L, realized P&L today, active protections, alerts, last Auto decision and the OKX balance. Pressing "Start trading" now replies with the settings and what happens next. "📋 Activity" lists the last 10 events in plain language.
- **Speed (measured on the Linux dev host against live OKX):** a full cold signal scan of the 14 strategy instruments takes ~0.7 s (was 6.7 s sequential; now concurrent), the 15-instrument card scan ~0.6 s, a cached scan 2 ms. OKX CLI calls: login check 0.9 s, balance 1.3 s, set leverage 0.9 s, **market order with exchange-side stop + take profit 0.9 s**, close 0.9 s (each CLI call spawns a process). `ENGINE_INTERVAL` (default 20 s) is the engine tick, so a daily-bar signal is acted on within ~20 s + ~1 s of the scan.
- **Real mode:** the live path (leverage, market order with attached OCO, position read-back, close) was verified end to end on a real OKX account with the smallest contract. Code default is now open to all users (`LIVE_ENABLED=true`, `LIVE_ALL_USERS=true`); restrict with `LIVE_ALL_USERS=false` + `LIVE_ALLOWLIST=<ids>` or kill it with `LIVE_ENABLED=false`. Each user still needs a linked OKX account, an amount, a method and the live-confirm button (which states the risk of losing the money). Honest note: sub-second "instant" strategies are NOT enabled: at ~1 s execution and 0.14% round-trip cost a 1-second move (~0.002%) can never pay for itself; the bot is fast at reacting to signals, not at scalping.


## Methods, Auto portfolio and copy trading
- **Methods the user can pick:** Trend (Donchian), Meme breakout, **Copy traders**, and **Auto**. The experimental "Fast" method was **removed** (it lost money in every test).
- **Auto = portfolio manager (`regime.py`).** It splits the user's amount into sleeves and sizes every trade on the sleeve's own share: Trend up to 45% (BTC ADX>=25 or a trend signal), Copy traders up to 30% (a vetted lead trader opened something new), Meme breakout up to 15% (signal and BTC above EMA50). At least 20% always stays cash, no sleeve exceeds 50%, a sleeve with no opportunity stays cash, and the split plus its reason is stored and shown by "Why this decision?". Per-trade risk is 1.5% of the sleeve's share (meme 0.5%).
- **Copy traders (`copytrade.py`).** Uses OKX's *public* copy-trading API (no credentials): `public-lead-traders`, `public-subpositions-history`, `public-current-subpositions`. Every 6 h it rebuilds the followed list: >= 15 closed trades in the public history and a positive mean price return per trade after 0.24% round-trip cost, best 15 by that mean. When a followed trader opens a position (< 15 min old) on an allowed instrument, the bot opens its own position with its own sizing and a fixed **8% exchange-side stop**, and closes it when the lead closes theirs (never on a failed lookup) or after 5 days.
  - **Evidence (90 days of public histories, walk-forward: traders selected on the first half, tested on the second, price paths from OKX candles):** with the 8% stop the followed set had PF 1.56 over 589 trades (1.82 / 1.29 in the two halves) versus PF 1.02 for 15 random traders; with a 2-3% stop it vanished (PF about 0.96). The followed traders' own wins mostly come from holding through large drawdowns (averaging down), so a tight stop destroys the edge and the wide stop is mandatory. Sample is small, the last half is below the 1.3 bar used elsewhere, and survivor bias applies (lead lists only contain traders who have not blown up). It is a hypothesis with some support, not a proven method.
  - **Cannot copy closed bots** (Grok, Mira, etc.): they publish neither trades nor logic. Only OKX lead traders are public.
- **OKX built-in bots (Grid, DCA/Martingale, Recurring, Smart Portfolio) are NOT used, by test.** Grid was backtested (spot grid on BTC/ETH/SOL 1H, about 19 months, 0.08% fee per fill, 2% stop, 14-day cap): unfiltered it loses (PF 0.26-0.40, about -2.5% per episode). Entering only in a sideways regime (daily ADX14 < 20) gave 33 episodes with PF 1.76 and +0.9% mean per ~13-day episode, but the first half was negative (-0.13%), ETH was negative, the worst episode lost 9.2%, and with ADX < 25 PF fell to 1.09. That is about 0.07%/day on the grid's capital, too small and too unstable to justify the extra real-money failure modes (leftover bots, stuck orders). DCA/Martingale is averaging-down (the risk profile behind the lead traders' high win rates) and Recurring Buy is long-term accumulation, so neither fits a risk-capped bot. Revisit if a larger sample changes the picture. **Wider sweep (24 pre-listed variants: neutral / long / short contract-style grids, 2 widths, 2 cell sizes, 7 or 21 days, BTC/ETH/SOL/gold, same 19 months):** every long grid lost (PF 0.27-0.51 in all thirds); neutral grids were inconsistent (first third PF 0.2-0.4); only the SHORT grid in a confirmed downtrend (daily close < EMA50 and ADX14 >= 20, width 2.5 ATR, cell 0.8%, 7 days, 3% stop) passed the PF >= 1.3-in-every-third rule (167 episodes, +0.57% per 7-day episode on notional, PF 1.84; BTC 2.19, ETH 1.57, SOL 2.37, gold 1.10). **Caveat: that window was a bear market (BTC -55%, ETH -39%, SOL -65%) and gold, which did not fall, shows no edge, so this is most likely a disguised short-trend bet, unproven in rising markets; episodes across BTC/ETH/SOL are correlated, and it is the best of 24 variants.** Integrated only as the Auto short-grid sleeve below.
- **Short-grid sleeve (Auto only, `gridbot.py`, `strategies/grid.py`):** the one grid variant that passed, built on OKX's native contract grid (`okx bot grid create --algoOrdType contract_grid --direction short`). Allowed only in a confirmed downtrend (daily close < EMA50 and ADX14 >= 20) on BTC/ETH/SOL; range from 0.8w below to 1.2w above the price (w = 2.5 x daily ATR%, clamped 4-15%), ~0.8% cells, 2x leverage, exchange-side stop 3% above the range top, closed after 7 days. Sized so that hitting the stop loses at most **3% of the user's whole amount** (`risk.MAX_GRID_LOSS_PCT`), margin at least 10 USDT (smaller shares are skipped with a message), at most 15% of the amount in Auto. Paper mode replays the grid on hourly candles (the simulator matches the backtest to 1e-18); live mode follows the real bot's state and PnL (never closes on a failed lookup); panic, logout and the kill switch stop the grid bots first. The commands are allowlisted (`bot grid create|details|stop|orders` only; no DCA, no transfers). **Not live-verified yet:** the first real creation (minimum margin, field names of `details`) must be watched; the evidence is regime-limited as stated above.
- **Monetisation hooks (optional, off until configured):** `OKX_AI_BUILDER_CODE` is attached to every real order (`--aiBuilderCode`) so OKX can attribute fees to the operator; `OKX_REFERRAL_URL` is shown to users without an OKX account. When either is set the disclaimer discloses it plainly (no extra charge to users, no profit share). Both need the operator's own OKX Broker/AI Builder registration and referral link; nothing is invented. Profit-sharing / performance fees are deliberately not implemented (possible licensing issues).
