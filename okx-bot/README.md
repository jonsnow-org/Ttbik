# OKX trading Telegram bot

A Telegram bot that links a user's OKX account with an **OAuth link + code** (no password, no API key), lets them pick an
allocation (10 / 20 / 50 / 75 / 100 USDT or a custom amount) and a **trading method**, and then trades automatically by programmed rules.
Real-money trading is **gated off by default** (`LIVE_ENABLED=false`): everyone starts in paper mode.

> Risk: this is an experimental robot. Nothing here guarantees profit and users can lose money. Only one of the researched strategies
> (daily trend) passed the fixed backtest rule, it trades rarely, and its yearly return is small.

## Methods the user can choose (`/strategy`)
| Method | Rules | Evidence (3 y OKX data, after fees) | Risk per trade |
|---|---|---|---|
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
- Live trading is off unless the operator sets `LIVE_ENABLED=true` **and** the user is in `LIVE_ALLOWLIST`.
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
- **Real mode:** the live path (leverage, market order with attached OCO, position read-back, close) was verified end to end on a real OKX account with the smallest contract. Code default is locked (`LIVE_ENABLED=false`). The owner asked for it to be open to ALL users: set `LIVE_ENABLED=true` and `LIVE_PUBLIC=true` in the server env file (restrict again with `LIVE_PUBLIC=false` + `LIVE_ALLOWLIST=<ids>`). Each user still needs a linked OKX account, an amount, a method and the live-confirm button (which states the risk of losing the money). Honest note: sub-second "instant" strategies are NOT enabled: at ~1 s execution and 0.14% round-trip cost a 1-second move (~0.002%) can never pay for itself; the bot is fast at reacting to signals, not at scalping.


## Fast mode (experimental) and public real mode
- **Fast** (`strategies/fast.py`, 15-minute breakout on high volume, stop 2 ATR, target 4 ATR, 6 h time stop, 1 position, 0.5% risk): built because the owner asked for a fast real-money mode. **Backtest (60 days, 6 instruments, 0.14% round-trip cost, 128 combinations): none reached PF 1.3 in 2 of 3 windows; the shipped setting has PF about 0.83-0.91 in all three windows, i.e. it loses after costs.** Therefore real money is restricted to `ADMIN_IDS` (the owner testing with their own funds); every other user runs it as paper. It has its own, tighter protection profile (3 stops in 3 h pause 3 h, 30-minute cooldown, 8 entries/24 h).
- **Public real mode:** `LIVE_ENABLED=true` + `LIVE_PUBLIC=true` opens live trading to every user who accepted the disclaimer (code default stays locked). The live-confirm screen states plainly that the money can be lost.
