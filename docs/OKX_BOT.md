# OKX trading bot (okx-bot) — how it is deployed / كيف يُنشر

Telegram bot where a user links their OKX account with an OAuth **link + code** (no password, no API key), picks an amount
(10/20/50/75/100 or custom) and a trading method, and the engine trades by programmed rules. Everything is **button menus** (no typed commands).
**Complete bot (onboarding, methods, Auto mode, paper and gated live engine, risk gates); real-money trading is OFF (`LIVE_ENABLED=false`).**
Nothing here promises profit. Methods are chosen by a walk-forward backtest with pessimistic fills and costs: see `okx-bot/RESEARCH.md`.

## What the bot does
- Main menu (persistent bottom keyboard, no inline buttons, plus live prices and a daily 18:00 UTC summary): link account, amount, method, mode, start/pause, status, positions, report, "why" (Auto), close-all (confirmed), language, disclaimer, log out (confirmed). Slash commands remain only as shortcuts; `/start` and `/menu` open the menu.
- Methods: **Pro** (4H momentum with ATR trailing stop on 10 liquid perps, long and short, only with the BTC daily regime; profitable in each year 2022-2026 in the backtest, max drawdown 20%), **Trend** (daily Donchian 55/20 on BTC/ETH/SOL), **Meme breakout** (weak evidence, 0.5% risk), **Auto** (`regime.py`: Trend when BTC ADX14 >= 25 or a trend signal exists; Meme breakout only with a signal and BTC above its daily EMA50; else cash; the "why" button explains).
- `engine.py`: `tick()` manages positions, applies 5% daily-loss cap and 15% drawdown kill switch, opens sized positions. Paper mode simulates fills (0.14% cost like the backtests). Live mode (allowlisted users only) always sends an exchange-side stop loss, never touches an instrument the user already holds, and checks the margin first.
- `bot.py` runs the engine loop every 60 s. `python tick.py` is the one-shot variant for hosts that sleep.
- 79 unit tests (strategies, regime, sizing, engine with a fake exchange, Telegram handlers/menu).

## Hosting: Oracle = primary, InstaBox = cold standby
- Code: `okx-bot/` (vendored from Brnardtsho/grokyyy `tgbot/`). Deploy: `deploy/okx-bot/docker-compose.yml` (its OWN compose project `okxbot`, never `ttbik`) and `deploy/okx-bot/deploy.sh`.
- **Oracle (primary):** its own systemd timer (`okxbot-deploy.timer`, installed once by `deploy/okx-bot/install-timer.sh`) runs `deploy.sh` every 5 min. `deploy/oracle/**` is hands-off and is NOT edited.
- **InstaBox (standby):** `deploy/instabox/updater.sh` has a 2-line hook that also calls `deploy.sh`; it is inert unless the machine has its own `/var/lib/ttbik/okxbot.env`.
- **Never both at once** (one Telegram token = one poller, otherwise HTTP 409).

## Switches (all must be true, otherwise the bot stays inert)
1. `deploy/okx-bot/ENABLED` exists in the repository (not added by this PR: merging changes nothing at runtime).
2. `/var/lib/ttbik/okxbot.env` exists on that machine, mode 600: `TELEGRAM_BOT_TOKEN=` (a NEW bot from @BotFather), `ADMIN_IDS=`, `LIVE_ENABLED=false`.
3. At least 3 GB free disk.

**Real-money switch:** `deploy/okx-bot/LIVE_ON` in the repository sets `LIVE_ENABLED=true` and `LIVE_ALL_USERS=true` in the container
(deploy.sh passes it through compose, overriding the env file). Without that file live trading is always off. With it, any user can trade live
only after linking their own OKX account, setting an amount and confirming live mode themselves; every order still carries an exchange-side stop
loss and passes `risk.py`. Delete the file to turn live trading off for everyone (the next deploy, within ~5 minutes, restarts the bot with it off).
Status: `/var/lib/ttbik/okxbot_status`; log: `/var/lib/ttbik/okxbot.log`. A failed build keeps the old container and is retried at most every 6 hours per version.

## Safety
- Isolated container (own network/volume, `cap_drop: ALL`, 384 MB, 0.5 CPU); it has none of the site's secrets.
- Command allowlist in the code: no withdraw/transfer path (tested). Every order needs an exchange-side stop loss (`risk.py`).
- OKX's OAuth token currently also carries `live:asset_transfer` and the login tool cannot request fewer scopes: treat the host as holding sensitive tokens.

## بالعربية (مختصر)
بوت تلجرام بأزرار قائمة (بلا أوامر مكتوبة) يربط حساب OKX برابط ورمز، والمستخدم يختار المبلغ والطريقة (الاحترافي بزخم 4 ساعات، الاتجاه، اختراق الميم، التلقائي). نتائج الاختبار التاريخي في `okx-bot/RESEARCH.md`. التداول الحقيقي مقفل. أوراكل هو الأساسي (مؤقّت systemd مستقل يثبّته `install-timer.sh` مرة واحدة)، وInstaBox احتياط بارد، ولا يعملان معاً. لا يعمل شيء إلا بوجود `deploy/okx-bot/ENABLED` وملف الأسرار `/var/lib/ttbik/okxbot.env`.

- **Signal cards** (like a signal-feed bot): the bot pushes strong indicator-consensus cards (gold, silver, oil, US stock perps, HYPE, majors, memes) with Long/Short/Next buttons; a tap opens a stop-protected trade (paper by default, live gated, 1% risk, price-drift check). Alerts are capped (1 per 3 h, 5 per day) and can be switched off. See `okx-bot/signals_feed.py`.

- **Entry protections** (`okx-bot/protections.py`, Freqtrade-style): 2 stop-outs in 12h pause 12h; realized loss > 8% of the amount in 48h pauses 24h; 24h same-instrument cooldown; instruments with 3+ trades and a net weekly loss locked 48h; max 6 entries per 24h. They block new entries only.

## Visibility, speed and real mode (latest)
- **Status dashboard** ("📊 Status"): running/paused, paper/live (and "live locked"), method, amount, OKX link, **engine heartbeat** (green with age and duration of the last scan; red when silent for 3 intervals), open positions and P&L, active protections, alerts, last Auto decision, OKX balance. "Start trading" replies with the settings and what happens next; "📋 Activity" lists the last 10 events.
- **Speed measured against live OKX:** cold signal scan 0.7 s (was 6.7 s, now concurrent), card scan 0.6 s, cached 2 ms; OKX CLI: market order with exchange-side stop + take profit 0.9 s, close 0.9 s. `ENGINE_INTERVAL` (env, default 20 s) is the engine tick.
- **Real mode:** the live path was verified on a real OKX account with the smallest contract (leverage, market order with attached OCO, position read-back, close). **New users start in paper; real mode is now open to everyone by default** (`LIVE_ENABLED=true`, `LIVE_ALL_USERS=true` are the code defaults). Each user must accept the disclaimer, link their own OKX, set an amount and method, and tap the live-confirm button. Kill switch: `LIVE_ENABLED=false` in `/var/lib/ttbik/okxbot.env` forces everyone to paper; restrict with `LIVE_ALL_USERS=false` + `LIVE_ALLOWLIST=<ids>` (`ADMIN_IDS` always allowed).
- Sub-second "instant" strategies are intentionally NOT enabled: at ~1 s execution and a 0.14% round-trip cost, a 1-second move (~0.002%) cannot pay for itself.

## Methods, Auto portfolio, copy trading, monetisation
- The experimental **Fast** method was removed (it lost money in every test). Methods: **Pro 4H momentum** (from the merged Pro-method work), Trend, Meme breakout, **Copy traders**, **Auto**.
- **Auto splits the amount into sleeves** (`regime.allocate`): Trend up to 45%, Copy traders up to 30%, Meme breakout up to 15%, at least 20% cash, none above 50%; each trade is sized on its sleeve's share; "Why this decision?" shows the split.
- **Copy traders** (`copytrade.py`, OKX public copy-trading API, no credentials): follows lead traders whose public history it checks itself (>= 15 trades, positive net mean after 0.24% cost, best 15, rebuilt every 6 h). Mirrors new positions with the bot's own sizing and a fixed 8% exchange-side stop; closes when the lead closes (never on a failed lookup) or after 5 days. Evidence: walk-forward on 90 days, PF 1.56 with the 8% stop (1.82 / 1.29 by half) vs 1.02 for random traders; with 2-3% stops the edge disappears. Not proven; borderline in the second half. Closed bots (Grok, Mira) cannot be copied: they publish nothing.
- **Short-grid sleeve (Auto only):** OKX native contract grid, direction short, only in a confirmed downtrend (close < EMA50, ADX14 >= 20) on BTC/ETH/SOL, 2x, stop 3% above the range, closed after 7 days, max loss 3% of the user's amount, at most 15% of the amount, min margin 10 USDT. Evidence is regime-limited (bear-market window). First live creation should be watched. Panic/logout/kill switch stop the grid bots.
- **Monetisation hooks (optional):** `OKX_AI_BUILDER_CODE` (attached to every real order via `--aiBuilderCode`) and `OKX_REFERRAL_URL` (shown to users without an OKX account) in `/var/lib/ttbik/okxbot.env`. When set, the disclaimer discloses it. They need the operator's own OKX Broker/AI Builder registration and referral link. No profit sharing.
