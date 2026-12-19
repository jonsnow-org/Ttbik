# OKX trading bot (okx-bot) — how it is deployed / كيف يُنشر

Telegram bot where a user links their OKX account with an OAuth link + code (no password, no API key), picks an amount
(10/20/50/75/100 or custom) and the bot trades by programmed rules. **Phase 1 has no trading engine; real-money trading is OFF
(`LIVE_ENABLED=false`).** Nothing here promises profit: none of the researched strategies has shown a stable edge yet.

## Where things are
- Code: `okx-bot/` (vendored from Brnardtsho/grokyyy `tgbot/`; unit tests in `okx-bot/tests`).
- Deploy: `deploy/okx-bot/docker-compose.yml` (its OWN compose project `okxbot`, never the `ttbik` project) and `deploy/okx-bot/deploy.sh`.
- Trigger: `deploy/instabox/updater.sh` calls `deploy/okx-bot/deploy.sh` on every cycle (a 2-line hook). It runs on **InstaBox only** — two machines
  polling one Telegram token would fight (HTTP 409). Oracle's updater is not touched (`deploy/oracle/**` is hands-off).

## Switches (all must be true, otherwise the bot stays inert)
1. `deploy/okx-bot/ENABLED` exists in the repository (not added by default: merging this PR changes nothing at runtime).
2. `/var/lib/ttbik/okxbot.env` exists on the InstaBox machine, mode 600, with `TELEGRAM_BOT_TOKEN=` (a NEW bot from @BotFather), `ADMIN_IDS=`, `LIVE_ENABLED=false`.
3. At least 3 GB free disk.
Status file: `/var/lib/ttbik/okxbot_status`; log: `/var/lib/ttbik/okxbot.log`. A failed build keeps the old container and is retried at most every 6 hours per version.

## Safety
- The container is isolated (own network/volume, `cap_drop: ALL`, 384 MB, 0.5 CPU) and has none of the site's secrets.
- The code has a command allowlist: no withdraw/transfer path (tested). Every order needs an exchange-side stop loss (`risk.py`).
- OKX's OAuth token currently also carries `live:asset_transfer` and the login tool cannot request fewer scopes: treat the machine as holding sensitive tokens.

## بالعربية (مختصر)
بوت تلجرام يربط حساب OKX برابط ورمز. التداول الحقيقي مقفل. يُنشر على InstaBox فقط عبر `deploy/instabox/updater.sh`، ولا يعمل إلا بوجود الملف `deploy/okx-bot/ENABLED` وملف الأسرار `/var/lib/ttbik/okxbot.env` على الجهاز. دمج هذا الطلب وحده لا يغيّر شيئاً أثناء التشغيل.
