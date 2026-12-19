"""Telegram bot: OAuth link + code login to OKX, amount, strategies (trend, meme breakout, Auto), paper + gated live engine.

Everything is driven by inline-keyboard menus (m:<action> callbacks); slash commands remain only as shortcuts.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

import config
import engine
import marketdata
import okx_client as okx
import risk
from i18n import t
from store import Store

log = logging.getLogger("tgbot")
store: Store | None = None
_login_tasks: dict[int, asyncio.Task] = {}


def S() -> Store:
    assert store is not None
    return store


def lang_of(uid: int) -> str:
    return S().user(uid)["lang"]


def consented(uid: int) -> bool:
    u = S().user(uid)
    return bool(u["consent_ts"]) and u["consent_ver"] == config.DISCLAIMER_VERSION


async def reply(update: Update, text: str, markup=None, home: bool = True):
    if home:   # every answer carries a way back to the menu, so nobody has to type commands
        try:
            L = lang_of(update.effective_user.id)
        except Exception:
            L = "ar"
        rows = [list(r) for r in markup.inline_keyboard] if markup else []
        rows.append([InlineKeyboardButton(t(L, "btn_home"), callback_data="m:home")])
        markup = InlineKeyboardMarkup(rows)
    if update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=markup)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup)


def _b(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text, callback_data=data)


async def show_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE = None):
    """Main menu: every feature is a button (commands still work as shortcuts)."""
    uid = update.effective_user.id
    L = lang_of(uid)
    if not consented(uid):
        await cmd_start(update, ctx)
        return
    u = S().user(uid)
    run = t(L, "paused") if u["paused"] else t(L, "running")
    strat = t(L, "name_" + u["strategy"]) if u["strategy"] else "-"
    mode = t(L, "mode_live_short" if u["mode"] == "live" else "mode_paper_short")
    amount = f"{u['amount']:g} USDT" if u["amount"] else "-"
    rows = [
        [_b(t(L, "btn_connect"), "m:connect"), _b(t(L, "btn_amount"), "m:amount")],
        [_b(t(L, "btn_strategy"), "m:strategy"), _b(t(L, "btn_mode"), "m:mode")],
        [_b(t(L, "btn_resume") if u["paused"] else t(L, "btn_pause"), "m:toggle")],
        [_b(t(L, "btn_status"), "m:status"), _b(t(L, "btn_positions"), "m:positions")],
        [_b(t(L, "btn_report"), "m:report"), _b(t(L, "btn_why"), "m:why")],
        [_b(t(L, "btn_panic"), "m:panic")],
        [_b(t(L, "btn_lang"), "m:lang"), _b(t(L, "btn_disclaimer"), "m:disclaimer"), _b(t(L, "btn_logout"), "m:logout")],
    ]
    await reply(update, t(L, "menu_title", amount=amount, strategy=strat, mode=mode, run=run), InlineKeyboardMarkup(rows), home=False)


async def guard(update: Update) -> int | None:
    """Returns the user id if the user accepted the current disclaimer, else tells them to /start."""
    uid = update.effective_user.id
    if not consented(uid):
        await reply(update, t(lang_of(uid), "need_consent"))
        return None
    return uid


# ---------- onboarding ----------

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    L = lang_of(uid)
    if consented(uid):
        await show_menu(update, ctx)
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(t(L, "agree"), callback_data="consent:yes"),
                                InlineKeyboardButton(t(L, "decline"), callback_data="consent:no")]])
    await reply(update, t(L, "disclaimer"), kb, home=False)


async def cmd_disclaimer(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await reply(update, t(lang_of(update.effective_user.id), "disclaimer"))


async def on_consent(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    L = lang_of(uid)
    if q.data == "consent:yes":
        S().set(uid, consent_ts=int(time.time()), consent_ver=config.DISCLAIMER_VERSION)
        S().log(uid, "consent", config.DISCLAIMER_VERSION)
        await show_menu(update, ctx)
    else:
        S().log(uid, "consent_declined")
        await reply(update, t(L, "declined"), home=False)


# ---------- connect (OAuth device flow) ----------

async def _poll_login(app: Application, uid: int, chat_id: int):
    L = lang_of(uid)
    deadline = time.time() + config.LOGIN_TIMEOUT_SECONDS
    try:
        while time.time() < deadline:
            await asyncio.sleep(config.LOGIN_POLL_SECONDS)
            st = await okx.login_status(uid)
            if st == "logged_in":
                S().set(uid, connected=1)
                S().log(uid, "connected")
                await app.bot.send_message(chat_id, t(L, "login_ok"))
                return
        await app.bot.send_message(chat_id, t(L, "login_timeout"))
    except Exception as e:  # never let a background task die silently
        log.exception("login poll failed")
        S().log(uid, "login_poll_error", repr(e))
        await app.bot.send_message(chat_id, t(L, "error"))
    finally:
        _login_tasks.pop(uid, None)


async def cmd_connect(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    try:
        if await okx.login_status(uid) == "logged_in":
            S().set(uid, connected=1)
            await reply(update, t(L, "already_connected"))
            return
        info = await okx.begin_login(uid)
    except okx.OkxError as e:
        S().log(uid, "login_start_error", str(e))
        await reply(update, t(L, "login_failed"))
        return
    S().log(uid, "login_started")
    minutes = max(1, int(info.get("expiresIn", 600)) // 60)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(t(L, "check_btn"), callback_data="chk:login")]])
    await reply(update, t(L, "login_intro", url=info["verificationUri"], code=info["userCode"], minutes=minutes), kb)
    if not config.WEBHOOK_URL:   # background polling only where the process stays awake; webhook hosts use the button
        old = _login_tasks.pop(uid, None)
        if old:
            old.cancel()
        _login_tasks[uid] = asyncio.create_task(_poll_login(ctx.application, uid, update.effective_chat.id))


async def on_check(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    L = lang_of(uid)
    if not consented(uid):
        await q.answer()
        return
    try:
        st = await okx.login_status(uid)
    except okx.OkxError:
        await q.answer(t(L, "error"), show_alert=True)
        return
    if st == "logged_in":
        await q.answer()
        S().set(uid, connected=1)
        S().log(uid, "connected")
        await reply(update, t(L, "login_ok"))
    elif st == "pending":
        await q.answer(t(L, "not_yet"), show_alert=True)
    else:
        await q.answer()
        await reply(update, t(L, "login_timeout"))


# ---------- amount ----------

async def cmd_amount(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    row = [InlineKeyboardButton(str(a), callback_data=f"amt:{a}") for a in config.PRESET_AMOUNTS]
    kb = InlineKeyboardMarkup([row[:3], row[3:], [InlineKeyboardButton(t(L, "amount_other"), callback_data="amt:other")]])
    await reply(update, t(L, "amount_pick"), kb)


async def _apply_amount(update: Update, uid: int, amount: float):
    L = lang_of(uid)
    available = None
    if S().user(uid)["connected"]:
        try:
            available = (await okx.usdt_balance(uid))["available"]
        except okx.OkxError:
            available = None
    ok, why = risk.validate_amount(amount, min_amount=config.MIN_AMOUNT, max_amount=config.MAX_AMOUNT, available=available)
    if not ok:
        await reply(update, t(L, why, min=config.MIN_AMOUNT, max=config.MAX_AMOUNT, avail=f"{available:.2f}" if available is not None else "?"))
        return
    S().set(uid, amount=amount)
    S().log(uid, "amount_set", str(amount))
    await reply(update, t(L, "amount_set", amount=f"{amount:g}"))


async def on_amount(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not consented(uid):
        return
    val = q.data.split(":", 1)[1]
    if val == "other":
        ctx.user_data["await_amount"] = True
        await reply(update, t(lang_of(uid), "amount_type", min=config.MIN_AMOUNT))
        return
    await _apply_amount(update, uid, float(val))


# ---------- mode ----------

async def cmd_mode(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(t(L, "mode_paper"), callback_data="mode:paper"),
                                InlineKeyboardButton(t(L, "mode_live"), callback_data="mode:live")]])
    await reply(update, t(L, "mode_pick"), kb)


async def on_mode(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not consented(uid):
        return
    L = lang_of(uid)
    if q.data == "mode:paper":
        S().set(uid, mode="paper")
        S().log(uid, "mode", "paper")
        await reply(update, t(L, "mode_paper_set"))
        return
    # live: several independent gates, all must pass
    if not config.LIVE_ENABLED:
        await reply(update, t(L, "live_disabled"))
        return
    if uid not in config.LIVE_ALLOWLIST:
        await reply(update, t(L, "live_not_allowed"))
        return
    u = S().user(uid)
    if not u["connected"]:
        await reply(update, t(L, "not_connected"))
        return
    if not u["amount"]:
        await reply(update, t(L, "live_need_amount"))
        return
    await reply(update, t(L, "live_confirm"), InlineKeyboardMarkup([[_b(t(L, "btn_live_yes"), "live:yes")]]))


# ---------- free-text replies (custom amount, LIVE confirmation) ----------

async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not consented(uid):
        return
    L = lang_of(uid)
    text = (update.effective_message.text or "").strip()
    if ctx.user_data.pop("await_amount", False):
        try:
            amount = float(text.replace(",", "."))
        except ValueError:
            await reply(update, t(L, "amount_invalid"))
            return
        await _apply_amount(update, uid, amount)
        return
    await show_menu(update, ctx)             # any other text: show the menu instead of staying silent


async def on_live_confirm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not consented(uid):
        return
    L = lang_of(uid)
    u = S().user(uid)
    if config.LIVE_ENABLED and uid in config.LIVE_ALLOWLIST and u["connected"] and u["amount"]:
        S().set(uid, mode="live", paused=0 if u["strategy"] else 1)
        S().log(uid, "mode", "live")
        await reply(update, t(L, "live_set", amount=f"{u['amount']:g}"))
    else:
        S().set(uid, mode="paper")
        await reply(update, t(L, "live_cancelled"))


# ---------- status / pause / panic / logout ----------

async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    u = S().user(uid)
    text = t(L, "status", conn=t(L, "yes" if u["connected"] else "no"), mode=t(L, "mode_live" if u["mode"] == "live" else "mode_paper"),
             amount=(f"{u['amount']:g} USDT" if u["amount"] else "-"), paused=t(L, "paused" if u["paused"] else "running"))
    if u["connected"]:
        try:
            bal = await okx.usdt_balance(uid)
            pos = await okx.open_positions(uid)
            text += t(L, "status_bal", avail=f"{bal['available']:.2f}", pos=len(pos))
        except okx.OkxError as e:
            S().log(uid, "status_error", str(e))
    await reply(update, text)


async def cmd_pause(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    S().set(uid, paused=1)
    S().log(uid, "paused")
    await reply(update, t(lang_of(uid), "paused_ok"))


async def cmd_resume(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    u = S().user(uid)
    if not u["amount"] or not u["strategy"]:
        await reply(update, t(L, "need_setup"))
        return
    if u["mode"] == "live" and not u["connected"]:
        await reply(update, t(L, "resume_live_need"))
        return
    S().set(uid, paused=0)
    S().log(uid, "resumed")
    await reply(update, t(L, "resumed_ok"))


async def cmd_panic(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    S().set(uid, paused=1, mode="paper")  # stop first, then try to close
    S().log(uid, "panic")
    if not S().user(uid)["connected"]:
        await reply(update, t(L, "panic_done", n=0))
        return
    try:
        n = await okx.close_all(uid)
        await reply(update, t(L, "panic_done", n=n))
    except okx.OkxError as e:
        S().log(uid, "panic_close_error", str(e))
        await reply(update, t(L, "panic_err"))


async def cmd_logout(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    L = lang_of(uid)
    S().set(uid, paused=1, mode="paper", connected=0)
    t_ = _login_tasks.pop(uid, None)
    if t_:
        t_.cancel()
    await okx.logout(uid)
    S().log(uid, "logout")
    await reply(update, t(L, "logout_done"))


# ---------- strategies, positions, report ----------

STRATEGY_IDS = ("trend", "lottery", "auto")


async def cmd_strategy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    rows = [[InlineKeyboardButton(t(L, "strat_" + s), callback_data=f"st:{s}")] for s in STRATEGY_IDS]
    await reply(update, t(L, "strategy_pick") + "\n\n" + "\n\n".join(t(L, "desc_" + s) for s in STRATEGY_IDS), InlineKeyboardMarkup(rows))


async def on_strategy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not consented(uid):
        return
    sid = q.data.split(":", 1)[1]
    if sid not in STRATEGY_IDS:
        return
    L = lang_of(uid)
    S().set(uid, strategy=sid)
    S().log(uid, "strategy", sid)
    await reply(update, t(L, "strategy_set", name=t(L, "name_" + sid)))


async def cmd_positions(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    pos = S().open_positions(uid)
    if not pos:
        await reply(update, t(L, "positions_none"))
        return
    lines = [t(L, "positions_title")]
    for p in pos:
        try:
            now = engine.unrealized(p, await marketdata.last_price(p["inst"]))
        except Exception:
            now = 0.0
        lines.append(t(L, "pos_line", inst=p["inst"], side=t(L, "side_" + p["side"]), entry=f"{p['entry']:g}", stop=f"{p['stop']:g}",
                       notional=f"{p['notional']:.2f}", pnl=f"{now:+.2f}", mode=t(L, "mode_" + p["mode"] + "_short")))
    await reply(update, "\n".join(lines))


async def cmd_report(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    u = S().user(uid)
    if not u["amount"]:
        await reply(update, t(L, "need_setup"))
        return
    closed = S().closed_positions(uid)
    realized = sum(p["pnl"] or 0.0 for p in closed)
    unreal = 0.0
    for p in S().open_positions(uid):
        try:
            unreal += engine.unrealized(p, await marketdata.last_price(p["inst"]))
        except Exception:
            pass
    await reply(update, t(L, "report", mode=t(L, "mode_" + u["mode"] + "_short"), alloc=f"{u['amount']:g}", n=len(closed),
                          wins=sum(1 for p in closed if (p["pnl"] or 0) > 0), realized=f"{realized:+.2f}", unreal=f"{unreal:+.2f}",
                          equity=f"{u['amount'] + realized + unreal:.2f}"))


async def cmd_why(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    d = S().user(uid)["last_decision"]
    if not d:
        await reply(update, t(L, "why_none"))
        return
    ar, _, en = d.partition("|||")
    await reply(update, t(L, "why_title") + "\n" + (ar if L == "ar" else en))


# ---------- menu dispatcher ----------

async def ask_panic(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    L = lang_of(update.effective_user.id)
    await reply(update, t(L, "panic_confirm"), InlineKeyboardMarkup([[_b(t(L, "btn_yes_panic"), "m:panic_yes"), _b(t(L, "btn_cancel"), "m:home")]]), home=False)


async def ask_logout(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    L = lang_of(update.effective_user.id)
    await reply(update, t(L, "logout_confirm"), InlineKeyboardMarkup([[_b(t(L, "btn_yes_logout"), "m:logout_yes"), _b(t(L, "btn_cancel"), "m:home")]]), home=False)


async def do_toggle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if S().user(uid)["paused"]:
        await cmd_resume(update, ctx)
    else:
        await cmd_pause(update, ctx)


async def on_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not consented(uid):
        await cmd_start(update, ctx)
        return
    action = q.data.split(":", 1)[1]
    handlers = {"home": show_menu, "connect": cmd_connect, "amount": cmd_amount, "strategy": cmd_strategy, "mode": cmd_mode,
                "toggle": do_toggle, "status": cmd_status, "positions": cmd_positions, "report": cmd_report, "why": cmd_why,
                "lang": cmd_lang, "disclaimer": cmd_disclaimer, "panic": ask_panic, "logout": ask_logout,
                "panic_yes": cmd_panic, "logout_yes": cmd_logout}
    fn = handlers.get(action)
    if fn:
        await fn(update, ctx)


# ---------- language ----------

async def cmd_lang(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("العربية", callback_data="lang:ar"), InlineKeyboardButton("English", callback_data="lang:en")]])
    await reply(update, t(lang_of(uid), "lang_pick"), kb)


async def on_lang(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    S().set(uid, lang=q.data.split(":", 1)[1])
    await show_menu(update, ctx)


# ---------- health endpoint (keeps free hosts such as Render awake when pinged) ----------

async def _health_server(port: int):
    async def handle(reader, writer):
        try:
            await reader.read(1024)
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
            await writer.drain()
        finally:
            writer.close()
    server = await asyncio.start_server(handle, "0.0.0.0", port)
    async with server:
        await server.serve_forever()


def make_notifier(app: Application):
    async def notify(uid: int, text: str):
        try:
            await app.bot.send_message(uid, text)
        except Exception:
            log.warning("notify %s failed", uid)
    return notify


async def _post_init(app: Application):
    if config.HEALTH_PORT and not config.WEBHOOK_URL:
        app.create_task(_health_server(config.HEALTH_PORT))
    try:   # the only slash entries users ever need: the menu
        await app.bot.set_my_commands([("start", "القائمة الرئيسية / Main menu"), ("menu", "القائمة / Menu")])
    except Exception:
        log.warning("set_my_commands failed")
    if not config.WEBHOOK_URL:   # hosts that stay awake run the engine loop; sleeping hosts use `python tick.py` from a scheduler
        app.create_task(engine.run_loop(S(), make_notifier(app), interval=60))


def build_app() -> Application:
    global store
    store = Store(config.DATA_DIR / "bot.sqlite3")
    app = Application.builder().token(config.TOKEN).post_init(_post_init).build()
    for name, fn in [("start", cmd_start), ("disclaimer", cmd_disclaimer), ("connect", cmd_connect), ("amount", cmd_amount),
                     ("mode", cmd_mode), ("status", cmd_status), ("pause", cmd_pause), ("resume", cmd_resume),
                     ("panic", cmd_panic), ("logout", cmd_logout), ("lang", cmd_lang), ("help", show_menu),
                     ("strategy", cmd_strategy), ("positions", cmd_positions), ("report", cmd_report), ("why", cmd_why), ("menu", show_menu)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(on_menu, pattern=r"^m:"))
    app.add_handler(CallbackQueryHandler(on_live_confirm, pattern=r"^live:yes$"))
    app.add_handler(CallbackQueryHandler(on_strategy, pattern=r"^st:"))
    app.add_handler(CallbackQueryHandler(on_check, pattern=r"^chk:login$"))
    app.add_handler(CallbackQueryHandler(on_consent, pattern=r"^consent:"))
    app.add_handler(CallbackQueryHandler(on_amount, pattern=r"^amt:"))
    app.add_handler(CallbackQueryHandler(on_mode, pattern=r"^mode:"))
    app.add_handler(CallbackQueryHandler(on_lang, pattern=r"^lang:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    return app


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # the Telegram token is part of request URLs: keep it out of logs
    if not config.TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    app = build_app()
    if config.WEBHOOK_URL:
        if len(config.WEBHOOK_SECRET) < 16:
            raise SystemExit("WEBHOOK_SECRET (16+ chars) is required in webhook mode")
        port = int(os.getenv("PORT", "8080"))
        app.run_webhook(listen="0.0.0.0", port=port, url_path=config.WEBHOOK_SECRET,
                        webhook_url=f"{config.WEBHOOK_URL}/{config.WEBHOOK_SECRET}", secret_token=config.WEBHOOK_SECRET,
                        drop_pending_updates=False)
    else:
        app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
