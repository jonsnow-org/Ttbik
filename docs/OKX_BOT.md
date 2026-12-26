# OKX trading bot (okx-bot) — how it is deployed / كيف يُنشر

Telegram bot where a user links their OKX account with an OAuth **link + code** (no password, no API key), picks an amount
(10/20/50/75/100 or custom) and a trading method, and the engine trades by programmed rules. Everything is **button menus** (no typed commands).
**Complete bot (onboarding, methods, Auto mode, paper and live engine, portfolio risk gates); new users start in paper mode. Live trading is available to all users when the operator's `LIVE_ON` switch is present, and each user must separately link their own OKX account, choose an allocation and explicitly confirm live mode.**
Nothing here promises profit. Methods are chosen by a walk-forward backtest with pessimistic fills and costs: see `okx-bot/RESEARCH.md`.

## What the bot does
- Main menu (persistent bottom keyboard, no inline buttons, plus live prices and a daily 18:00 UTC summary): link account, amount, method, mode, start/pause, status, positions, report, "why" (Auto), signal alerts, bot-managed panic close, Quant Pro analytics/plans, payment support, language, disclaimer, log out (confirmed). Slash commands remain only as shortcuts; `/start` and `/menu` open the menu.
- Methods: **Pro** (4H momentum with ATR trailing stop on 10 liquid perps, long and short, filtered by BTC daily regime), **Trend** (daily Donchian 55/20 on BTC/ETH/SOL), **Meme breakout** (weak evidence, 0.5% risk), **Copy traders** (public history), and **Auto** (market-regime allocation across Trend/Copy/Meme and bearish-only Short Grid; may stay in cash).
- `engine.py`: `tick()` manages positions, applies 5% daily-loss cap, 15% peak drawdown kill switch, 3% aggregate open-stop-risk budget and 3x gross-exposure cap, then opens sized positions. Paper mode simulates fills. Live orders carry an exchange-side stop loss, use deterministic client order IDs, and reconcile the exchange's actual position and realized history. Unknown orders or missing settlement halt new entries rather than guessing.
- `bot.py` runs the engine loop every 20 s by default (`ENGINE_INTERVAL` is configurable). `python tick.py` is the one-shot variant for hosts that sleep.
- Unit tests cover strategies, regimes, market intelligence, sizing, live order reconciliation with a fake exchange, Telegram handlers and Stars-store idempotency. The current branch's full CI and research workflow must pass before merge.

## Hosting: Oracle = primary, InstaBox = cold standby
- Code: `okx-bot/` (vendored from Brnardtsho/grokyyy `tgbot/`). Deploy: `deploy/okx-bot/docker-compose.yml` (its OWN compose project `okxbot`, never `ttbik`) and `deploy/okx-bot/deploy.sh`.
- **Oracle (primary):** its own systemd timer (`okxbot-deploy.timer`, installed once by `deploy/okx-bot/install-timer.sh`) runs `deploy.sh` every 5 min. `deploy/oracle/**` is hands-off and is NOT edited.
- **InstaBox (standby):** `deploy/instabox/updater.sh` has a 2-line hook that also calls `deploy.sh`; it is inert unless the machine has its own `/var/lib/ttbik/okxbot.env`.
- **Never both at once** (one Telegram token = one poller, otherwise HTTP 409).

## Switches (all must be true, otherwise the bot stays inert)
1. `deploy/okx-bot/ENABLED` exists in the repository (it is already present on the current branch).
2. `/var/lib/ttbik/okxbot.env` exists on that machine, mode 600: `TELEGRAM_BOT_TOKEN=` (a dedicated bot from @BotFather), `ADMIN_IDS=`. The deploy-time `LIVE_ON` repository switch deliberately controls live availability for all users and overrides the env-file live flags.
3. At least 3 GB free disk.

**Real-money switch:** `deploy/okx-bot/LIVE_ON` in the repository sets `LIVE_ENABLED=true` and `LIVE_ALL_USERS=true` in the container
(deploy.sh passes it through compose, overriding the env file). The current production design intentionally makes live mode available to all users while this switch exists. No user is moved to live automatically: each user must use their own OAuth link-and-code authorization, set an amount and explicitly confirm live mode. Each new order is stop-protected and subject to per-trade and portfolio risk checks. Removing the file makes live unavailable after the next deployment run (timer interval about five minutes).
Status: `/var/lib/ttbik/okxbot_status`; log: `/var/lib/ttbik/okxbot.log`. A failed build keeps the old container and is retried at most every 6 hours per version.

## Safety
- Isolated container (own network/volume, `cap_drop: ALL`, 384 MB, 0.5 CPU); it has none of the site's secrets.
- Command allowlist in the code: no withdraw/transfer path (tested). Every order needs an exchange-side stop loss (`risk.py`).
- OKX's OAuth token currently also carries `live:asset_transfer` and the login tool cannot request fewer scopes: treat the host as holding sensitive tokens.

## بالعربية (مختصر)
بوت تلجرام يربط كل مستخدم بحسابه عبر رابط ورمز OAuth الرسميين كما في التصميم الحالي. يبدأ المستخدم الجديد بالوضع التجريبي؛ التداول الحقيقي متاح لجميع المستخدمين ما دام مفتاح `LIVE_ON` موجوداً، ولا يعمل لحساب المستخدم إلا بعد ربطه وتحديد المبلغ واختيار الوضع الحقيقي وتأكيده صراحة. أوراكل هو الأساسي (مؤقّت systemd مستقل يثبّته `install-timer.sh` مرة واحدة)، وInstaBox احتياط بارد، ولا يعملان معاً. لا يعمل شيء إلا بوجود `deploy/okx-bot/ENABLED` وملف الأسرار `/var/lib/ttbik/okxbot.env`.

- **Signal cards** are opt-in (new users receive none by default). The bot pushes strong indicator-consensus cards (gold, silver, oil, US stock perps, HYPE, majors, memes) with Long/Short/Next buttons; a tap opens a stop-protected trade (paper by default; live follows the user's explicitly confirmed mode, 1% risk, price-drift check). Alerts are capped (1 per 3 h, 5 per day) and can be switched off. See `okx-bot/signals_feed.py`.

- **Entry protections** (`okx-bot/protections.py`, Freqtrade-style): 2 stop-outs in 12h pause 12h; realized loss > 8% of the amount in 48h pauses 24h; 24h same-instrument cooldown; instruments with 3+ trades and a net weekly loss locked 48h; max 6 entries per 24h. They block new entries only.

## Visibility, speed and real mode (latest)
- **Status dashboard** ("📊 Status"): running/paused, paper/live (and "live locked"), method, amount, OKX link, **engine heartbeat** (green with age and duration of the last scan; red when silent for 3 intervals), open positions and P&L, active protections, alerts, last Auto decision, OKX balance. "Start trading" replies with the settings and what happens next; "📋 Activity" lists the last 10 events.
- **Speed measured against live OKX:** cold signal scan 0.7 s (was 6.7 s, now concurrent), card scan 0.6 s, cached 2 ms; OKX CLI: market order with exchange-side stop + take profit 0.9 s, close 0.9 s. `ENGINE_INTERVAL` (env, default 20 s) is the engine tick.
- **Real mode:** the existing global availability is preserved: users who link their own OKX account with OAuth, select their allocation and explicitly confirm can opt into live while `LIVE_ON` is present. New users start in paper. The bot manages existing live positions based on their persisted live mode even if the user later changes the menu to paper. Kill switch: `LIVE_ENABLED=false` in `/var/lib/ttbik/okxbot.env` forces everyone to paper; restrict with `LIVE_ALL_USERS=false` + `LIVE_ALLOWLIST=<ids>` (`ADMIN_IDS` always allowed).
- Sub-second "instant" strategies are intentionally NOT enabled: at ~1 s execution and a 0.14% round-trip cost, a 1-second move (~0.002%) cannot pay for itself.

## Professional risk, execution and analytics
- `risk.py` sizes entries including a round-trip fee/slippage reserve, limits total managed stop risk to 3% of the allocation and gross exposure to 3x. An exchange minimum contract is rejected if it exceeds the selected strategy's risk budget.
- `regime.py` classifies BTC daily context as uptrend, downtrend, sideways, transition, high volatility or unknown. Auto uses a transparent weighted evidence score (ADX 40%, momentum 35%, EMA alignment 25%, adjusted for volatility) to scale risk or hold cash; unknown context blocks new entries. This is a deterministic quantitative score, not a trained neural network. Funding crowding, top-of-book spread and rapid open-interest contraction are checked before a signal is accepted. Open-interest change samples are process-local and need ten minutes to rebuild after a restart; entries are blocked during the warm-up.
- Live market orders use a deterministic `clOrdId`; pending order identity is persisted before submission and recovered without blind resubmission. Exchange position IDs, direction and contract size are reconciled against the local ledger.
- Live P&L is booked from OKX settled position history when available. If order status, settlement or position identity is uncertain, new entries halt until reconciliation. Existing live positions continue to be managed even if the user's menu mode changes.
- Panic closes only bot-managed positions; it does not sweep manual positions. Logout is blocked while the bot has open or unreconciled positions.
- Quant Pro is an optional, one-time 30-day Telegram Stars subscription. It exposes historical win rate, profit factor, expectancy, average wins/losses, realized drawdown, losing streaks and strategy breakdown. Core trading remains usable without a subscription.

- **Standalone strategy governance:** direct selection now uses the same eligibility rules as Auto. Pro 4H cannot open manually unless the full historical + forward-paper promotion gate passes (the 5% probation sleeve is Auto-only); Short Grid requires a confirmed BTC downtrend; Meme breakout requires uptrend/transition with BTC above EMA50; Patient buying requires uptrend/sideways and confidence >=35. Existing positions continue to be managed while new entries are blocked.
- **Unified Auto equity:** account equity, daily-loss baseline and drawdown kill switch include the matching Paper/Live Patient spot journal (realized sales and marked open lots), so spot losses are no longer omitted from Auto's account-level risk view.
- **Standalone Patient loss brakes:** Patient now uses the same 5% daily-loss and 15% peak-drawdown account limits. The daily cap stops new spot purchases; at the 15% peak drawdown the bot closes any managed perpetual positions, pauses new entries, and preserves Patient spot lots and their profit-limit sell orders. No Patient lot is market-sold at a loss.
- **Owner-only loss diagnostics:** `/losses` is available to `ADMIN_IDS` without a Quant Pro subscription. It keeps Live and Paper separate, attributes realized P&L by strategy/instrument/side/exit reason/month, shows open-position mark-to-market and Patient lots, reports learning/governor state, and displays measured top-of-book-to-fill slippage only after the 20-fill evidence threshold.


- **Telegram Stars payments:** optional 30-day, non-recurring Quant Pro analytics subscription. Successful payments are recorded by unique charge ID; `/paysupport` forwards requests to configured admins; admin-only `/refund` uses Telegram's Stars refund API and expires the matching entitlement. Core trading remains available without subscription.

## Methods, Auto portfolio, copy trading, monetisation
- The experimental **Fast** method was removed (it lost money in every test). Methods: **Pro 4H momentum**, Trend, Meme breakout, Copy traders, Auto (with bearish-only Short Grid inside Auto).
- **Auto splits the amount into sleeves** (`regime.allocate`): Trend up to 45%, Copy traders up to 30%, Meme breakout up to 15%, at least 20% cash, none above 50%; each trade is sized on its sleeve's share; "Why this decision?" shows the split.
- **Copy traders** (`copytrade.py`, OKX public copy-trading API, no credentials): follows lead traders whose public history it checks itself (>= 15 trades, positive net mean after 0.24% cost, best 15, rebuilt every 6 h). Mirrors new positions with the bot's own sizing and a fixed 8% exchange-side stop; closes when the lead closes (never on a failed lookup) or after 5 days. Evidence: walk-forward on 90 days, PF 1.56 with the 8% stop (1.82 / 1.29 by half) vs 1.02 for random traders; with 2-3% stops the edge disappears. Not proven; borderline in the second half. Closed bots (Grok, Mira) cannot be copied: they publish nothing.
- **Short-grid sleeve (Auto only):** OKX native contract grid, direction short, only in a confirmed downtrend (close < EMA50, ADX14 >= 20) on BTC/ETH/SOL, 2x, stop 3% above the range, closed after 7 days. It is sized within the sleeve and aggregate portfolio-risk budget. Paper mode may use a fallback margin floor; live creation requires OKX's exact current minimum-investment quote plus 10% headroom and is refused when that quote is unavailable. Evidence is regime-limited (bear-market window). First live creation should be supervised. Panic/logout/kill switch stop the grid bots.
- **Monetisation hooks (optional):** `OKX_AI_BUILDER_CODE` (attached to every real order via `--aiBuilderCode`) and `OKX_REFERRAL_URL` (shown to users without an OKX account) in `/var/lib/ttbik/okxbot.env`. When set, the disclaimer discloses it. They need the operator's own OKX Broker/AI Builder registration and referral link. No profit sharing.


## تحديث هندسي 2026-12-21
التغييرات الحالية تضيف حدود مخاطرة مجمعة للمحفظة، وتحليلاً لحالة السوق والتمويل والفائدة المفتوحة والسبريد، ومعرف أمر ثابتاً لاستعادة الطلبات غير المؤكدة، ومصالحة أرباح الصفقات الحقيقية من سجل التسوية لدى OKX. زر الطوارئ يخص صفقات البوت فقط، وتسجيل الخروج ينتظر إغلاق أو تسوية مراكز البوت. تمت إضافة Quant Pro للتحليلات التاريخية المدفوعة عبر Telegram Stars. هذه الأنظمة لا تضمن الربح، ويجب انتظار اجتياز اختبارات الفرع ومراجعة نتائج البحث الجديدة قبل دمجه أو نشره.
