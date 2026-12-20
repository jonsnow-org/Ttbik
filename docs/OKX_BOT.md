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
- 54 unit tests (strategies, regime, sizing, engine with a fake exchange, Telegram handlers/menu).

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
