"""Telegram bot: OAuth link + code login to OKX, amount, strategies (pro momentum 4H, trend, meme breakout, Auto), paper + gated live engine.

The whole UI is a persistent bottom keyboard (ReplyKeyboardMarkup) like the other bots of this project: the user taps
labelled buttons, never types commands. A tap arrives as plain text, which `on_text` maps (statelessly, in both
languages) to an action. Slash commands remain only as shortcuts.
"""
from __future__ import annotations

import html
import asyncio
import json
import logging
import math
import os
import time
from datetime import datetime, timezone

from telegram import BotCommandScopeChat, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, ReplyKeyboardMarkup, Update
from telegram.ext import (Application, BaseUpdateProcessor, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, PreCheckoutQueryHandler, filters)

import config
import engine
import manual
import factor_adoption
import marketdata
import ws_feed
import exchanges
from exchanges import router as okx
import labels
import patient
import prefs
import reports
import plan
import public_ip
import protections
import risk
import signals_feed
from i18n import TXT, t
from store import Store
from streaming import make_draft_stream

log = logging.getLogger("tgbot")
store: Store | None = None
_login_tasks: dict[int, asyncio.Task] = {}


def S() -> Store:
    assert store is not None
    return store


def _draft_for(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Return a best-effort draft stream; test contexts may not provide a Telegram Bot."""
    bot = getattr(ctx, "bot", None)
    if bot is None:
        app = getattr(ctx, "application", None)
        bot = getattr(app, "bot", None) if app is not None else None
    return make_draft_stream(bot, update.effective_chat)


def lang_of(uid: int) -> str:
    return S().user(uid)["lang"]


def consented(uid: int) -> bool:
    u = S().user(uid)
    return bool(u["consent_ts"]) and u["consent_ver"] == config.DISCLAIMER_VERSION


# ---------- keyboards (persistent bottom menu) ----------

STRATEGY_IDS = ("auto_smart", "auto1x", "auto", "trend", "copy", "lottery", "momentum4h", "breakout4h", "volume4h", "patient")
AUTO_MENU = ("auto_smart", "auto", "auto1x")        # the three paths that run every method
LEVEL_KEYS = {1.0: "risk_1", 1.5: "risk_15", 2.0: "risk_2"}
LANG_LABELS = {"lang:ar": "العربية", "lang:en": "English"}


def _amt_label(a) -> str:
    return f"💵 {a:g}"


def _kb(rows) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(rows, resize_keyboard=True, one_time_keyboard=True)   # folds away after a tap; the keyboard icon in the input bar reopens it


def main_kb(uid: int) -> ReplyKeyboardMarkup:
    """Main menu: setup, monitoring, start/stop. Everything occasional lives in «🧰 المزيد»."""
    u = S().user(uid)
    L = u["lang"]
    rows = [
        [t(L, "btn_status"), t(L, "btn_positions"), t(L, "btn_report")],
        [t(L, "btn_strategy"), t(L, "btn_amount")],
        [t(L, "btn_resume") if u["paused"] else t(L, "btn_pause"), t(L, "btn_panic")],
        [t(L, "btn_settings"), t(L, "btn_more")],
    ]
    if u["mode"] != "live" or not u["connected"]:             # once activated the button has nothing left to do
        rows[1].append(t(L, "btn_mode"))
    if not u["connected"]:
        rows.insert(0, [t(L, "btn_connect")])                 # needed once; afterwards it lives in «More»
    if not engine.is_auto(u):
        rows[-1].insert(0, t(L, "btn_risk"))                  # automatic methods pick the level themselves
    return _kb(rows)


def more_kb(L: str, u: dict | None = None) -> ReplyKeyboardMarkup:
    first = [t(L, "btn_prices")] + ([t(L, "btn_why")] if u and engine.is_auto(u) else [])
    return _kb([
        first,
        [t(L, "btn_activity"), t(L, "btn_analytics")],
        [t(L, "btn_plans"), t(L, "btn_help")],
        *([[t(L, "btn_connect")]] if u and u["connected"] else []),     # unlinked users have it on the main menu
        [t(L, "btn_home")],
    ])


def settings_kb(L: str, uid: int) -> ReplyKeyboardMarkup:
    """One row per notification switch (the label shows its current state), then account and language."""
    u = S().user(uid)
    rows = [[t(L, f"ntf_{c}_{'off' if prefs.muted(S(), uid, c) else 'on'}")] for c in prefs.CATEGORIES]
    rows.append([t(L, "btn_lang"), t(L, "btn_disclaimer")])
    rows.append([t(L, "btn_logout") if u["connected"] else t(L, "btn_connect")])
    rows.append([t(L, "btn_home")])
    return _kb(rows)


async def cmd_settings(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    await reply(update, t(L, "settings_title"), settings_kb(L, uid))


async def do_notify_toggle(update: Update, ctx: ContextTypes.DEFAULT_TYPE, cat: str):
    uid = await guard(update)
    if uid is None or cat not in prefs.CATEGORIES:
        return
    L = lang_of(uid)
    on = prefs.toggle(S(), uid, cat)
    await reply(update, t(L, "ntf_now_on" if on else "ntf_now_off", name=t(L, "ntf_name_" + cat)), settings_kb(L, uid))


def plans_kb(L: str) -> ReplyKeyboardMarkup:
    return _kb([[t(L, "btn_support")], [t(L, "btn_home")]])


def connect_kb(L: str) -> ReplyKeyboardMarkup:
    return _kb([[t(L, "btn_oauth")], [t(L, "btn_apikey")], [t(L, "btn_binance")], [t(L, "btn_home")]])


def amount_kb(L: str) -> ReplyKeyboardMarkup:
    a = [_amt_label(x) for x in config.PRESET_AMOUNTS]
    return _kb([a[:3], a[3:], [t(L, "amount_other")], [t(L, "btn_home")]])


def group_kb(L: str) -> ReplyKeyboardMarkup:
    """The first choice: does the bot trade (automatic) or does the user (manual)?"""
    return _kb([[t(L, "grp_auto")], [t(L, "strat_manual")], [t(L, "btn_home")]])


def risk_kb(L: str) -> ReplyKeyboardMarkup:
    return _kb([[t(L, k)] for k in LEVEL_KEYS.values()] + [[t(L, "btn_home")]])


def strategy_kb(L: str) -> ReplyKeyboardMarkup:
    return _kb([[t(L, "strat_" + s)] for s in AUTO_MENU] + [[t(L, "btn_single")], [t(L, "btn_home")]])


def single_kb(L: str) -> ReplyKeyboardMarkup:
    return _kb([[t(L, "strat_" + s)] for s in STRATEGY_IDS if s not in AUTO_MENU] + [[t(L, "btn_home")]])


def mode_kb(L: str) -> ReplyKeyboardMarkup:
    first = [t(L, "mode_paper"), t(L, "mode_live")] if config.DEMO_ENABLED else [t(L, "mode_live")]
    return _kb([first, [t(L, "btn_home")]])


def confirm_kb(L: str, yes_key: str) -> ReplyKeyboardMarkup:
    return _kb([[t(L, yes_key)], [t(L, "btn_cancel")]])


def lang_kb(L: str) -> ReplyKeyboardMarkup:
    return _kb([[LANG_LABELS["lang:ar"], LANG_LABELS["lang:en"]], [t(L, "btn_home")]])


def consent_kb(L: str) -> ReplyKeyboardMarkup:
    return _kb([[t(L, "agree")], [t(L, "decline")]])


def login_kb(L: str) -> ReplyKeyboardMarkup:
    return _kb([[t(L, "check_btn")], [t(L, "btn_home")]])


def _build_label_map() -> dict[str, str]:
    """label (either language) -> action. Labels are unique across screens, so routing needs no per-user state."""
    m: dict[str, str] = {}

    def add(key: str, action: str):
        for lg in ("ar", "en"):
            m[TXT[lg][key]] = action

    for key, action in [("btn_home", "home"), ("btn_cancel", "home"), ("btn_connect", "connect"), ("btn_amount", "amount"),
                        ("btn_help", "help"),
                        ("btn_strategy", "strategy"), ("btn_mode", "mode"), ("btn_pause", "toggle"), ("btn_resume", "toggle"),
                        ("btn_status", "status"), ("btn_positions", "positions"), ("btn_prices", "prices"), ("btn_feed", "feed"), ("btn_risk", "risk"), ("grp_auto", "grp:auto"), ("btn_single", "grp:single"), ("strat_manual", "st:manual"), ("risk_1", "risk:1"), ("risk_15", "risk:1.5"), ("risk_2", "risk:2"), ("btn_activity", "activity"), ("btn_report", "report"), ("btn_why", "why"),
                        ("btn_panic", "panic"), ("btn_lang", "lang"), ("btn_disclaimer", "disclaimer"), ("btn_logout", "logout"),
                        ("btn_analytics", "analytics"), ("btn_plans", "plans"), ("btn_support", "paysupport"),
                        ("btn_more", "more"), ("btn_oauth", "oauth"), ("btn_apikey", "apikey"),
                        ("btn_binance", "binance"),
                        ("btn_yes_panic", "panic_yes"), ("btn_yes_logout", "logout_yes"), ("btn_live_yes", "live_yes"),
                        ("amount_other", "amt:other"), ("mode_paper", "mode:paper"), ("mode_live", "mode:live"),
                        ("agree", "consent:yes"), ("decline", "consent:no"), ("check_btn", "chk:login")]:
        add(key, action)
    add("btn_settings", "settings")
    m["🔗 ربط حساب OKX"] = m["🔗 Link OKX account"] = "connect"
    for c in prefs.CATEGORIES:
        add(f"ntf_{c}_on", "ntf:" + c)
        add(f"ntf_{c}_off", "ntf:" + c)
    for s_ in STRATEGY_IDS:
        add("strat_" + s_, "st:" + s_)
    for a in config.PRESET_AMOUNTS:
        m[_amt_label(a)] = f"amt:{a:g}"
    for action, label in LANG_LABELS.items():
        m[label] = action
    return m


LABELS = _build_label_map()


def for_exchange(uid: int, text: str) -> str:
    """Shared texts say OKX; a user of another exchange reads its name instead (not on the connection screens)."""
    name = exchanges.of(uid)
    if name == "okx" or exchanges.NAMES[name] in text or not (S().user(uid) or {}).get("connected"):
        return text
    return text.replace("OKX", exchanges.NAMES[name])


async def reply(update: Update, text: str, markup=None, info: bool = False, html: bool = False):
    """Answers that change the screen re-send a keyboard (by default the main menu). Pure information answers (info=True) send
    none, so a keyboard the user folded away stays folded; the keyboard icon in the input bar reopens it."""
    uid = update.effective_user.id
    text = for_exchange(uid, text)
    if markup is None and not info:
        markup = main_kb(uid) if consented(uid) else consent_kb(lang_of(uid))
    kw = {"parse_mode": "HTML"} if html else {}
    await update.effective_message.reply_text(text, reply_markup=markup, **kw)


async def show_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE = None):
    """Main menu: every feature is a button on the bottom keyboard."""
    uid = update.effective_user.id
    L = lang_of(uid)
    if not consented(uid):
        await cmd_start(update, ctx)
        return
    u = S().user(uid)
    run = t(L, "paused") if u["paused"] else t(L, "running")
    strat = t(L, "name_" + u["strategy"]) if u["strategy"] else "-"
    mode = t(L, "real_on" if u["mode"] == "live" else "real_off")
    amount = f"{u['amount']:g} USDT" if u["amount"] else "-"
    await reply(update, t(L, "menu_title", amount=amount, strategy=strat, mode=mode, run=run))


async def guard(update: Update) -> int | None:
    """Returns the user id if the user accepted the current disclaimer, else shows the consent screen."""
    uid = update.effective_user.id
    if not consented(uid):
        await reply(update, t(lang_of(uid), "need_consent"), consent_kb(lang_of(uid)))
        return None
    return uid


# ---------- onboarding ----------

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    L = lang_of(uid)
    if consented(uid):
        await show_menu(update, ctx)
        return
    await reply(update, disclaimer_text(L), consent_kb(L))


async def cmd_disclaimer(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await reply(update, disclaimer_text(lang_of(update.effective_user.id)), info=True)


async def do_consent(update: Update, ctx: ContextTypes.DEFAULT_TYPE, yes: bool):
    uid = update.effective_user.id
    L = lang_of(uid)
    if yes:
        S().set(uid, consent_ts=int(time.time()), consent_ver=config.DISCLAIMER_VERSION)
        S().log(uid, "consent", config.DISCLAIMER_VERSION)
        await show_menu(update, ctx)
    else:
        S().log(uid, "consent_declined")
        await reply(update, t(L, "declined"), consent_kb(L))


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
                await app.bot.send_message(chat_id, t(L, "login_ok"), reply_markup=main_kb(uid))
                return
        await app.bot.send_message(chat_id, t(L, "login_timeout"), reply_markup=main_kb(uid))
    except Exception as e:  # never let a background task die silently
        log.exception("login poll failed")
        S().log(uid, "login_poll_error", repr(e))
        await app.bot.send_message(chat_id, t(L, "error"), reply_markup=main_kb(uid))
    finally:
        _login_tasks.pop(uid, None)


def disclaimer_text(L: str) -> str:
    """The risk disclaimer, plus an honest fee-share disclosure when the operator has configured a builder code or referral link."""
    return t(L, "disclaimer") + (t(L, "fee_disclosure") if (config.OKX_AI_BUILDER_CODE or config.OKX_REFERRAL_URL) else "")


async def with_server_ip(L: str, text: str) -> str:
    """Appends the bot server's public IPv4 (copyable <code>) for OKX «Trusted IPs»; unchanged when the IP is unknown. Shown to every user."""
    try:
        ip = await public_ip.public_ipv4()
    except Exception:
        ip = None
    return text + t(L, "server_ip_note", ip=html.escape(ip)) if ip else text


async def cmd_connect(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Connection screen: shows the current link and offers the two connection methods."""
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    ctx.user_data.pop("await_apikey", None)
    try:
        st = await okx.login_status(uid)
    except okx.OkxError:
        st = "unknown"
    if st == "logged_in" and exchanges.of(uid) == "binance":
        S().set(uid, connected=1)
        await reply(update, t(L, "binance_linked", cap=f"{exchanges.max_amount(uid, 1e9):g}"), connect_kb(L))
        return
    if st == "logged_in":
        S().set(uid, connected=1)
        how = t(L, "conn_via_apikey" if okx.api_key_configured(uid) else "conn_via_oauth")
        await reply(update, await with_server_ip(L, t(L, "connect_menu_linked", how=how)), connect_kb(L), html=True)
    else:
        await reply(update, await with_server_ip(L, t(L, "connect_menu")), connect_kb(L), html=True)


async def cmd_oauth(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    if not await switch_exchange(update, uid, "okx"):
        return
    draft = _draft_for(update, ctx)
    await draft.update(t(L, "stream_connect_start"))
    try:
        if not okx.api_key_configured(uid) and await okx.login_status(uid) == "logged_in":
            S().set(uid, connected=1)
            await reply(update, t(L, "already_connected"), info=True)
            return
        if okx.api_key_configured(uid):
            okx.remove_api_key(uid)        # the user explicitly chose the OKX link; the CLI would otherwise keep using the key
        await draft.update(t(L, "stream_connect_create"))
        info = await okx.begin_login(uid)
    except okx.OkxError as e:
        S().log(uid, "login_start_error", str(e))
        await reply(update, t(L, "login_failed"), info=True)
        return
    S().log(uid, "login_started")
    minutes = max(1, int(info.get("expiresIn", 600)) // 60)
    intro = t(L, "login_intro", url=html.escape(info["verificationUri"]), code=f"<code>{html.escape(info['userCode'])}</code>", minutes=minutes)   # <code> = one tap copies the code
    if config.OKX_REFERRAL_URL:
        intro += t(L, "no_account", url=html.escape(config.OKX_REFERRAL_URL))   # the message is sent as HTML: a "&" in the link would make Telegram reject it
    await reply(update, intro, login_kb(L), html=True)
    if not config.WEBHOOK_URL:   # background polling only where the process stays awake; webhook hosts use the check button
        old = _login_tasks.pop(uid, None)
        if old:
            old.cancel()
        _login_tasks[uid] = asyncio.create_task(_poll_login(ctx.application, uid, update.effective_chat.id))


async def cmd_apikey(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    if not await switch_exchange(update, uid, "okx"):
        return
    ctx.user_data["await_apikey"] = True
    await reply(update, await with_server_ip(L, t(L, "apikey_prompt")), _kb([[t(L, "btn_cancel")]]), html=True)


def parse_api_credentials(text: str) -> tuple[str, str, str] | None:
    parts = [x.strip() for x in text.replace(",", "\n").splitlines() if x.strip()]
    if len(parts) != 3 or any(len(x) > 200 or any(c.isspace() for c in x) for x in parts):
        return None
    return parts[0], parts[1], parts[2]


async def do_apikey_input(update: Update, ctx: ContextTypes.DEFAULT_TYPE, text: str):
    uid = update.effective_user.id
    L = lang_of(uid)
    try:   # the message carries secrets: remove it from the chat whatever happens next
        await update.effective_message.delete()
    except Exception:
        pass
    creds = parse_api_credentials(text)
    if creds is None:
        ctx.user_data["await_apikey"] = True
        await reply(update, t(L, "apikey_bad_format"), _kb([[t(L, "btn_cancel")]]))
        return
    previous = okx.read_api_key_file(uid)
    okx.save_api_key(uid, *creds)
    try:
        await okx.usdt_balance(uid)
        perms = await okx.key_permissions(uid)
    except okx.OkxError as e:
        okx.restore_api_key_file(uid, previous)      # a rejected or unverified key never replaces a working one
        S().log(uid, "apikey_rejected", str(e)[:120])
        if okx.is_transient(e):
            await reply(update, t(L, "apikey_unverified"))
        else:
            await reply(update, t(L, "apikey_invalid"))
        return
    # Least privilege: a key that can move funds is never stored, and a read-only key cannot place or protect orders.
    problem = ("apikey_unverified" if perms is None else "apikey_withdraw" if "withdraw" in perms
               else "apikey_no_trade" if "trade" not in perms else None)
    if problem:
        okx.restore_api_key_file(uid, previous)
        S().log(uid, "apikey_rejected", problem)
        await reply(update, t(L, problem))
        return
    S().set(uid, connected=1)
    S().log(uid, "connected", "api_key")
    for key in (f"relink_notice_ts:{uid}", f"relink_open:{uid}"):
        S().meta_delete(key)
    await reply(update, t(L, "apikey_ok"))


# ---------- connect: Binance (Ed25519 key pair made here, only the public key leaves) ----------

async def switch_exchange(update: Update, uid: int, name: str) -> bool:
    """Move the user to another exchange, never while the bot still manages real money on the current one."""
    if exchanges.of(uid) == name:
        return True
    live = any(p.get("mode") == "live" for p in S().open_positions(uid))
    if live or patient.has_lots(S(), uid, "live") or S().meta_get(f"pending_order:{uid}"):
        await reply(update, t(lang_of(uid), "exchange_busy"))
        return False
    S().meta_set(f"exchange:{uid}", name)
    S().set(uid, connected=0)
    return True


async def cmd_binance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    if not exchanges.binance.storage_ready():
        await reply(update, t(L, "binance_unavailable"))
        return
    if not await switch_exchange(update, uid, "binance"):
        return
    if exchanges.binance.api_key_configured(uid):
        S().set(uid, connected=1)
        await reply(update, t(L, "binance_linked", cap=f"{exchanges.max_amount(uid, 1e9):g}"))
        return
    public = exchanges.binance.begin_key(uid)
    ctx.user_data["await_binance"] = True
    text = t(L, "binance_prompt", pub=html.escape(public), cap=f"{exchanges.max_amount(uid, 1e9):g}")
    await reply(update, await with_server_ip(L, text), _kb([[t(L, "btn_cancel")]]), html=True)


_BINANCE_PROBLEMS = {"binance_restricted_location": "binance_restricted", "binance_key_can_move_funds": "apikey_withdraw",
                     "binance_key_cannot_trade": "binance_no_futures", "binance_hedge_mode": "binance_hedge"}


async def do_binance_key(update: Update, ctx: ContextTypes.DEFAULT_TYPE, text: str):
    uid = update.effective_user.id
    L = lang_of(uid)
    try:
        await update.effective_message.delete()
    except Exception:
        pass
    api_key = text.strip()
    if not (20 <= len(api_key) <= 128 and api_key.isalnum()):
        ctx.user_data["await_binance"] = True
        await reply(update, t(L, "binance_bad_format"), _kb([[t(L, "btn_cancel")]]))
        return
    try:
        await exchanges.binance.finish_key(uid, api_key)
    except okx.OkxError as e:
        S().log(uid, "apikey_rejected", str(e)[:120])
        ctx.user_data["await_binance"] = True              # the key pair is still pending: fix on Binance, send again
        await reply(update, t(L, _BINANCE_PROBLEMS.get(str(e), "binance_invalid")), _kb([[t(L, "btn_cancel")]]))
        return
    cap = exchanges.max_amount(uid, 1e9)
    if (S().user(uid)["amount"] or 0) > cap:
        S().set(uid, amount=cap)
    S().set(uid, connected=1)
    S().log(uid, "connected", "binance")
    await reply(update, t(L, "binance_linked", cap=f"{cap:g}"))


async def cmd_more(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    await reply(update, t(L, "more_title"), more_kb(L, S().user(uid)))


async def do_check(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    L = lang_of(uid)
    draft = _draft_for(update, ctx)
    await draft.update(t(L, "stream_connect_check"))
    try:
        st = await okx.login_status(uid)
    except okx.OkxError:
        await reply(update, t(L, "error"))
        return
    if st == "logged_in":
        S().set(uid, connected=1)
        S().log(uid, "connected")
        await reply(update, t(L, "login_ok"))
    elif st == "pending":
        await reply(update, t(L, "not_yet"), login_kb(L))
    else:
        await reply(update, t(L, "login_timeout"))


# ---------- amount ----------

async def cmd_amount(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    ctx.user_data.pop("await_amount", None)
    L = lang_of(uid)
    current = S().user(uid).get("amount")
    await reply(update, t(L, "amount_pick", current=f"{float(current):g}" if current is not None else "—"), amount_kb(L))


async def _apply_amount(update: Update, uid: int, amount: float):
    L = lang_of(uid)
    u = S().user(uid)
    if not math.isfinite(amount):
        await reply(update, t(L, "amount_invalid"))
        return
    if exchanges.max_amount(uid, amount) < amount:
        amount = exchanges.max_amount(uid, amount)
        await reply(update, t(lang_of(uid), "binance_cap", cap=f"{amount:g}"), info=True)
    ok, why = risk.validate_amount(amount, min_amount=config.MIN_AMOUNT, max_amount=config.MAX_AMOUNT)
    if not ok:
        await reply(update, t(L, why, min=config.MIN_AMOUNT, max=config.MAX_AMOUNT, avail="?"))
        return
    old = float(u["amount"]) if u["amount"] is not None else 0.0
    increase = max(0.0, amount - old)
    available = None
    # Lowering or keeping the allocation is a risk-reducing/local settings change:
    # allow it even while OKX is temporarily unreachable. Only increases need a fresh
    # free-balance check, and an unverified increase must fail closed.
    if u["mode"] == "live" and increase > 1e-9:
        if not u["connected"]:
            await reply(update, t(L, "not_connected"))
            return
        try:
            available = float((await okx.usdt_balance(uid))["available"])
        except okx.OkxError:
            await reply(update, t(L, "amount_balance_check_failed"))
            return
        if increase > available + 1e-9:
            await reply(update, t(L, "amount_exceeds_balance", avail=f"{available:.2f}", need=f"{increase:.2f}"))
            return
    S().adjust_allocation(uid, amount)
    S().log(uid, "amount_set", f"{old:g}->{amount:g}")
    await reply(update, t(L, "amount_set", amount=f"{amount:g}", previous=f"{old:g}"))


async def do_amount(update: Update, ctx: ContextTypes.DEFAULT_TYPE, val: str):
    uid = update.effective_user.id
    if val == "other":
        ctx.user_data["await_amount"] = True
        L = lang_of(uid)
        await reply(update, t(L, "amount_type", min=config.MIN_AMOUNT), _kb([[t(L, "btn_cancel")]]))
        return
    await _apply_amount(update, uid, float(val))


# ---------- mode ----------

async def cmd_mode(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    await reply(update, t(L, "mode_pick"), mode_kb(L))


async def do_mode(update: Update, ctx: ContextTypes.DEFAULT_TYPE, which: str):
    uid = update.effective_user.id
    L = lang_of(uid)
    if which == "paper" and not config.DEMO_ENABLED:        # an old keyboard may still offer it
        await reply(update, t(L, "activate_needed"), mode_kb(L))
        return
    if which == "paper":
        S().set(uid, mode="paper")
        S().log(uid, "mode", "paper")
        await reply(update, t(L, "mode_paper_set"))
        return
    # live: several independent gates, all must pass
    if not config.LIVE_ENABLED:
        await reply(update, t(L, "live_disabled"))
        return
    if not config.live_allowed(uid):
        await reply(update, t(L, "live_not_allowed"))
        return
    u = S().user(uid)
    if not u["connected"]:
        await reply(update, t(L, "not_connected"))
        return
    if not u["amount"]:
        await reply(update, t(L, "live_need_amount"))
        return
    await reply(update, t(L, "live_confirm"), confirm_kb(L, "btn_live_yes"))


async def do_live_confirm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    L = lang_of(uid)
    u = S().user(uid)
    if config.live_allowed(uid) and u["connected"] and u["amount"]:
        S().set(uid, mode="live", paused=0 if u["strategy"] else 1)
        S().log(uid, "mode", "live")
        text = t(L, "live_set", amount=f"{u['amount']:g}")
        if u["strategy"] in plan.PAID_METHODS and plan.locked(S(), uid, True):
            text += "\n\n" + t(L, "plan_needed_live")
        await reply(update, text)
    else:
        S().set(uid, mode="paper")
        await reply(update, t(L, "live_cancelled"))


# ---------- free text: keyboard taps (labels) and the custom amount ----------

async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = (update.effective_message.text or "").strip()
    action = LABELS.get(text)
    sent = getattr(update.effective_message, "date", None)
    if isinstance(sent, datetime) and action not in ("panic", "panic_yes") \
            and (datetime.now(timezone.utc) - sent).total_seconds() > STALE_TAP_SECONDS:
        return                      # queued while the bot was restarting: a late «start» or «live» must not be replayed
    if not consented(uid):
        if action in ("consent:yes", "consent:no"):
            await do_consent(update, ctx, action == "consent:yes")
        else:
            await cmd_start(update, ctx)
        return
    if action:
        ctx.user_data.pop("await_amount", None)
        ctx.user_data.pop("await_apikey", None)
        ctx.user_data.pop("await_binance", None)
        _cancel_live(uid)
        await dispatch(update, ctx, action)
        return
    L = lang_of(uid)
    if ctx.user_data.pop("await_binance", False):
        await do_binance_key(update, ctx, text)
        return
    if ctx.user_data.pop("await_apikey", False):
        await do_apikey_input(update, ctx, text)
        return
    if ctx.user_data.pop("await_amount", False):
        try:
            amount = float(text.replace(",", "."))
        except ValueError:
            ctx.user_data["await_amount"] = True
            await reply(update, t(L, "amount_invalid"), _kb([[t(L, "btn_cancel")]]))
            return
        await _apply_amount(update, uid, amount)
        return
    await show_menu(update, ctx)             # any other text: show the menu instead of staying silent


# ---------- status / pause / panic / logout ----------

def _ago(L: str, seconds: float) -> str:
    s = int(max(seconds, 0))
    return t(L, "ago_s", n=s) if s < 120 else (t(L, "ago_m", n=s // 60) if s < 7200 else t(L, "ago_h", n=s // 3600))


def settings_summary(L: str, u: dict) -> str:
    live = u["mode"] == "live"
    mode = t(L, "real_on" if live else "real_off") + ("" if not live or config.LIVE_ENABLED else " " + t(L, "live_locked"))
    method = t(L, "name_" + u["strategy"]) if u["strategy"] else "-"
    return t(L, "settings_line", mode=mode, method=method, amount=(f"{u['amount']:g} USDT" if u["amount"] else "-"),
             interval=config.ENGINE_INTERVAL)


async def protection_usage(u: dict, now: float) -> tuple[float, float] | None:
    """(today's loss as a share of the amount, fall from the peak) for the ledger being traded; None until the engine has
    a baseline for it. Read-only: the engine alone decides when a limit is hit."""
    alloc = float(u["amount"] or 0.0)
    if alloc <= 0 or u.get("equity_mode") != u["mode"] or not u.get("peak_equity"):
        return None
    try:
        equity, _ = await engine._equity(S(), marketdata, int(u["tg_id"]), alloc, u["mode"])
    except Exception:
        return None
    today = u.get("day_ts") == engine._today(int(now * 1000))
    day = max(0.0, float(u.get("day_start_equity") or equity) - equity) / alloc if today else 0.0
    peak = max(float(u["peak_equity"]), equity)
    return day, max(0.0, peak - equity) / peak


STATUS_WAIT_S = 6      # the status screen never waits longer than this for the exchange


class PerUserProcessor(BaseUpdateProcessor):
    """Different users are served at the same time; one user's taps still run one by one, in the order sent."""

    def __init__(self, limit: int = 128):
        super().__init__(limit)
        self._locks: dict[int, asyncio.Lock] = {}

    async def do_process_update(self, update, coroutine) -> None:
        user = getattr(update, "effective_user", None)
        if user is None:
            await coroutine
            return
        async with self._locks.setdefault(user.id, asyncio.Lock()):
            await coroutine

    async def initialize(self) -> None:
        pass

    async def shutdown(self) -> None:
        pass


async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Dashboard: what is running, with which settings, whether the engine is alive, and what is happening."""
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    draft = _draft_for(update, ctx)
    await draft.update(t(L, "stream_status_start"))
    u = S().user(uid)
    now = time.time()
    hb = S().meta_get("hb_ts")
    if hb and now - float(hb) <= max(3 * config.ENGINE_INTERVAL, 180):
        engine_line = t(L, "dash_engine_ok", ago=_ago(L, now - float(hb)), sec=round(float(S().meta_get("hb_ms", 0) or 0) / 1000))
    elif hb:
        engine_line = t(L, "dash_engine_down", ago=_ago(L, now - float(hb)))
    else:
        engine_line = t(L, "dash_engine_never")
    open_pos = S().open_positions(uid)
    unreal = 0.0
    prices = await _prices_for([p["inst"] for p in open_pos])
    for p in open_pos:
        if prices.get(p["inst"]):
            unreal += engine.unrealized(p, prices[p["inst"]])
    asked = {"limits": asyncio.create_task(protection_usage(u, now))}
    if u["connected"]:
        asked["bal"] = asyncio.create_task(okx.usdt_balance(uid))
        asked["pos"] = asyncio.create_task(okx.open_positions(uid))
    ready, late = await asyncio.wait(asked.values(), timeout=STATUS_WAIT_S)
    for task in late:                      # left to finish on its own: cancelling would orphan the CLI process
        task.add_done_callback(lambda done: done.cancelled() or done.exception())
    closed = S().closed_positions(uid, 200, mode=u["mode"])
    day_start = int(now // 86400 * 86400 * 1000)
    today_pnl = sum(p["pnl"] or 0.0 for p in closed if (p["exit_ts"] or 0) >= day_start)
    opened_24h = sum(1 for p in open_pos + closed if p["opened_ts"] >= (now - 86400) * 1000)
    ok, prot = protections.check(closed, opened_24h, "", float(u["amount"] or 0), int(now * 1000),
                                 "auto" if engine.is_auto(u) else "slow")
    d = u["last_decision"]
    lines = [t(L, "dash_title"),
             t(L, "dash_state_paused" if u["paused"] else "dash_state_running"),
             settings_summary(L, u),
             t(L, "dash_account", conn=t(L, "yes" if u["connected"] else "no")),
             engine_line,
             t(L, "dash_pos", n=len(open_pos), unreal=f"{unreal:+.2f}", today=f"{today_pnl:+.2f}"),
             t(L, "dash_prot_ok" if ok else "dash_prot_on", why=t(L, prot) if not ok else "")]
    used = asked["limits"].result() if asked["limits"] in ready else None
    if used:
        lines.append(t(L, "dash_limits", day=f"{used[0]:.1%}", daycap=f"{risk.DAILY_LOSS_CAP_PCT:.0%}",
                       dd=f"{used[1]:.1%}", kill=f"{risk.KILL_DRAWDOWN_PCT:.0%}"))
    halt = S().meta_get(f"trade_halt:{uid}")
    if halt:
        lines.append(t(L, "dash_halt", why=str(halt).partition(":")[0]))
    if u["strategy"] == "patient" or patient.has_lots(S(), uid, "live" if u["mode"] == "live" else "paper"):
        try:
            lines.append(await patient.status_line(S(), marketdata, L, uid, u["mode"] == "live"))
        except Exception:
            pass
    if engine.is_auto(u):
        names, seen = factor_adoption.progress(S())
        label = "، ".join(factor_adoption.NAMES_AR.get(n, n) for n in names) if L == "ar" else ", ".join(names)
        lines.append(t(L, "dash_factors_on", names=label) if names
                     else t(L, "dash_factors_wait", n=seen, need=factor_adoption.MIN_MATCHED))
    if d and engine.is_auto(u):
        lines.append(t(L, "dash_decision", d=(d.partition("|||")[0] if L == "ar" else d.partition("|||")[2])))
    if u["paused"] and not (u["amount"] and u["strategy"]):
        lines.append(t(L, "need_setup"))
    if u["connected"]:
        if asked["bal"] in ready and asked["pos"] in ready:
            try:
                lines.append(t(L, "status_bal", avail=f"{asked['bal'].result()['available']:.2f}", pos=len(asked["pos"].result())).strip())
            except okx.OkxError as e:
                S().log(uid, "status_error", str(e))
        else:
            lines.append(t(L, "status_slow"))
    final_text = "\n".join(lines)
    await draft.update(final_text)
    await reply(update, final_text, info=True)


async def cmd_activity(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    rows = S().recent_audit(uid, 10)
    if not rows:
        await reply(update, t(L, "activity_none"), info=True)
        return
    lines = [t(L, "activity_title")]
    for r in rows:
        name = TXT[L].get("ev_" + r["event"], r["event"])
        detail = (" — " + labels.detail(L, r["detail"])[:60]) if r["detail"] else ""
        lines.append(f"{time.strftime('%d/%m %H:%M', time.gmtime(r['ts']))}  {name}{detail}")
    lines.append(t(L, "activity_foot"))
    await reply(update, "\n".join(lines), info=True)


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
        await reply(update, t(L, "resume_live_need"), info=True)
        return
    if u["mode"] != "live" and not config.DEMO_ENABLED:
        S().set(uid, paused=0)                              # nothing opens until activation is confirmed
        await reply(update, t(L, "activate_needed"), mode_kb(L))
        return
    S().set(uid, paused=0)
    S().log(uid, "resumed")
    await reply(update, t(L, "resumed_ok") + "\n" + settings_summary(L, S().user(uid)) + "\n" + t(L, "resumed_what"))


async def cmd_panic(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # Emergency safety action remains available even while a user is being asked to
    # accept an updated disclosure. It only pauses and manages this bot's own positions.
    uid = update.effective_user.id
    L = lang_of(uid)
    # Preserve the user's selected mode: managed live positions still need reconciliation
    # after the panic request. Pausing prevents new entries immediately.
    S().set(uid, paused=1)
    S().log(uid, "panic")
    managed = S().open_positions(uid)
    live = [p for p in managed if p.get("mode") == "live"]
    paper = [p for p in managed if p.get("mode") != "live"]

    closed_paper = 0
    for p in paper:
        try:
            px = await marketdata.last_price(p["inst"])
            pnl = (await engine._grid_stop_pnl(marketdata, uid, p, False, px) if p["strategy"] in engine.GRID_IDS
                   else engine.pnl_of(p, px))
            S().close_position(p["id"], px, pnl, "panic (paper)")
            closed_paper += 1
        except Exception as exc:
            S().log(uid, "panic_paper_close_error", f"{p['inst']}: {exc}")

    closed_live = skipped_live = 0
    if live:
        if not S().user(uid)["connected"]:
            skipped_live = len(live)
        else:
            try:
                closed_live, skipped_live = await okx.close_managed(uid, live)
            except Exception as exc:
                S().log(uid, "panic_close_error", str(exc))
                skipped_live = len(live)

    pending_order = bool(S().meta_get(f"pending_order:{uid}"))
    if pending_order:
        skipped_live += 1
    S().log(uid, "panic_requested", f"paper={closed_paper}; live_close_sent={closed_live}; skipped={skipped_live}; pending_order={pending_order}")
    message = t(L, "panic_managed_result", paper=closed_paper, live=closed_live, skipped=skipped_live)
    if pending_order:
        message += "\n" + t(L, "panic_pending_order")
    await reply(update, message)


async def cmd_logout(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # Logout is a safety/data action, not a new trading permission. Existing positions
    # and pending orders still block unlinking until fully reconciled.
    uid = update.effective_user.id
    L = lang_of(uid)
    open_positions = S().open_positions(uid)
    pending_order = bool(S().meta_get(f"pending_order:{uid}"))
    patient_live = len(patient.load(S(), uid, "live")["lots"])     # spot lots waiting on exchange-side sell orders
    if open_positions or pending_order or patient_live:
        # Never erase the OAuth state while the bot still has positions or an order to monitor/reconcile.
        S().set(uid, paused=1)
        await reply(update, t(L, "logout_blocked_positions", n=len(open_positions) + patient_live)
                    if (open_positions or patient_live) else t(L, "logout_blocked_pending_order"))
        return
    S().set(uid, paused=1, connected=0)
    t_ = _login_tasks.pop(uid, None)
    if t_:
        t_.cancel()
    await okx.logout(uid)
    S().log(uid, "logout")
    await reply(update, t(L, "logout_done"))


# ---------- strategies, positions, report ----------

async def cmd_strategy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    await reply(update, t(L, "group_pick"), group_kb(L))


async def do_strategy(update: Update, ctx: ContextTypes.DEFAULT_TYPE, sid: str):
    uid = update.effective_user.id
    if sid not in STRATEGY_IDS + ("manual",):
        return
    L = lang_of(uid)
    S().set(uid, strategy=sid)
    S().log(uid, "strategy", sid)
    text = t(L, "strategy_set", name=t(L, "name_" + sid))
    if sid == "manual":
        text = t(L, "desc_manual") + "\n\n" + text
    if sid in plan.PAID_METHODS:
        if plan.locked(S(), uid, S().user(uid)["mode"] == "live" or not config.DEMO_ENABLED):
            text += "\n\n" + t(L, "plan_needed_live")
        elif not plan.has_pro(S(), uid):
            text += "\n\n" + t(L, "plan_free_in_paper")
    await reply(update, text)


async def _prices_for(insts) -> dict:
    """Last prices fetched together; one slow or failing instrument only leaves that price out (shown as unknown)."""
    async def one(inst):
        try:
            return inst, await asyncio.wait_for(marketdata.last_price(inst), PRICE_TIMEOUT_S)
        except Exception:
            return inst, None
    return dict(await asyncio.gather(*(one(i) for i in sorted(set(insts)))))


async def cmd_positions(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    pos = S().open_positions(uid)
    ledger = "live" if S().user(uid)["mode"] == "live" else "paper"
    has_patient = patient.has_lots(S(), uid, ledger)
    if not pos and not has_patient:
        await reply(update, t(L, "positions_none"), info=True)
        return
    draft = _draft_for(update, ctx)
    await draft.update(t(L, "positions_title"))
    prices = await _prices_for([p["inst"] for p in pos])
    lines = [t(L, "positions_title")]
    for p in pos:
        px = prices.get(p["inst"])
        now = f"{engine.unrealized(p, px):+.2f}" if px else "?"
        how = str(p.get("reason_open") or "")
        how = labels.reason(L, how) if how.startswith("card:") else labels.method(L, p["strategy"])
        lines.append(t(L, "pos_line", inst=labels.coin(p["inst"]), how=how, side=t(L, "side_neutral" if p["strategy"] == "wgrid" else "side_" + p["side"]), entry=f"{p['entry']:g}", stop=f"{p['stop']:g}",
                       notional=f"{p['notional']:.2f}", pnl=now, mode=t(L, "mode_" + p["mode"] + "_short")))
    if has_patient:
        try:
            lines.append(await patient.status_line(S(), marketdata, L, uid, ledger == "live"))
        except Exception:
            log.warning("patient summary unavailable for the positions screen")
    lots = patient.load(S(), uid, ledger)["lots"] if has_patient else []
    await reply(update, "\n".join(lines), close_buttons(L, pos, lots) if pos or lots else None, info=True)


async def cmd_report(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    u = S().user(uid)
    if not u["amount"]:
        await reply(update, t(L, "need_setup"))
        return
    draft = _draft_for(update, ctx)
    await draft.update(t(L, "stream_report_start"))
    closed = S().closed_positions(uid, None, mode=u["mode"])
    realized = sum(p["pnl"] or 0.0 for p in closed)
    unreal = 0.0
    open_pos = [p for p in S().open_positions(uid) if p["mode"] == u["mode"]]
    prices = await _prices_for([p["inst"] for p in open_pos])
    for p in open_pos:
        if prices.get(p["inst"]):
            unreal += engine.unrealized(p, prices[p["inst"]])
    final_text = t(L, "report", mode=t(L, "mode_" + u["mode"] + "_short"), alloc=f"{u['amount']:g}", n=len(closed),
                   wins=sum(1 for p in closed if (p["pnl"] or 0) > 0), realized=f"{realized:+.2f}", unreal=f"{unreal:+.2f}",
                   equity=f"{u['amount'] + realized + unreal:.2f}")
    final_text += "\n\n" + reports.so_far(S(), u, int(time.time() * 1000))
    await draft.update(final_text)
    await reply(update, final_text)


QUANT_PRO_STARS = plan.STARS
QUANT_PRO_DAYS = 30
QUANT_PRO_PAYLOAD = "okx_quant_pro_30d"


def _fmt_pf(value) -> str:
    if value is None:
        return "N/A"
    if value == float("inf"):
        return "∞"
    return f"{value:.2f}"


async def cmd_plans(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    if uid in config.ADMIN_IDS:
        await reply(update, t(L, "plan_owner"), info=True)
        return
    active = S().subscription(uid)
    if active:
        remaining = max(0, int(active["expires_ts"]) - int(time.time()))
        await reply(update, t(L, "plan_active", days=remaining // 86400,
                              hours=(remaining % 86400) // 3600), plans_kb(L))
        return
    if not plan.enforced():
        await reply(update, t(L, "plan_none"), info=True)
        return
    await reply(update, t(L, "plan_offer", stars=QUANT_PRO_STARS), plans_kb(L))
    link = await ctx.bot.create_invoice_link(
        title=t(L, "plan_invoice_title"),
        description=t(L, "plan_invoice_description"),
        payload=QUANT_PRO_PAYLOAD,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(t(L, "plan_invoice_line"), QUANT_PRO_STARS)],
        subscription_period=plan.PERIOD_SECONDS,          # Telegram renews it every 30 days until the user cancels
    )
    await update.effective_message.reply_text(
        t(L, "plan_pay_hint"),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(t(L, "btn_subscribe", stars=QUANT_PRO_STARS), url=link)]]))


async def on_pre_checkout(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.pre_checkout_query
    valid = (query.invoice_payload == QUANT_PRO_PAYLOAD
             and query.currency == "XTR"
             and query.total_amount == QUANT_PRO_STARS)
    await query.answer(ok=valid, error_message=None if valid else t(lang_of(query.from_user.id), "payment_invalid"))


async def on_successful_payment(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    L = lang_of(uid)
    payment = update.effective_message.successful_payment
    valid = (payment.invoice_payload == QUANT_PRO_PAYLOAD
             and payment.currency == "XTR"
             and payment.total_amount == QUANT_PRO_STARS)
    if not valid:
        S().log(uid, "payment_rejected", "unexpected Stars payment payload/currency/amount")
        await reply(update, t(L, "payment_invalid"))
        return
    charge_id = payment.telegram_payment_charge_id
    if S().has_payment_charge(charge_id):
        await reply(update, t(L, "payment_already_recorded"))
        return
    activated = S().activate_star_subscription(
        uid, charge_id, payment.invoice_payload, payment.currency,
        payment.total_amount, days=QUANT_PRO_DAYS,
    )
    if not activated:
        await reply(update, t(L, "payment_activation_failed"))
        return
    S().log(uid, "subscription_activated", f"quant_pro:{QUANT_PRO_DAYS}d:{payment.total_amount}XTR")
    await reply(update, t(L, "payment_success", days=QUANT_PRO_DAYS))


async def cmd_paysupport(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Telegram's required payment-support route for digital goods and Stars charges."""
    uid = update.effective_user.id
    L = lang_of(uid)
    latest = S().latest_payment_charge(uid)
    if not config.ADMIN_IDS:
        await reply(update, t(L, "support_unavailable"))
        return
    details = " ".join(getattr(ctx, "args", []) or [])[:500]
    charge = latest.get("charge_id", "none") if latest else "none"
    delivered = 0
    for admin_id in config.ADMIN_IDS:
        try:
            await ctx.bot.send_message(
                chat_id=admin_id,
                text=(f"Telegram Stars support request\nuser_id={uid}\n"
                      f"latest_charge={charge}\ndetails={details or 'No additional details supplied.'}")
            )
            delivered += 1
        except Exception:
            log.exception("could not forward Stars support request from user %s", uid)
    await reply(update, t(L, "support_received") if delivered else t(L, "support_unavailable"))


async def cmd_refund(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Admin-only refund of the latest paid Quant Pro Stars charge for a user."""
    admin_id = update.effective_user.id
    if admin_id not in config.ADMIN_IDS:
        await reply(update, t(lang_of(admin_id), "refund_admin_only"))
        return
    args = getattr(ctx, "args", []) or []
    if len(args) != 2:
        await reply(update, t(lang_of(admin_id), "refund_usage"))
        return
    try:
        target_uid = int(args[0])
    except (TypeError, ValueError):
        await reply(update, t(lang_of(admin_id), "refund_usage"))
        return
    charge_id = str(args[1]).strip()
    payment = S().payment_charge(target_uid, charge_id)
    latest = S().latest_payment_charge(target_uid)
    if (not payment or not latest or latest.get("charge_id") != charge_id
            or payment.get("status") != "paid"):
        await reply(update, t(lang_of(admin_id), "refund_not_latest"))
        return
    try:
        refunded = await ctx.bot.refund_star_payment(
            user_id=target_uid, telegram_payment_charge_id=charge_id
        )
    except Exception as exc:
        S().log(target_uid, "refund_error", repr(exc)[:300])
        await reply(update, t(lang_of(admin_id), "refund_failed"))
        return
    if not refunded:
        await reply(update, t(lang_of(admin_id), "refund_failed"))
        return
    try:                                       # stop the monthly renewal too; a one-time charge has none
        await ctx.bot.edit_user_star_subscription(
            user_id=target_uid, telegram_payment_charge_id=charge_id, is_canceled=True)
    except Exception as exc:
        S().log(target_uid, "subscription_cancel_note", repr(exc)[:200])
    marked = S().mark_payment_refunded(target_uid, charge_id)
    if not marked:
        S().log(target_uid, "refund_reconciliation", f"Telegram refund succeeded but local record needs review: {charge_id}")
        await reply(update, t(lang_of(admin_id), "refund_manual_review"))
        return
    S().log(target_uid, "subscription_refunded", charge_id)
    try:
        await ctx.bot.send_message(chat_id=target_uid, text=t(lang_of(target_uid), "refund_user_notice"))
    except Exception:
        log.warning("Stars refund completed but user %s could not be notified", target_uid)
    await reply(update, t(lang_of(admin_id), "refund_success", uid=target_uid))


async def cmd_analytics(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    if not plan.has_pro(S(), uid):
        await cmd_plans(update, ctx)
        return

    import analytics as quant_analytics
    rows = S().closed_positions(uid, None, mode=S().user(uid)["mode"])
    report = quant_analytics.summarize(rows, float(S().user(uid)["amount"] or 0.0))
    grouped = report["by_strategy"]
    lines = [
        t(L, "analytics_title"),
        t(L, "analytics_counts", n=report["trades"], wins=report["wins"],
          losses=report["losses"], win_rate=report["win_rate"] * 100),
        t(L, "analytics_profit", pnl=report["net_pnl"], expectancy=report["expectancy"],
          pf=_fmt_pf(report["profit_factor"])),
        t(L, "analytics_drawdown", amount=report["max_drawdown"],
          pct=report["max_drawdown_pct"], streak=report["longest_losing_streak"]),
        t(L, "analytics_averages", win=report["average_win"], loss=report["average_loss"]),
        t(L, "analytics_by_strategy"),
    ]
    for name, values in grouped.items():
        lines.append(f"• {labels.method(L, name)}: {values['trades']} | {values['pnl']:+.2f} USDT | PF {_fmt_pf(values['profit_factor'])}")
    lines.append(t(L, "analytics_note"))
    await reply(update, "\n".join(lines), info=True)


async def cmd_losses(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Owner-only loss attribution across isolated live/paper ledgers and forward-paper challengers."""
    uid = update.effective_user.id
    if uid not in config.ADMIN_IDS:
        await reply(update, "هذا التقرير متاح لمالك البوت فقط." if lang_of(uid) == "ar"
                    else "This diagnostic report is available to the bot owner only.", info=True)
        return

    import analytics as quant_analytics
    L = lang_of(uid)
    user = S().user(uid)
    allocation = float(user.get("amount") or 0.0)
    now_ms = int(time.time() * 1000)
    lines = [
        "🔎 تقرير تشخيص الخسائر — سجل حسابك فقط" if L == "ar"
        else "🔎 Loss diagnostics — this account's ledger only",
        f"رأس المال المحدد: {allocation:.2f} USDT | الوضع الحالي: {user.get('mode')} | الاستراتيجية: {user.get('strategy')}" if L == "ar"
        else f"Configured amount: {allocation:.2f} USDT | selected mode: {user.get('mode')} | strategy: {user.get('strategy')}",
        "الأرباح المحققة لا تشمل المراكز المفتوحة؛ صفقات Live تعتمد على تسوية OKX عند توفرها." if L == "ar"
        else "Realized results exclude open positions; Live P&L uses OKX settlement history when available.",
    ]

    for ledger in ("live", "paper"):
        closed = S().closed_positions(uid, None, mode=ledger)
        report = quant_analytics.summarize(closed, allocation)
        label = "حقيقي Live" if ledger == "live" else "ورقي Paper"
        if L != "ar":
            label = "Live" if ledger == "live" else "Paper"
        lines.extend([
            "",
            f"— {label}: {report['trades']} صفقة | صافي {report['net_pnl']:+.3f} USDT | PF {_fmt_pf(report['profit_factor'])}"
            if L == "ar" else
            f"— {label}: {report['trades']} trades | net {report['net_pnl']:+.3f} USDT | PF {_fmt_pf(report['profit_factor'])}",
            f"فوز {report['wins']} / خسارة {report['losses']} | متوسط الصفقة {report['expectancy']:+.3f} | أقصى تراجع محقق {report['max_drawdown_pct']:.2f}%"
            if L == "ar" else
            f"Wins {report['wins']} / losses {report['losses']} | expectancy {report['expectancy']:+.3f} | max realized DD {report['max_drawdown_pct']:.2f}%",
            f"أطول سلسلة خسائر: {report['longest_losing_streak']} | تسويات تقديرية غير مؤكدة: {report['estimated_closes']}"
            if L == "ar" else
            f"Longest losing streak: {report['longest_losing_streak']} | estimated/unconfirmed settlements: {report['estimated_closes']}",
        ])

        for title, key in (
            (("الخسارة حسب الاستراتيجية", "by_strategy") if L == "ar" else ("Loss by strategy", "by_strategy")),
            (("الخسارة حسب العملة", "by_instrument") if L == "ar" else ("Loss by instrument", "by_instrument")),
            (("الخسارة حسب سبب الإغلاق", "by_close_reason") if L == "ar" else ("Loss by close reason", "by_close_reason")),
        ):
            losing = [(name, values) for name, values in report[key].items() if float(values.get("pnl") or 0.0) < 0]
            losing.sort(key=lambda item: float(item[1].get("pnl") or 0.0))
            if losing:
                lines.append(f"{title}:")
                for name, values in losing[:3]:
                    lines.append(f"  • {name}: {values['pnl']:+.3f} USDT / {values['trades']}")

        open_rows = [p for p in S().open_positions(uid) if p.get("mode") == ledger]
        if open_rows:
            lines.append("المراكز المفتوحة (تقدير غير محقق):" if L == "ar" else "Open positions (unrealized estimate):")
            for pos in open_rows[:5]:
                try:
                    price = await marketdata.last_price(pos["inst"])
                    pnl = engine.unrealized(pos, price)
                    stop = float(pos.get("trail_stop") or pos.get("stop") or 0.0)
                    stop_risk = risk.trade_risk_amount(float(pos["notional"]), float(pos["entry"]), stop) if stop > 0 else None
                    extra = f" | خطر الوقف≈{stop_risk:.3f}" if L == "ar" and stop_risk is not None else (
                        f" | stop-risk≈{stop_risk:.3f}" if stop_risk is not None else ""
                    )
                    lines.append(f"  • {pos['strategy']} {pos['inst']} {pos['side']}: {pnl:+.3f} USDT{extra}")
                except Exception:
                    lines.append(f"  • {pos.get('strategy')} {pos.get('inst')}: تعذر تحديث السعر" if L == "ar"
                                 else f"  • {pos.get('strategy')} {pos.get('inst')}: mark price unavailable")

        try:
            patient_state = await patient.summary(S(), marketdata, uid, ledger)
            if patient_state["lots"] or patient_state["sold"]:
                lines.append(
                    f"Patient: {patient_state['lots']} مراكز | مستثمر {patient_state['deployed']:.2f} | غير محقق {patient_state['unrealized']:+.3f} | محقق {patient_state['realized']:+.3f} | أسوأ مركز {patient_state['worst_pct']:.1f}% | أقدم مركز {patient_state['oldest_days']:.0f} يوم"
                    if L == "ar" else
                    f"Patient: {patient_state['lots']} lots | deployed {patient_state['deployed']:.2f} | unrealized {patient_state['unrealized']:+.3f} | realized {patient_state['realized']:+.3f} | worst lot {patient_state['worst_pct']:.1f}% | oldest {patient_state['oldest_days']:.0f}d"
                )
        except Exception as exc:
            lines.append(f"Patient: تعذر قراءة السجل ({str(exc)[:90]})" if L == "ar"
                         else f"Patient: ledger unavailable ({str(exc)[:90]})")

    try:
        learning = engine.trade_learning.report(S(), uid, now_ms)
        lines.append("")
        lines.append("التعلّم من الصفقات المحققة:" if L == "ar" else "Realized-trade learning:")
        for ledger in ("live", "paper"):
            entries = learning.get(ledger, {}).get("strategies", [])
            if entries:
                for item in entries[:5]:
                    lines.append(
                        f"  • {ledger}/{item['strategy']}: n={item['samples']} | PF {_fmt_pf(item['profit_factor'])} | صافي {item['net_pnl_usdt']:+.3f} | معامل مخاطرة {item['risk_scale']:.2f}"
                        if L == "ar" else
                        f"  • {ledger}/{item['strategy']}: n={item['samples']} | PF {_fmt_pf(item['profit_factor'])} | net {item['net_pnl_usdt']:+.3f} | risk scale {item['risk_scale']:.2f}"
                    )
    except Exception as exc:
        lines.append(f"تعذر تقرير التعلم: {str(exc)[:100]}" if L == "ar" else f"Learning report unavailable: {str(exc)[:100]}")

    try:
        execution = engine.execution_guard.report(S(), now_ms)
        execution_rows = execution.get("rows") or []
        lines.append("")
        lines.append("قياس انزلاق التنفيذ من أفضل سعر شراء/بيع إلى التعبئة:" if L == "ar"
                     else "Measured execution slippage from executable top of book to fill:")
        if execution_rows:
            for item in execution_rows[:5]:
                lines.append(
                    f"  • {item['strategy']} / {item['inst']}: n={item['samples']} | median {item['median_bps']:.2f}bps | P90 {item['p90_bps']:.2f}bps | تقليص المخاطرة {item['risk_reduction_pct']}%"
                    if L == "ar" else
                    f"  • {item['strategy']} / {item['inst']}: n={item['samples']} | median {item['median_bps']:.2f}bps | P90 {item['p90_bps']:.2f}bps | risk cut {item['risk_reduction_pct']}%"
                )
        else:
            lines.append("لا توجد 20 تعبئة موثقة لكل سوق/استراتيجية بعد؛ لم يتم اختلاق قياس للانزلاق." if L == "ar"
                         else "Fewer than 20 qualifying fills per strategy/market; no slippage estimate is fabricated.")
    except Exception as exc:
        lines.append(f"تعذر تقرير التنفيذ: {str(exc)[:100]}" if L == "ar" else f"Execution report unavailable: {str(exc)[:100]}")

    try:
        governor = engine.strategy_governor.report(S(), now_ms)
        holdout = governor.get("holdout_2025_2026") or {}
        lines.extend([
            "",
            f"بوابة Pro 4H: {governor.get('status')} | مؤهل تاريخياً: {governor.get('historical_eligible')} | PF فترة 2025–2026: {holdout.get('profit_factor')} | أسباب المنع: {', '.join(governor.get('historical_blockers') or []) or '—'}"
            if L == "ar" else
            f"Pro 4H gate: {governor.get('status')} | historical eligible: {governor.get('historical_eligible')} | 2025–26 PF: {holdout.get('profit_factor')} | blockers: {', '.join(governor.get('historical_blockers') or []) or '—'}",
        ])
    except Exception:
        pass

    try:
        forward = engine.forward_paper.report(S())
        auto = forward.get("auto_full") or {}
        lines.append(
            f"اختبار Auto الورقي المستقل: {auto.get('closed_trades', 0)} صفقة | صافي {float(auto.get('realized_net_pnl_usdt') or 0):+.3f} | PF {_fmt_pf(auto.get('profit_factor'))} | تراجع محقق {float(auto.get('realized_equity_max_drawdown_pct') or 0):.2f}%"
            if L == "ar" else
            f"Independent Auto forward-paper: {auto.get('closed_trades', 0)} trades | net {float(auto.get('realized_net_pnl_usdt') or 0):+.3f} | PF {_fmt_pf(auto.get('profit_factor'))} | realized DD {float(auto.get('realized_equity_max_drawdown_pct') or 0):.2f}%"
        )
    except Exception:
        pass

    lines.append(
        "مهم: التقرير يفصل Live عن Paper ولا يخلطهما. الربح/الخسارة غير المحققة لا تساوي نتيجة تسوية نهائية."
        if L == "ar" else
        "Live and Paper are isolated. Unrealized P&L is not a settled result."
    )
    await reply(update, "\n".join(lines)[:3900], info=True)


def _signal_scan_summary(L: str) -> str:
    """Human-readable view of the latest global scan; never exposes user or account data."""
    try:
        raw = S().meta_get("signal_scan_diag")
        if not raw:
            return ""
        scan = json.loads(raw)
        ts_ms = int(scan.get("ts_ms") or 0)
        if ts_ms <= 0:
            return ""
        age = max(0.0, time.time() - ts_ms / 1000.0)
        elapsed = float(scan.get("elapsed_ms") or 0.0)
        totals = scan.get("totals") or {}
        checked = int(totals.get("checked") or 0)
        signals = int(totals.get("signals") or 0)
        blocked = int(totals.get("blocked") or 0)
        errors = int(totals.get("errors") or 0)
        no_signal = int(totals.get("no_signal") or 0)
        no_data = int(totals.get("no_data") or 0)
        stale = int(totals.get("stale") or 0)
        if L == "ar":
            lines = [
                f"آخر مسح للسوق: {_ago(L, age)}، مدة الفحص {elapsed:.0f} ms.",
                f"إجمالي فحوص الاستراتيجيات/الأصول: {checked} | إشارات اجتازت فلاتر السوق: {signals} | رفضها فلتر السوق: {blocked}.",
                f"لم تتحقق شروط الدخول: {no_signal} | بيانات غير متاحة: {no_data} | شموع قديمة: {stale} | أخطاء: {errors}.",
            ]
            names = {
                "trend": "الاتجاه", "momentum": "الزخم اليومي", "momentum4h": "Pro أربع ساعات", "breakout4h": "اختراق 4 ساعات", "deepdip": "صيّاد الانهيار", "wgrid": "شبكة العطلة", "breakout_alt": "اختراق العملات الأخرى", "volume4h": "اختراق الحجم", "momentum_x": "الزخم القوي (إشارة)", "trend_x": "الاتجاه المفلتر (إشارة)",
                "lottery": "اختراق العملات", "grid": "الشبكة القصيرة", "copy": "نسخ المتداولين",
            }
            reasons = {
                "derivatives_context_invalid": "بيانات المشتقات غير مكتملة",
                "spread_too_wide": "الفارق السعري واسع",
                "orderbook_depth_too_thin": "عمق دفتر الأوامر منخفض",
                "orderbook_depth_invalid": "بيانات عمق دفتر الأوامر غير صالحة",
                "open_interest_history_warming": "سجل الفائدة المفتوحة لم يكتمل",
                "long_funding_crowded": "تمويل الشراء مزدحم",
                "short_funding_crowded": "تمويل البيع مزدحم",
                "open_interest_unwind": "انخفاض حاد في الفائدة المفتوحة",
                "adverse_order_flow": "تدفق الأوامر يعاكس الصفقة",
                "market_context_unavailable": "تعذر جلب بيانات المشتقات",
                "scan_error": "خطأ في جلب بيانات أو فحص أصل",
                "copy_scan_error": "خطأ في جلب إشارات المتداولين",
            }
        else:
            lines = [
                f"Latest market scan: {_ago(L, age)}; duration {elapsed:.0f} ms.",
                f"Strategy/instrument checks: {checked} | signals passing market filters: {signals} | rejected by market filters: {blocked}.",
                f"No setup: {no_signal} | missing data: {no_data} | stale candles: {stale} | errors: {errors}.",
            ]
            names = {
                "trend": "Trend", "momentum": "Daily momentum", "momentum4h": "Pro 4H", "breakout4h": "4H breakout", "deepdip": "Crash catcher", "wgrid": "Weekend grid", "breakout_alt": "Alt-coin breakout", "volume4h": "Volume breakout", "momentum_x": "Strong momentum (signal)", "trend_x": "Filtered trend (signal)",
                "lottery": "Meme breakout", "grid": "Short grid", "copy": "Copy traders",
            }
            reasons = {
                "derivatives_context_invalid": "incomplete derivatives context",
                "spread_too_wide": "spread too wide",
                "orderbook_depth_too_thin": "insufficient order-book depth",
                "orderbook_depth_invalid": "invalid order-book depth",
                "open_interest_history_warming": "open-interest history warming",
                "long_funding_crowded": "crowded long funding",
                "short_funding_crowded": "crowded short funding",
                "open_interest_unwind": "sharp open-interest unwind",
                "adverse_order_flow": "adverse order flow",
                "market_context_unavailable": "derivatives context unavailable",
                "scan_error": "market-data/scan error",
                "copy_scan_error": "copy-trader scan error",
            }

        if age > max(3 * config.ENGINE_INTERVAL, 180):
            lines.append("تنبيه: بيانات المسح قديمة؛ افحص نبض المحرك." if L == "ar"
                         else "Warning: scan data is stale; check the engine heartbeat.")
        strategies = scan.get("strategies") or {}
        for sid, stats in strategies.items():
            if not isinstance(stats, dict):
                continue
            n = int(stats.get("checked") or 0)
            if not n:
                continue
            fields = (
                int(stats.get("signals") or 0), int(stats.get("no_signal") or 0),
                int(stats.get("blocked") or 0), int(stats.get("no_data") or 0),
                int(stats.get("stale") or 0), int(stats.get("errors") or 0),
            )
            label = names.get(sid) or (t(L, "name_" + sid) if sid in risk.EXPANSION_METHODS else sid)
            if L == "ar":
                lines.append(
                    f"• {label}: فُحص {n} | إشارات {fields[0]} | شروط غير متحققة {fields[1]} | "
                    f"رفض {fields[2]} | بيانات مفقودة {fields[3]} | قديمة {fields[4]} | أخطاء {fields[5]}"
                )
            else:
                lines.append(
                    f"• {label}: checked {n} | signals {fields[0]} | no setup {fields[1]} | "
                    f"blocked {fields[2]} | no data {fields[3]} | stale {fields[4]} | errors {fields[5]}"
                )
        copy_stats = scan.get("copy") or {}
        if int(copy_stats.get("checked") or 0):
            copy_signals = int(copy_stats.get("signals") or 0)
            copy_blocked = int(copy_stats.get("blocked") or 0)
            copy_errors = int(copy_stats.get("errors") or 0)
            lines.append(
                f"• {'نسخ المتداولين' if L == 'ar' else 'Copy traders'}: "
                + (f"إشارات {copy_signals} | رفض {copy_blocked} | أخطاء {copy_errors}"
                   if L == "ar" else f"signals {copy_signals} | blocked {copy_blocked} | errors {copy_errors}")
            )
        blocked_reasons = scan.get("blocked_reasons") or {}
        if blocked_reasons:
            top = sorted(blocked_reasons.items(), key=lambda item: int(item[1] or 0), reverse=True)[:4]
            if L == "ar":
                lines.append("أكثر أسباب الرفض: " + "، ".join(
                    f"{reasons.get(str(k), str(k))} ({int(v)})" for k, v in top
                ))
            else:
                lines.append("Top rejection reasons: " + ", ".join(
                    f"{reasons.get(str(k), str(k))} ({int(v)})" for k, v in top
                ))
        return "\n".join(lines)
    except Exception:
        log.exception("could not render signal scan diagnostics")
        return ""


async def cmd_why(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    d = S().user(uid)["last_decision"]
    lines = []
    if d:
        ar, _, en = d.partition("|||")
        lines.append(t(L, "why_title") + "\n" + (ar if L == "ar" else en))
    else:
        lines.append(t(L, "why_none"))
    scan = _signal_scan_summary(L)
    if scan:
        lines.append(scan)
    await reply(update, "\n\n".join(lines), info=True)


async def cmd_forward(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Owner-only readout of paper portfolios, research gates and recovery-exit data."""
    uid = update.effective_user.id
    L = lang_of(uid)
    if uid not in config.ADMIN_IDS:
        await reply(update, "هذا التقرير مخصص للمالك فقط." if L == "ar" else "This report is owner-only.", info=True)
        return

    now_ms = int(time.time() * 1000)
    from forward_paper import report as paper_report
    books = paper_report(S())
    try:
        from exit_ml_forward import report as exit_report
        exit_data = exit_report(S(), now_ms)
    except Exception:
        log.exception("could not read recovery-exit research status")
        exit_data = {"paper_only": True, "live_model_enabled": False, "pending_samples": 0,
                     "settled_samples": 0, "invalid_samples": 0, "stale": True}
    try:
        from strategy_governor import report as promotion_report
        promotion = promotion_report(S(), now_ms)
    except Exception:
        log.exception("could not read strategy promotion status")
        promotion = {"status": "disabled", "historical_eligible": False,
                     "historical_blockers": ["promotion_status_unavailable"],
                     "decision_reason_details": ["promotion_status_unavailable"]}

    labels = {"auto_ohlcv": "Auto OHLCV", "trend_only": "Trend-only", "pro_4h": "Pro 4H"}

    def number(value, places=2):
        try:
            value = float(value)
            return f"{value:.{places}f}" if math.isfinite(value) else "∞" if value > 0 else "—"
        except (TypeError, ValueError):
            return "—"

    def profit_factor(value):
        return "∞" if value in ("inf", "∞") else number(value)

    def explanation(code):
        known = {
            "2025_2026_holdout_profit_factor_at_least_1_30": "معيار PF لنافذة 2025–2026 أقل من 1.30" if L == "ar" else "2025–2026 holdout PF is below 1.30",
            "historical_gate_not_passed": "لم يجتز التأهيل التاريخي" if L == "ar" else "Historical gate not passed",
            "historical_policy_stale": "سياسة البحث التاريخي قديمة" if L == "ar" else "Historical policy is stale",
            "forward_sample_below_100_closed_trades": "عينة الاختبار الورقي أقل من 100 صفقة" if L == "ar" else "Fewer than 100 forward-paper trades",
            "forward_100_profit_factor_below_1_30": "PF للعينة الورقية أقل من 1.30" if L == "ar" else "Forward-paper PF below 1.30",
            "forward_100_net_pnl_not_positive": "صافي العينة الورقية غير موجب" if L == "ar" else "Forward-paper net P&L is not positive",
            "forward_100_drawdown_above_10_pct": "تراجع العينة الورقية تجاوز 10%" if L == "ar" else "Forward-paper drawdown exceeds 10%",
            "recent_sample_below_50_closed_trades": "العينة الحديثة أقل من 50 صفقة" if L == "ar" else "Fewer than 50 recent trades",
            "recent_50_profit_factor_below_1_10": "PF للصفقات الحديثة أقل من 1.10" if L == "ar" else "Recent-50 PF below 1.10",
            "recent_50_net_pnl_not_positive": "صافي الصفقات الحديثة غير موجب" if L == "ar" else "Recent-50 net P&L is not positive",
            "lifetime_sample_below_100_closed_trades": "السجل التراكمي أقل من 100 صفقة" if L == "ar" else "Lifetime sample below 100 trades",
            "lifetime_net_pnl_not_positive": "صافي السجل التراكمي غير موجب" if L == "ar" else "Lifetime net P&L is not positive",
            "lifetime_profit_factor_below_1_15": "PF التراكمي أقل من 1.15" if L == "ar" else "Lifetime PF below 1.15",
            "lifetime_realized_drawdown_above_12_pct": "التراجع المحقق تجاوز 12%" if L == "ar" else "Realized drawdown exceeds 12%",
            "lifetime_marked_equity_drawdown_above_12_pct": "التراجع بالقيمة السوقية تجاوز 12%" if L == "ar" else "Marked-equity drawdown exceeds 12%",
            "decision_missing_or_stale": "قرار الحاكم مفقود أو قديم" if L == "ar" else "Governor decision is missing or stale",
            "evidence_audit_persistence_failed": "تعذر حفظ سجل تدقيق القرار" if L == "ar" else "Decision audit could not be persisted",
            "promotion_status_unavailable": "تعذر قراءة حالة التأهيل" if L == "ar" else "Promotion status unavailable",
        }
        return known.get(str(code), str(code).replace("_", " "))

    if L == "ar":
        lines = ["تقرير الاختبار الورقي — محاكاة افتراضية فقط؛ لا توجد أوامر حقيقية."]
        for key in ("auto_ohlcv", "trend_only", "pro_4h"):
            row = books.get(key, {})
            unrealized = row.get("unrealized_pnl_usdt")
            unrealized_text = "—" if unrealized is None else f"{number(unrealized)} USDT"
            lines.append(
                f"{labels[key]}: مغلقة {row.get('closed_trades', 0)} | مفتوحة {row.get('open_positions', 0)} | "
                f"صافي محقق {number(row.get('realized_net_pnl_usdt'))} USDT | عائم {unrealized_text} | "
                f"عائد {number(row.get('realized_return_pct'))}% | PF {profit_factor(row.get('profit_factor'))} | "
                f"تراجع محقق {number(row.get('realized_equity_max_drawdown_pct'))}% | "
                f"أقصى تراجع سوقي {number(row.get('max_marked_equity_drawdown_pct'))}%"
            )
        lines.append("كل دفتر يبدأ بتخصيص افتراضي مستقل قدره 1,000 USDT؛ هذه ليست نتائج حساب OKX.")
        state = promotion.get("status", "disabled")
        state_text = {"promoted": "معتمدة بعد اجتياز البوابات", "probation": "تحت المراقبة — سقف الحصة 5%", "disabled": "غير مفعّلة"}.get(state, "غير مفعّلة")
        holdout = promotion.get("holdout_2025_2026") or {}
        lines.extend([
            "",
            "بوابة استراتيجية Pro 4H:",
            f"الحالة: {state_text} | التأهيل التاريخي: {'اجتاز' if promotion.get('historical_eligible') else 'لم يجتز'}",
            f"نافذة 2025–2026: {holdout.get('trades', 0)} صفقة | PF {profit_factor(holdout.get('profit_factor'))} | عائد {number(holdout.get('return_pct'))}%",
        ])
        blockers = promotion.get("historical_blockers") or []
        if blockers:
            lines.append("عوائق التأهيل: " + "؛ ".join(explanation(x) for x in blockers[:3]))
        details = promotion.get("decision_reason_details") or []
        if details:
            lines.append("ما ينقص الاعتماد الورقي: " + "؛ ".join(explanation(x) for x in details[:4]))
        forward = promotion.get("forward_100") or {}
        recent = promotion.get("recent_50") or {}
        lifetime = promotion.get("lifetime") or {}
        lines.extend([
            f"عينة Pro الورقية: {forward.get('trades', 0)}/100 | PF {profit_factor(forward.get('profit_factor'))} | صافي {number(forward.get('net_pnl_usdt'))} USDT | DD {number(forward.get('max_drawdown_pct'))}%",
            f"آخر 50 صفقة: {recent.get('trades', 0)}/50 | PF {profit_factor(recent.get('profit_factor'))} | صافي {number(recent.get('net_pnl_usdt'))} USDT",
            f"تراكمي Pro الورقي: {lifetime.get('closed_trades', 0)} صفقة | PF {profit_factor(lifetime.get('profit_factor'))} | صافي {number(lifetime.get('net_pnl_usdt'))} USDT",
            "",
            "بيانات أبحاث الخروج الآلي:",
            f"عينات معلّقة {exit_data.get('pending_samples', 0)} | مكتملة {exit_data.get('settled_samples', 0)} | مستبعدة {exit_data.get('invalid_samples', 0)} | التحديث {'حديث' if not exit_data.get('stale', True) else 'قديم أو لم يبدأ'}",
            "نموذج XGBoost مفصول عن قرارات الخروج والأوامر الحقيقية؛ العينات المتعددة للصفقة الواحدة ليست صفقات مستقلة.",
        ])
    else:
        lines = ["Forward paper report — virtual simulation only; no real orders."]
        for key in ("auto_ohlcv", "trend_only", "pro_4h"):
            row = books.get(key, {})
            unrealized = row.get("unrealized_pnl_usdt")
            unrealized_text = "—" if unrealized is None else f"{number(unrealized)} USDT"
            lines.append(
                f"{labels[key]}: closed {row.get('closed_trades', 0)} | open {row.get('open_positions', 0)} | "
                f"realized net {number(row.get('realized_net_pnl_usdt'))} USDT | unrealized {unrealized_text} | "
                f"return {number(row.get('realized_return_pct'))}% | PF {profit_factor(row.get('profit_factor'))} | "
                f"realized DD {number(row.get('realized_equity_max_drawdown_pct'))}% | "
                f"marked DD {number(row.get('max_marked_equity_drawdown_pct'))}%"
            )
        lines.append("Each book has a separate virtual 1,000 USDT allocation; these are not OKX account results.")
        state = promotion.get("status", "disabled")
        state_text = {"promoted": "promoted", "probation": "on probation — maximum 5% sleeve", "disabled": "disabled"}.get(state, "disabled")
        holdout = promotion.get("holdout_2025_2026") or {}
        lines.extend([
            "",
            "Pro 4H strategy gate:",
            f"Status: {state_text} | historical eligibility: {'passed' if promotion.get('historical_eligible') else 'not passed'}",
            f"2025–2026 holdout: {holdout.get('trades', 0)} trades | PF {profit_factor(holdout.get('profit_factor'))} | return {number(holdout.get('return_pct'))}%",
        ])
        blockers = promotion.get("historical_blockers") or []
        if blockers:
            lines.append("Historical blockers: " + "; ".join(explanation(x) for x in blockers[:3]))
        details = promotion.get("decision_reason_details") or []
        if details:
            lines.append("Forward-paper blockers: " + "; ".join(explanation(x) for x in details[:4]))
        forward = promotion.get("forward_100") or {}
        recent = promotion.get("recent_50") or {}
        lifetime = promotion.get("lifetime") or {}
        lines.extend([
            f"Pro forward sample: {forward.get('trades', 0)}/100 | PF {profit_factor(forward.get('profit_factor'))} | net {number(forward.get('net_pnl_usdt'))} USDT | DD {number(forward.get('max_drawdown_pct'))}%",
            f"Recent 50: {recent.get('trades', 0)}/50 | PF {profit_factor(recent.get('profit_factor'))} | net {number(recent.get('net_pnl_usdt'))} USDT",
            f"Lifetime Pro paper: {lifetime.get('closed_trades', 0)} trades | PF {profit_factor(lifetime.get('profit_factor'))} | net {number(lifetime.get('net_pnl_usdt'))} USDT",
            "",
            "Recovery-exit research data:",
            f"Pending {exit_data.get('pending_samples', 0)} | settled {exit_data.get('settled_samples', 0)} | invalid {exit_data.get('invalid_samples', 0)} | freshness: {'fresh' if not exit_data.get('stale', True) else 'stale or not started'}",
            "The XGBoost model is disconnected from live exit decisions and orders; multiple samples from one trade are not independent trades.",
        ])
    try:
        from trade_learning import report as trade_learning_report
        learning_data = trade_learning_report(S(), uid, now_ms)
    except Exception:
        log.exception("could not read realized-trade learning report")
        learning_data = {
            "window_days": 90,
            "minimum_samples": 12,
            "paper": {"strategies": []},
            "live": {"strategies": []},
        }

    learning_names_ar = {
        "trend": "الاتجاه", "lottery": "اختراق الميم", "copy": "نسخ المتداولين",
        "resmom": "الزخم المتبقي", "unlock": "بيع ما قبل الفك", "grid": "الشبكة", "momentum4h": "زخم 4 ساعات", "breakout4h": "اختراق 4 ساعات", "deepdip": "صيّاد الانهيار", "wgrid": "شبكة العطلة", "breakout_alt": "اختراق العملات الأخرى", "volume4h": "اختراق الحجم", "momentum_x": "الزخم القوي (إشارة)", "trend_x": "الاتجاه المفلتر (إشارة)", "indicators": "المؤشرات اليومية", "patient": "صبور الفوري",
    }
    learning_names_en = {
        "trend": "Trend", "lottery": "Meme breakout", "copy": "Copy traders",
        "resmom": "Residual momentum", "unlock": "Pre-unlock short", "grid": "Grid", "momentum4h": "4H momentum", "breakout4h": "4H breakout", "deepdip": "Crash catcher", "wgrid": "Weekend grid", "breakout_alt": "Alt-coin breakout", "volume4h": "Volume breakout", "momentum_x": "Strong momentum (signal)", "trend_x": "Filtered trend (signal)", "indicators": "Daily indicators", "patient": "Patient spot",
    }
    lines.append("")
    if L == "ar":
        lines.append("التعلّم من الصفقات المغلقة — آخر 90 يوماً (الورقي والحقيقي منفصلان):")
        lines.append("التخفيض بعد 12 صفقة؛ إعادة توزيع حصة الفائز تتطلب 20 صفقة وPF ≥ 1.20.")
        ledger_labels = (("paper", "ورقي"), ("live", "حقيقي"))
        names = learning_names_ar
    else:
        lines.append("Closed-trade learning — last 90 days (paper and live ledgers are isolated):")
        lines.append("Risk reductions require 12 trades; winner reallocation requires 20 trades and PF ≥ 1.20.")
        ledger_labels = (("paper", "paper"), ("live", "live"))
        names = learning_names_en
    for ledger_key, ledger_label in ledger_labels:
        rows = (learning_data.get(ledger_key) or {}).get("strategies") or []
        if not rows:
            lines.append(f"{ledger_label}: no settled trades in the window.")
            continue
        for item in rows[:6]:
            sid = str(item.get("strategy") or "—")
            factor = number(item.get("risk_scale"), 2)
            reduction = round(max(0.0, 1.0 - float(item.get("risk_scale") or 1.0)) * 100)
            lines.append(
                f"{ledger_label} {names.get(sid) or (t(L, 'name_' + sid) if sid in risk.EXPANSION_METHODS else sid)}: {item.get('samples', 0)} | "
                f"PF {profit_factor(item.get('profit_factor'))} | win {number(item.get('win_rate_pct'), 0)}% | "
                f"avg {number(item.get('avg_return_pct'), 2)}% | risk x{factor} (-{reduction}%)"
            )

    try:
        from execution_guard import report as execution_report
        execution_quality = execution_report(S(), now_ms)
    except Exception:
        log.exception("could not read execution quality guard report")
        execution_quality = {"rows": []}
    guard_rows = execution_quality.get("rows") or []
    if L == "ar":
        lines.append("")
        lines.append("حاكم جودة التنفيذ — آخر 30 يوماً، مرجع أفضل عرض/طلب:")
        if guard_rows:
            for item in guard_rows[:6]:
                lines.append(
                    f"{item.get('strategy', '—')}/{item.get('inst', '—')}: "
                    f"{item.get('samples', 0)} تنفيذ | وسيط {number(item.get('median_bps'), 1)}bps | "
                    f"P90 {number(item.get('p90_bps'), 1)}bps | تخفيض حجم {item.get('risk_reduction_pct', 0)}%"
                )
        else:
            lines.append("لا توجد عينة 20 تنفيذًا موثوقًا لأي زوج حتى الآن؛ لا يُطبّق أي تخفيض.")
    else:
        lines.append("")
        lines.append("Execution-quality guard — last 30 days, fresh best-bid/ask reference:")
        if guard_rows:
            for item in guard_rows[:6]:
                lines.append(
                    f"{item.get('strategy', '—')}/{item.get('inst', '—')}: "
                    f"{item.get('samples', 0)} fills | median {number(item.get('median_bps'), 1)}bps | "
                    f"P90 {number(item.get('p90_bps'), 1)}bps | size reduction {item.get('risk_reduction_pct', 0)}%"
                )
        else:
            lines.append("No pair has 20 reliable fills yet; no size reduction is applied.")
    await reply(update, "\n".join(lines), info=True)


# ---------- live prices ----------

PRICE_INSTRUMENTS = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "DOGE-USDT-SWAP", "PEPE-USDT-SWAP")
LIVE_REFRESH_SECONDS = 4
LIVE_REFRESH_COUNT = 15            # about one minute of live updates per tap
_live_tasks: dict[int, asyncio.Task] = {}


def _cancel_live(uid: int):
    task = _live_tasks.pop(uid, None)
    if task:
        task.cancel()


async def _prices_text(L: str, draft=None) -> str:
    lines = [t(L, "prices_title")]
    if draft:
        await draft.update("\n".join(lines))
    for inst in PRICE_INSTRUMENTS:
        try:
            tk = await marketdata.ticker(inst)
            chg = (tk["last"] / tk["open24h"] - 1) * 100 if tk["open24h"] else 0.0
            lines.append(f"{inst.replace('-USDT-SWAP', ''):<6} {marketdata.fmt_price(tk['last'])}   {chg:+.2f}%")
        except Exception:
            lines.append(f"{inst.replace('-USDT-SWAP', ''):<6} -")
        if draft:
            await draft.update("\n".join(lines))
    lines.append(t(L, "prices_foot", time=time.strftime("%H:%M:%S", time.gmtime())))
    return "\n".join(lines)


async def _live_loop(bot, uid: int, chat_id: int, message_id: int, L: str):
    try:
        for _ in range(LIVE_REFRESH_COUNT):
            await asyncio.sleep(LIVE_REFRESH_SECONDS)
            marketdata.clear_cache("/api/v5/market/ticker")
            try:
                await bot.edit_message_text(await _prices_text(L), chat_id=chat_id, message_id=message_id)
            except Exception as e:      # "message is not modified" when nothing moved: harmless
                if "not modified" not in str(e).lower():
                    log.warning("live edit failed: %s", e)
    except asyncio.CancelledError:
        pass
    finally:
        _live_tasks.pop(uid, None)


async def cmd_prices(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    marketdata.clear_cache("/api/v5/market/ticker")
    draft = _draft_for(update, ctx)
    msg = await update.effective_message.reply_text(await _prices_text(L, draft))
    if ctx.application is not None and getattr(msg, "message_id", None):     # live updates only where the process stays awake
        _cancel_live(uid)
        _live_tasks[uid] = ctx.application.create_task(_live_loop(ctx.application.bot, uid, update.effective_chat.id, msg.message_id, L))


# ---------- market signal cards (pushed by the bot; one tap opens a stop-protected trade) ----------

def card_text(L: str, c: signals_feed.Card) -> str:
    stop, tp = signals_feed.trade_levels(c.price, c.atr_pct, c.side)
    return t(L, "card", dot="🟢" if c.score > 0 else "🔴", sym=c.base, price=marketdata.fmt_price(c.price), chg=f"{c.chg24:+.1f}",
             label=t(L, "label_" + c.label), rsi=f"{c.rsi:.0f}", stop=marketdata.fmt_price(stop), tp=marketdata.fmt_price(tp))


def card_kb(L: str, c: signals_feed.Card, idx: int) -> InlineKeyboardMarkup:
    go = InlineKeyboardButton(t(L, "btn_long" if c.score > 0 else "btn_short", sym=c.base), callback_data=f"sg:{'L' if c.score > 0 else 'S'}:{c.inst}")
    return InlineKeyboardMarkup([[go], [InlineKeyboardButton(t(L, "btn_next"), callback_data=f"sg:n:{idx + 1}")]])


def make_card_sender(app: Application):
    async def send(uid: int, c: signals_feed.Card, idx: int):
        L = lang_of(uid)
        await app.bot.send_message(uid, card_text(L, c), reply_markup=card_kb(L, c, idx))
    return send


def signal_card(L: str, s) -> tuple[str, InlineKeyboardMarkup]:
    """One strategy signal for a manual-mode user: which strategy, what it says, and the button that opens it."""
    sym = s.inst.split("-")[0]
    price = marketdata.fmt_price(s.entry)
    if s.strategy == "patient":
        text = t(L, "sc_patient", sym=sym, price=price, tp=marketdata.fmt_price(s.tp))
    elif s.strategy == "spotgrid":
        text = t(L, "sc_spotgrid", sym=sym, price=price, tp=marketdata.fmt_price(s.tp))
    elif s.strategy == "grid":
        text = t(L, "sc_grid", sym=sym, price=price, stop=marketdata.fmt_price(s.stop))
    elif s.strategy == "wgrid":
        text = t(L, "sc_wgrid", sym=sym, price=price)
    else:
        text = t(L, "sc_perp", name=t(L, "name_" + s.strategy), side=t(L, "side_" + s.side), sym=sym, price=price,
                 stop=marketdata.fmt_price(s.stop))
    go = InlineKeyboardButton(t(L, "btn_wgrid" if s.strategy == "wgrid" else "btn_long" if s.side == "long" else "btn_short", sym=sym),
                              callback_data=f"ms:{s.strategy}:{s.inst}:{'L' if s.side == 'long' else 'S'}")
    return text, InlineKeyboardMarkup([[go]])


def make_signal_sender(app: Application):
    async def send(uid: int, s):
        text, kb = signal_card(lang_of(uid), s)
        await app.bot.send_message(uid, text, reply_markup=kb)
    return send


async def on_signal_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not consented(uid):
        await cmd_start(update, ctx)
        return
    L = lang_of(uid)
    try:
        _, sid, inst, way = q.data.split(":", 3)
    except ValueError:
        await reply(update, t(L, "old_button"), info=True)
        return
    side = "long" if way == "L" else "short"
    res = await manual.open_signal(S(), marketdata, make_notifier(ctx.application), uid, sid, inst, side)
    S().log(uid, "card_trade", f"{sid} {inst} {side} {res}")
    if res != "ok":
        await reply(update, t(L, {"need_amount": "need_setup", "stale": "card_stale", "already_open": "card_exists",
                                  "auto_mode": "card_auto_mode"}.get(res, "card_blocked")), info=True)


def close_buttons(L: str, positions: list[dict], lots: list[dict]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(t(L, "btn_close_one", inst=p["inst"].split("-")[0], side=t(L, "side_neutral" if p["strategy"] == "wgrid" else "side_" + p["side"])),
                                  callback_data=f"cl:p:{p['id']}")] for p in positions]
    rows += [[InlineKeyboardButton(t(L, "btn_sell_lot", inst=l["inst"].split("-")[0], usdt=f"{float(l.get('cost') or 0):.2f}"),
                                   callback_data=f"cl:l:{l['id']}")] for l in lots]
    return InlineKeyboardMarkup(rows)


async def on_close_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Sell one position or lot: the first tap asks, the second (capital letter) sells."""
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not consented(uid):
        await cmd_start(update, ctx)
        return
    L = lang_of(uid)
    try:
        _, kind, raw = q.data.split(":", 2)
        item = int(raw)
        if kind not in ("p", "l", "P", "Lt"):
            raise ValueError(kind)
    except ValueError:
        await reply(update, t(L, "old_button"), info=True)
        return
    if kind in ("p", "l"):
        yes = InlineKeyboardButton(t(L, "btn_close_yes"), callback_data=f"cl:{'P' if kind == 'p' else 'Lt'}:{item}")
        await q.message.reply_text(t(L, "close_confirm"), reply_markup=InlineKeyboardMarkup([[yes]]))
        return
    notify = make_notifier(ctx.application)
    if kind == "P":
        res = await manual.close_position(S(), marketdata, notify, uid, item)
    else:
        u = S().user(uid)
        try:
            res = await patient.sell_lot(S(), marketdata, u, u["mode"] == "live", item, int(time.time() * 1000))
        except Exception as exc:
            log.warning("lot sell failed for %s: %s", uid, exc)
            res = "pending"
    S().log(uid, "user_close", f"{kind} {item} {res}")
    await reply(update, t(L, "close_" + res), info=True)


async def on_card_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not consented(uid):
        await cmd_start(update, ctx)
        return
    L = lang_of(uid)
    try:
        _, kind, rest = q.data.split(":", 2)
        if kind not in ("n", "L", "S"):
            raise ValueError(kind)
    except ValueError:
        await reply(update, t(L, "old_button"), info=True)
        return
    cards = await signals_feed.scan()
    if kind == "n":
        if not cards:
            await q.message.reply_text(t(L, "card_none"))
            return
        i = int(rest) % len(cards)
        await q.message.reply_text(card_text(L, cards[i]), reply_markup=card_kb(L, cards[i], i))
        return
    side = "long" if kind == "L" else "short"
    c = next((x for x in cards if x.inst == rest and x.side == side), None)
    if c is None:
        await reply(update, t(L, "card_stale"), info=True)
        return
    res = await engine.open_from_card(S(), marketdata, make_notifier(ctx.application), uid, c.inst, side, c.price, c.atr_pct)
    S().log(uid, "card_trade", f"{c.inst} {side} {res}")
    if res != "ok":
        await reply(update, t(L, {"need_amount": "need_setup", "stale": "card_stale", "already_open": "card_exists", "auto_mode": "card_auto_mode"}.get(res, "card_blocked")), info=True)


async def do_feed(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Old keyboards still carry the alerts button: cards now belong to manual mode."""
    await reply(update, t(lang_of(update.effective_user.id), "feed_moved"), info=True)


async def show_auto_methods(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    L = lang_of(update.effective_user.id)
    await reply(update, t(L, "strategy_pick") + "\n\n" + "\n\n".join(t(L, "desc_" + s) for s in AUTO_MENU), strategy_kb(L))


async def show_single_methods(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    L = lang_of(update.effective_user.id)
    singles = [s for s in STRATEGY_IDS if s not in AUTO_MENU]
    await reply(update, t(L, "single_pick") + "\n\n" + "\n\n".join(t(L, "desc_" + s) for s in singles), single_kb(L))


async def cmd_risk(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    u = S().user(uid)
    L = u["lang"]
    if engine.is_auto(u):
        await reply(update, t(L, "risk_auto"), info=True)
    else:
        await reply(update, t(L, "risk_pick", now=t(L, LEVEL_KEYS[engine.user_level(u)])), risk_kb(L))


async def set_risk(update: Update, ctx: ContextTypes.DEFAULT_TYPE, value: str):
    uid = update.effective_user.id
    level = float(value)
    if level not in LEVEL_KEYS:
        return
    S().set(uid, risk_level=level)
    S().log(uid, "risk_level", value)
    await reply(update, t(lang_of(uid), "risk_set", level=t(lang_of(uid), LEVEL_KEYS[level])), main_kb(uid))


# ---------- confirmations and dispatcher ----------

async def ask_panic(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    L = lang_of(update.effective_user.id)
    await reply(update, t(L, "panic_confirm"), confirm_kb(L, "btn_yes_panic"))


async def ask_logout(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    L = lang_of(update.effective_user.id)
    await reply(update, t(L, "logout_confirm"), confirm_kb(L, "btn_yes_logout"))


async def do_toggle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if S().user(update.effective_user.id)["paused"]:
        await cmd_resume(update, ctx)
    else:
        await cmd_pause(update, ctx)


async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = await guard(update)
    if uid is None:
        return
    L = lang_of(uid)
    await reply(update, t(L, "help_text"), info=True)


async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ctx.user_data.pop("await_amount", None)
    ctx.user_data.pop("await_apikey", None)
    await reply(update, t(lang_of(uid), "input_cancelled"))


async def cmd_lang(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    L = lang_of(update.effective_user.id)
    await reply(update, t(L, "lang_pick"), lang_kb(L))


async def do_lang(update: Update, ctx: ContextTypes.DEFAULT_TYPE, code: str):
    S().set(update.effective_user.id, lang=code)
    await show_menu(update, ctx)


HANDLER_TIMEOUT_S = 45
STALE_TAP_SECONDS = 120
PRICE_TIMEOUT_S = 8


async def _say_failed(update: Update, key: str) -> None:
    """A short, honest answer when a request could not be completed. Never raises."""
    try:
        uid = update.effective_user.id
        await update.effective_message.reply_text(t(lang_of(uid), key))
    except Exception:
        log.warning("could not send the failure notice")


async def on_error(update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Global safety net: without it an exception in any handler leaves the user with no reply at all."""
    log.error("unhandled error while handling an update", exc_info=ctx.error)
    if isinstance(update, Update) and update.effective_message is not None and update.effective_user is not None:
        await _say_failed(update, "request_failed")


async def dispatch(update: Update, ctx: ContextTypes.DEFAULT_TYPE, action: str):
    simple = {"home": show_menu, "connect": cmd_connect, "more": cmd_more, "oauth": cmd_oauth, "apikey": cmd_apikey, "binance": cmd_binance, "amount": cmd_amount,
              "help": cmd_help, "strategy": cmd_strategy, "mode": cmd_mode,
              "toggle": do_toggle, "status": cmd_status, "positions": cmd_positions, "report": cmd_report, "why": cmd_why,
              "analytics": cmd_analytics, "plans": cmd_plans, "paysupport": cmd_paysupport,
              "prices": cmd_prices, "feed": do_feed, "risk": cmd_risk, "grp:auto": show_auto_methods, "grp:single": show_single_methods, "activity": cmd_activity, "lang": cmd_lang, "disclaimer": cmd_disclaimer,
              "panic": ask_panic, "logout": ask_logout, "panic_yes": cmd_panic, "logout_yes": cmd_logout,
              "live_yes": do_live_confirm, "chk:login": do_check, "settings": cmd_settings}
    async def run():
        if action in simple:
            await simple[action](update, ctx)
            return
        kind, _, val = action.partition(":")
        if kind == "ntf":
            await do_notify_toggle(update, ctx, val)
        elif kind == "amt":
            await do_amount(update, ctx, val)
        elif kind == "st":
            await do_strategy(update, ctx, val)
        elif kind == "mode":
            await do_mode(update, ctx, val)
        elif kind == "lang":
            await do_lang(update, ctx, val)
        elif kind == "risk":
            await set_risk(update, ctx, val)

    # Telegram updates are handled one after another: one stuck button would silence every later tap. Every action is time-limited
    # and a failure always answers the user (the cause goes to the log).
    try:
        await asyncio.wait_for(run(), HANDLER_TIMEOUT_S)
    except asyncio.TimeoutError:
        log.warning("button action %s timed out after %ss", action, HANDLER_TIMEOUT_S)
        await _say_failed(update, "request_slow")
    except Exception:
        log.exception("button action %s failed", action)
        await _say_failed(update, "request_failed")


async def on_legacy_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Old inline buttons from earlier versions: answer politely (no crash) and show the bottom menu."""
    q = update.callback_query
    uid = q.from_user.id
    try:
        await q.answer(t(lang_of(uid), "old_button"), show_alert=False)
    except Exception:
        pass
    try:
        await q.edit_message_reply_markup(reply_markup=None)
    except Exception:
        pass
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
            await app.bot.send_message(uid, for_exchange(uid, text))          # push messages never re-open a keyboard the user folded away
        except Exception:
            log.warning("notify %s failed", uid)
    return notify


# A redeploy sends SIGTERM: run_polling then stops Telegram and calls _post_stop, which waits for the engine's cycle.
# Keep below stop_grace_period in deploy/okx-bot/docker-compose.yml.
ENGINE_DRAIN_S = 50
_engine: tuple[asyncio.Task, asyncio.Event] | None = None
_bg_tasks: list[asyncio.Task] = []


async def _post_stop(app: Application):
    global _engine
    if ws_feed.ACTIVE:
        ws_feed.ACTIVE.stop()
    while _bg_tasks:
        t = _bg_tasks.pop()
        if not t.done():
            t.cancel()
    if not _engine:
        return
    (task, stop), _engine = _engine, None
    stop.set()
    done, _ = await asyncio.wait({task}, timeout=ENGINE_DRAIN_S)
    if not done:
        log.warning("engine cycle still running after %ss, cancelling", ENGINE_DRAIN_S)
        task.cancel()
    else:
        log.info("engine stopped cleanly")


async def _post_init(app: Application):
    global _engine
    if not config.DEMO_ENABLED:
        retired = S().retire_demo()
        if retired:
            log.info("demo mode removed: %s simulated positions closed", retired)
    if config.HEALTH_PORT and not config.WEBHOOK_URL:
        _bg_tasks.append(asyncio.create_task(_health_server(config.HEALTH_PORT)))
    try:   # keyboard-first bot; commands remain shortcuts for the most common actions
        commands = [
            ("start", "القائمة الرئيسية / Main menu"),
            ("menu", "القائمة / Menu"),
            ("help", "شرح الأزرار / Button guide"),
            ("amount", "تحديد رأس المال / Set allocation"),
            ("status", "حالة البوت / Bot status"),
            ("paysupport", "دعم الدفع / Payment support"),
        ]
        await app.bot.set_my_commands(commands)
        owner = commands + [("forward", "تقرير الاختبار الورقي / Forward paper report"),
                            ("losses", "تشخيص الخسائر / Loss diagnostics")]
        for admin_id in config.ADMIN_IDS:
            await app.bot.set_my_commands(owner, scope=BotCommandScopeChat(admin_id))
    except Exception:
        log.warning("set_my_commands failed")
    if not config.WEBHOOK_URL:   # hosts that stay awake run the engine loop; sleeping hosts use `python tick.py` from a scheduler
        if os.getenv("WS_FEED", "true").strip().lower() == "true":
            ws_feed.ACTIVE = engine.build_feed()
            _bg_tasks.append(asyncio.create_task(ws_feed.ACTIVE.run()))
        stop = asyncio.Event()
        _engine = (asyncio.create_task(engine.run_loop(S(), make_notifier(app), send_card=make_card_sender(app), stop=stop,
                                          send_signal=make_signal_sender(app))), stop)


def build_app() -> Application:
    global store
    store = Store(config.DATA_DIR / "bot.sqlite3")
    app = Application.builder().token(config.TOKEN).concurrent_updates(PerUserProcessor()).post_init(_post_init).post_stop(_post_stop).build()
    for name, fn in [("start", cmd_start), ("disclaimer", cmd_disclaimer), ("connect", cmd_connect), ("amount", cmd_amount),
                     ("help", cmd_help), ("cancel", cmd_cancel),
                     ("mode", cmd_mode), ("status", cmd_status), ("pause", cmd_pause), ("resume", cmd_resume),
                     ("panic", ask_panic), ("logout", ask_logout), ("lang", cmd_lang),
                     ("strategy", cmd_strategy), ("positions", cmd_positions), ("report", cmd_report), ("why", cmd_why),
                     ("prices", cmd_prices), ("activity", cmd_activity), ("analytics", cmd_analytics),
                     ("plans", cmd_plans), ("paysupport", cmd_paysupport), ("refund", cmd_refund),
                     ("forward", cmd_forward), ("losses", cmd_losses), ("menu", show_menu)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(PreCheckoutQueryHandler(on_pre_checkout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, on_successful_payment))
    app.add_handler(CallbackQueryHandler(on_card_button, pattern=r"^sg:"))
    app.add_handler(CallbackQueryHandler(on_signal_button, pattern=r"^ms:"))
    app.add_handler(CallbackQueryHandler(on_close_button, pattern=r"^cl:"))
    app.add_handler(CallbackQueryHandler(on_legacy_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
    return app


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # the Telegram token is part of request URLs: keep it out of logs
    if not config.TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    app = build_app()
    exchanges.set_lookup(lambda uid: S().meta_get(f"exchange:{int(uid)}"))     # nobody is recorded yet: all on OKX
    if config.WEBHOOK_URL:
        if len(config.WEBHOOK_SECRET) < 16:
            raise SystemExit("WEBHOOK_SECRET (16+ chars) is required in webhook mode")
        port = int(os.getenv("PORT", "8080"))
        app.run_webhook(listen="0.0.0.0", port=port, url_path=config.WEBHOOK_SECRET,
                        webhook_url=f"{config.WEBHOOK_URL}/{config.WEBHOOK_SECRET}", secret_token=config.WEBHOOK_SECRET,
                        drop_pending_updates=False)
    else:
        app.run_polling(drop_pending_updates=False)    # a queued Stars renewal must never be discarded


if __name__ == "__main__":
    main()
