# okx-bot: Telegram trading bot (OKX OAuth link+code login)
Vendored from Brnardtsho/grokyyy `tgbot/` (commit d9f9024, uncommitted menu work synced). Full documentation: `docs/OKX_BOT.md` and the upstream `tgbot/README.md`.
Strategies: `strategies/` (trend, meme breakout) + Auto mode (`regime.py`); engine: `engine.py`; tests: `python -m unittest discover -s okx-bot/tests -p "test_*.py" -t okx-bot` (47 tests).
Real-money trading is OFF (LIVE_ENABLED=false) and gated per user.
