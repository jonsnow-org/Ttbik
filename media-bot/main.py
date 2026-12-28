"""Media Download Bot — perks, summary, squads, clone, Mini App feed."""

from __future__ import annotations

import asyncio
import collections
import contextlib
import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram import LabeledPrice, Update
from telegram.error import Conflict, NetworkError, TimedOut
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    PreCheckoutQueryHandler,
    filters,
)

from config import Config
from keyboards import (
    START_GUIDE,
    owner_main_keyboard,
    user_main_keyboard,
    quality_keyboard,
    owner_force_sub_keyboard,
    premium_keyboard,
    user_settings_keyboard,
    notify_settings_keyboard,
    squad_keyboard,
    menu_button_webapp,
    INFO_TEXT,
)
from services.force_sub import require_subscription
from services.rewards import refresh_bonus
from services.downloader import extract_info, download_media, normalize_url, friendly_reason, cleanup_download_directory, extract_first_url, EXTRACT_TIMEOUT
from services.archive import (
    get_cached_file_id,
    store_cache_key,
    archive_and_get_file_id,
    send_from_cache_or_file,
    set_cached_file_id,
)
from services.store import store, persist, load_from_archive, PREMIUM_DAILY_LIMIT
from services.feed import publish_feed_item, find_local, increment_clone, list_unstreamable, replace_file
from services.compress import make_stream_copy, drop_stream_copy
from services.subtitles import youtube_subtitle_text, summarize_points, sample_for_ai, guess_tags
from services.ai import ai_summary
from services.premium import verify_premium_code, sync_premium_grant, refresh_premium
from services import notify_prefs
from services.pending import PendingRequests, split_callback

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
# httpx logs every request URL at INFO, and Telegram URLs contain the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

# Telegram Stars (XTR) price for the $5 premium upgrade (owner spec,
# 2026-09-26) — 100 Stars = $1, same rate the site's own bots use
# (src/lib/starsPayment.ts), so this never credits more than what the owner
# gets back on withdrawal. Paid straight into THIS bot's own Stars balance —
# no provider, no signup, no NEXT_PUBLIC_SITE_URL round trip needed at all,
# unlike the existing /premium <code> flow, which stays untouched for
# whoever already paid by crypto through /service/media-bot-premium.
PREMIUM_STARS_PRICE = 500


def _squad_kb(user_id: int):
    code = store.get_user_squad(user_id)
    members = 0
    if code and code in store.squads:
        members = len(store.squads[code].get("members") or [])
    return squad_keyboard(bool(code), code, members)


cfg = Config.from_env()
# "primary" = the always-on engine (Oracle); anything else = the sleeping backup (Render).
# The Vercel front door sends updates to the primary and only falls back to the backup.
# "lightning" (owner 2026-12-16/18) = the Lightning Studio's copy, the last backup: it never registers at the front door (both slots stay as they are)
# and never moves Telegram's webhook. The site finds it through the public registry (model-endpoints/lightning-media.json) and sends it an update
# only when the primary and the backup did not take it (src/lib/mediaFrontDoor.ts getEngineUrls).
_ROLE = os.environ.get("MEDIA_ENGINE_ROLE", "").strip().lower()
ENGINE_ROLE = _ROLE if _ROLE in ("primary", "lightning") else "backup"
ALWAYS_ON = os.environ.get("MEDIA_ENGINE_ALWAYS_ON", "").strip().lower() in ("1", "true", "yes") or ENGINE_ROLE == "primary"
# Render free tier OOM guard: one active download at a time. A bigger host (Oracle) can raise it.
try:
    _MAX_PARALLEL = max(1, int(os.environ.get("MAX_CONCURRENT_DOWNLOADS", "1")))
except ValueError:
    _MAX_PARALLEL = 1
_dl_lock = asyncio.Semaphore(_MAX_PARALLEL)
# How long a download waits for a free slot ("⏳ في الطابور…") before the old "try again" answer.
try:
    _QUEUE_WAIT = max(5.0, float(os.environ.get("DOWNLOAD_QUEUE_WAIT_SECONDS", "300")))
except ValueError:
    _QUEUE_WAIT = 300.0
# Links waiting for a quality choice, one token per link message (services/pending.py).
_pending = PendingRequests()
_waiting_channel: set[int] = set()
_waiting_squad_join: set[int] = set()
_pending_message_target: dict[int, str] = {}

if cfg.force_sub_channel and not store.force_sub_channels:
    store.force_sub_channels = [cfg.force_sub_channel]
store.mini_app_enabled = True
store.set_share(cfg.owner_id, True)


def _yt_dlp_version() -> str:
    try:
        import yt_dlp
        return yt_dlp.version.__version__
    except Exception as e:
        return f"غير معروف ({e})"


# Webhook mode (owner rule: everything stays on free tiers). On Render's free
# plan the service sleeps after 15 idle minutes; Telegram's webhook POST is
# inbound traffic that wakes it, so the bot only burns instance hours while
# people actually use it. Polling (outbound) never wakes a sleeping service,
# which is why the old version had to keep itself awake 24/7.
WEBHOOK_BASE = (os.environ.get("WEBHOOK_BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
# Derived from the token, so revoking the token also rotates the webhook secret.
_HOOK_SECRET = hashlib.sha256(cfg.bot_token.encode()).hexdigest()[:48]
_HOOK_PATH = f"/tg/{_HOOK_SECRET[:24]}"
_MAX_BODY = 2 * 1024 * 1024
_hook_ready = threading.Event()
_hook_loop: asyncio.AbstractEventLoop | None = None
_hook_app: Application | None = None


# Update ids already handed to the bot in this process. The Vercel front door
# (below) may both forward an update and queue it when it can't confirm
# delivery (e.g. a slow cold start), so replays must be idempotent.
_seen_ids: set[int] = set()
_seen_order: collections.deque[int] = collections.deque()


def _first_time(update_id) -> bool:
    if not isinstance(update_id, int):
        return True
    if update_id in _seen_ids:
        return False
    _seen_ids.add(update_id)
    _seen_order.append(update_id)
    if len(_seen_order) > 5000:
        _seen_ids.discard(_seen_order.popleft())
    return True


async def _enqueue_update(data: dict) -> None:
    assert _hook_app is not None
    if not _first_time(data.get("update_id")):
        return
    update = Update.de_json(data, _hook_app.bot)
    if update:
        await _hook_app.update_queue.put(update)


class _HttpHandler(BaseHTTPRequestHandler):
    def _reply(self, code: int, body: bytes = b"ok") -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._reply(200)

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        if self.path != _HOOK_PATH or self.headers.get("X-Telegram-Bot-Api-Secret-Token") != _HOOK_SECRET:
            self._reply(403, b"forbidden")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > _MAX_BODY:
            self._reply(400, b"bad request")
            return
        try:
            data = json.loads(self.rfile.read(length))
        except Exception:
            self._reply(400, b"bad request")
            return
        # A cold start can deliver the waking request before the bot has
        # finished loading; a non-200 makes Telegram retry it later.
        if not _hook_ready.wait(50) or _hook_loop is None:
            self._reply(503, b"starting")
            return
        asyncio.run_coroutine_threadsafe(_enqueue_update(data), _hook_loop)
        self._reply(200)

    def log_message(self, format, *args):
        return


def _start_http_server() -> None:
    port = int(os.environ.get("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), _HttpHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logger.info("HTTP server listening on port %s", port)


async def _save(bot) -> None:
    await persist(bot, cfg.archive_channel_id)


async def _force_menu_button(bot) -> None:
    try:
        await bot.set_chat_menu_button(menu_button=menu_button_webapp())
    except Exception as e:
        logger.warning("set_chat_menu_button failed: %s", e)


async def _cold_start_notice(update: Update) -> None:
    now = time.time()
    if ALWAYS_ON:  # nothing ever sleeps here, so there is no "waking up" to announce
        store.last_wakeup = now
        return
    if now - store.last_wakeup > 12 * 60:
        if update.message:
            await update.message.reply_text("⏳ محرك البوت يستيقظ من وضع التوفير...\nثوانٍ معدودة ويجهز طلبك 🚀")
    store.last_wakeup = now


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    store.touch_user(user.id)
    await _cold_start_notice(update)
    await _force_menu_button(context.bot)
    args = context.args or []
    if args and args[0].startswith("clone_"):
        item_id = args[0].replace("clone_", "", 1)
        local = find_local(item_id)
        # The site holds the moderation state (a post hidden after it was published is only hidden there),
        # so ask it even when this engine still has the post in its own list.
        remote = await _site_feed_item(item_id, timeout=5.0 if local else 10.0)
        item = remote or local
        if item and (item.get("hidden") or (local or {}).get("hidden")):
            await update.message.reply_text("هذا المنشور غير متاح حالياً.")
            return
        if not item:
            await update.message.reply_text("انتهت صلاحية هذا الملف أو غير موجود. حمّل الرابط من جديد.")
            return
        ok, _ = await send_from_cache_or_file(
            context.bot, update.effective_chat.id, item.get("file_id"), None,
            item.get("media_type") or "video", item.get("title") or "media",
        )
        if ok:
            await increment_clone(item_id)
            await update.message.reply_text("⚡ تم الإرسال فوراً من الكاش.")
        else:
            await update.message.reply_text("❌ تعذر الإرسال.")
        return
    if args and args[0].startswith("msg_"):
        target_id = args[0].replace("msg_", "", 1)
        if target_id.isdigit() and int(target_id) != user.id:
            _pending_message_target[user.id] = target_id
            await update.message.reply_text("✍️ اكتب رسالتك الآن وسأرسلها مباشرة لصاحب المحتوى.")
        else:
            await update.message.reply_text("رابط غير صالح.")
        return
    if user.id == cfg.owner_id:
        store.set_share(user.id, True)
        await update.message.reply_text("👑 لوحة مالك البوت\n\n" + START_GUIDE, reply_markup=owner_main_keyboard())
        return
    ok = await require_subscription(context.bot, user.id, store.force_sub_channels, update.effective_chat.id)
    if not ok:
        return
    await update.message.reply_text(
        f"{START_GUIDE}\n\n{store.perk_label(user.id)}",
        reply_markup=user_main_keyboard(),
    )


async def _site_feed_item(item_id: str, timeout: float = 10.0) -> dict | None:
    """The feed post as the site has it (with its `hidden` flag), or None when the site does not answer."""
    from services.feed import _api_url, _secret
    import httpx
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.put(_api_url(), json={"id": item_id}, headers={"x-feed-secret": _secret()})
            if r.status_code < 400:
                item = (r.json() or {}).get("item")
                return item if isinstance(item, dict) else None
    except Exception:
        pass
    return None


async def pending_message_relay_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    target = _pending_message_target.get(user.id)
    if not target:
        return
    _pending_message_target.pop(user.id, None)
    text = (update.message.text or "").strip()
    if not text:
        await update.message.reply_text("الرسالة فارغة، لم يتم الإرسال.")
        raise ApplicationHandlerStop
    sender = user.first_name or "مستخدم"
    try:
        await context.bot.send_message(chat_id=int(target), text=f"📩 رسالة جديدة من {sender} (عبر تطبيق الوسائط):\n\n{text}")
        await update.message.reply_text("✅ تم إرسال رسالتك.")
    except Exception as e:
        logger.warning("message relay failed: %s", e)
        await update.message.reply_text("❌ تعذر الإرسال — على الأغلب الطرف الآخر لم يبدأ البوت بعد.")
    raise ApplicationHandlerStop


async def restore_flag_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Owner-only: /restore_cancel stops the Oracle auto-restore, /restore_resume allows it again.
    The flag lives on the Oracle host (/state), never in Supabase, so it works while Supabase is down."""
    user = update.effective_user
    if not user or not update.message or user.id != cfg.owner_id:
        return
    cmd = (update.message.text or "").split()[0].lstrip("/").split("@")[0]
    flag = "/state/restore_cancel"
    if not os.path.isdir("/state"):
        await update.message.reply_text("هذه الميزة تعمل على خادم Oracle فقط.")
        return
    try:
        if cmd == "restore_cancel":
            open(flag, "w").close()
            await update.message.reply_text("⛔ أُوقف الاسترجاع الآلي. أرسل /restore_resume لإعادته.")
        else:
            if os.path.exists(flag):
                os.remove(flag)
            await update.message.reply_text("✅ أُعيد تفعيل الاسترجاع الآلي (بشروطه).")
    except Exception as e:
        await update.message.reply_text(f"تعذّر التنفيذ: {e}")


async def _mini_app_stats() -> dict | None:
    """Mini-app user counts from the site (Supabase-backed), or None if unreachable."""
    import httpx
    from services.feed import _api_url

    url = _api_url().rsplit("/api/", 1)[0] + "/api/media-stats"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(url)
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        logger.warning("mini-app stats unavailable: %s", e)
    return None


async def _send_owner_stats(update: Update) -> None:
    s = store.bot_stats(exclude_id=cfg.owner_id)
    m = await _mini_app_stats()
    if m:
        app_block = (
            "\n📱 التطبيق المصغّر (Mini App)\n"
            f"👥 المستخدمون: {m.get('mini_app_users', 0)}\n"
            f"🆕 جدد آخر 24س: {m.get('new_24h', 0)}\n"
            f"🟢 نشطون آخر 24س: {m.get('active_24h', 0)}\n"
            f"⚡ متصلون (15 د): {m.get('online_15m', 0)}\n"
            f"📰 منشورات عامة: {m.get('public_posts', 0)} · ناشرون: {m.get('publishers', 0)}\n"
            f"🔁 إجمالي الاستنساخ: {m.get('total_clones', 0)}\n"
        )
        if m.get("source") == "memory":
            app_block += "⚠️ الأعداد مؤقتة — شغّل supabase/migration_mini_app_users.sql في Supabase لتصبح دقيقة ودائمة.\n"
    else:
        app_block = "\n📱 التطبيق المصغّر: تعذّر جلب الأعداد الآن.\n"
    await update.message.reply_text(
        "📊 لوحة إحصائيات الوسائط\n\n"
        "🤖 البوت (بدون حسابك)\n"
        f"👥 إجمالي المستخدمين: {s['users']}\n"
        f"🆕 منضمّون آخر 24س: {s['new_24h']}\n"
        f"🟢 نشطون آخر 24س: {s['active_24h']}\n"
        f"⚡ متصلون (15 د): {s['online_15m']}\n"
        f"⬇️ إجمالي التحميلات: {s['downloads']}\n"
        f"📥 حمّلوا اليوم: {s['active_downloaders_today']}\n"
        f"🏠 الغرف الخاصة: {s['squads']}\n"
        f"🌐 نشر عام مفعّل: {s['share_public']}\n"
        f"🔐 نشر غرفة مفعّل: {s['share_room']}\n"
        f"📢 قنوات الاشتراك: {s['force_sub']}\n"
        f"💎 مشتركون مدفوعون: {s['premium']}\n"
        + app_block,
        reply_markup=owner_main_keyboard(),
    )


async def refeed_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Owner only: re-encode feed clips the Mini App cannot stream (over 20MB) and point their posts at the smaller copy."""
    if not update.effective_user or update.effective_user.id != cfg.owner_id or not update.message:
        return
    batch = int(os.environ.get("REFEED_BATCH", "4"))
    await update.message.reply_text("🔎 أبحث عن المقاطع الكبيرة في الخلاصة...")
    todo, checked, problems = await list_unstreamable()
    if problems:
        await update.message.reply_text(f"⚠️ فحصت {checked} منشورًا وتعذّر {len(problems)} خطوة:\n" + "\n".join(problems[:4]))
    if not todo:
        if not problems:
            await update.message.reply_text(f"✅ فحصت {checked} منشورًا، وكلها قابلة للتشغيل في التطبيق.")
        return
    await update.message.reply_text(f"وجدت {len(todo)} مقطعًا كبيرًا. سأعالج {min(batch, len(todo))} الآن (أعد /refeed للباقي).")
    fixed = 0
    for it in todo[:batch]:
        if _dl_lock.locked():
            await update.message.reply_text("⏳ تحميل آخر قيد المعالجة، أعد /refeed بعد قليل.")
            break
        result = None
        try:
            async with _dl_lock:
                result, err = await download_media(it["url"], quality="720", media_type="video")
                if not result:
                    await update.message.reply_text(f"⚠️ تعذّر تنزيل {it['id']}: {friendly_reason(err)}")
                    continue
                src = Path(str(result.path))
                copy, dur = await make_stream_copy(src)
                try:
                    if copy is None:
                        await update.message.reply_text(f"⚠️ تعذّر ضغط {it['id']}")
                        continue
                    fid = await archive_and_get_file_id(context.bot, cfg.archive_channel_id, str(copy), it["url"], "video", "720|stream", it.get("title") or "media", downloader_name="refeed", downloader_id=cfg.owner_id)
                    if fid and await replace_file(it, fid, int(dur or 0)):
                        fixed += 1
                    else:
                        await update.message.reply_text(f"⚠️ تعذّر تحديث {it['id']}")
                finally:
                    drop_stream_copy(copy, src)
        except Exception as e:
            logger.exception("refeed failed for %s: %s", it.get("id"), e)
        finally:
            if result is not None:
                cleanup_download_directory(result.path)
    await update.message.reply_text(f"✅ صُلّح {fixed} من {min(batch, len(todo))}. المتبقي: {max(0, len(todo) - batch)}.")


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user and update.effective_user.id == cfg.owner_id and update.message:
        await _send_owner_stats(update)


async def owner_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or update.effective_user.id != cfg.owner_id:
        return
    if not update.message:
        return
    text = (update.message.text or "").strip()
    uid = update.effective_user.id
    if uid in _waiting_channel:
        _waiting_channel.discard(uid)
        msg = store.add_force_channel(text)
        await _save(context.bot)
        await update.message.reply_text(msg, reply_markup=owner_force_sub_keyboard(store.force_sub_channels))
        return
    if text == "📊 إحصائيات":
        await _send_owner_stats(update)
    elif text in ("📢 قنوات الاشتراك", "📢 قناة الاشتراك الإجباري"):
        current = "\n".join(store.force_sub_channels) if store.force_sub_channels else "لا توجد قنوات"
        await update.message.reply_text(f"قنوات الاشتراك الإجباري:\n{current}\n\nحتى قناتين.", reply_markup=owner_force_sub_keyboard(store.force_sub_channels))
    elif text == "⚙️ إعدادات البوت":
        chans = ", ".join(store.force_sub_channels) or "لا"
        await update.message.reply_text(
            f"• الأرشيف: {cfg.archive_channel_id or 'غير محددة'}\n"
            f"• الاشتراك: {chans}\n• Mini-App: مفعّل\n• yt-dlp: {_yt_dlp_version()}"
        )
    elif text == "👥 إدارة المستخدمين":
        s = store.bot_stats(exclude_id=cfg.owner_id)
        await update.message.reply_text(
            f"👥 إدارة مستخدمي البوت\n\nالإجمالي: {s['users']}\nجدد 24س: {s['new_24h']}\nمتصلون: {s['online_15m']}"
        )
    elif text == "💎 الميزات المدفوعة":
        s = store.bot_stats(exclude_id=cfg.owner_id)
        await update.message.reply_text(f"💎 عدد المشتركين في الترقية المدفوعة: {s['premium']}")
    elif text == "ℹ️ معلومات":
        await update.message.reply_text(INFO_TEXT)
    elif (link := extract_first_url(text)):
        await _handle_url(update, context, link)
    else:
        await update.message.reply_text("أرسل رابطاً أو استخدم الأزرار.", reply_markup=owner_main_keyboard())


async def user_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    if update.effective_user.id == cfg.owner_id:
        return
    user = update.effective_user
    store.touch_user(user.id)
    text = (update.message.text or "").strip()
    menu_buttons = ("📥 تحميل وسائط", "⚙️ إعداداتي", "👥 غرفتي", "💎 الترقية المدفوعة", "ℹ️ معلومات", "❓ مساعدة")
    if user.id in _waiting_squad_join and (text in menu_buttons or extract_first_url(text)):
        _waiting_squad_join.discard(user.id)          # they moved on: this is not a room code
    if user.id in _waiting_squad_join:
        _waiting_squad_join.discard(user.id)
        if not (await refresh_premium(store, user.id, context.bot, cfg.archive_channel_id) or user.id == cfg.owner_id):
            await update.message.reply_text("💎 الغرف ميزة مدفوعة.", reply_markup=_squad_kb(user.id))
            return
        msg = store.join_squad(user.id, text)
        await _save(context.bot)
        await update.message.reply_text(msg, reply_markup=_squad_kb(user.id))
        return
    ok = await require_subscription(context.bot, user.id, store.force_sub_channels, update.effective_chat.id)
    if not ok:
        return
    if text == "📥 تحميل وسائط":
        await update.message.reply_text("أرسل الرابط مباشرة وسأعرض الخيارات.")
    elif text == "⚙️ إعداداتي":
        await refresh_premium(store, user.id, context.bot, cfg.archive_channel_id)
        await refresh_bonus(store, user.id)
        code = store.get_user_squad(user.id)
        await update.message.reply_text(
            f"إعداداتك:\n{store.perk_label(user.id)}\n"
            f"اليوم: {store.daily_count(user.id)}/{store.daily_limit(user.id)}\n\n"
            f"الموجز العام: {'تشغيل' if store.get_share_public(user.id) else 'إيقاف'}\n"
            f"نشر الغرفة: {'تشغيل' if store.get_share_room(user.id) else 'إيقاف'}"
            + (f" ({code})" if code else " (لست في غرفة)"),
            reply_markup=user_settings_keyboard(
                store.get_share_public(user.id),
                store.get_share_room(user.id),
                has_squad=bool(code),
            ),
        )
    elif text == "👥 غرفتي":
        code = store.get_user_squad(user.id)
        if code:
            sq = store.squads.get(code) or {}
            members = len(sq.get("members") or [])
            body = (
                f"👥 الغرف الخاصة\n\n✅ أنت داخل الغرفة: `{code}`\n👥 الأعضاء: {members}\n\n"
                f"كيف تعمل؟\n• شارك الرمز `{code}`\n• ينضمون عبر «الانضمام برمز»\n"
                f"• مع «تفعيل نشر الغرفة» تنزيلاتكم لأعضاء الغرفة فقط\n• لإنشاء غرفة جديدة: غادر الحالية أولاً"
            )
        else:
            body = (
                "👥 الغرف الخاصة\n\nلست في غرفة.\n\n"
                "• 💎 إنشاء غرفة (للمشتركين المدفوعين) → رمز دعوة + نشر الغرفة تلقائياً\n"
                "• الانضمام برمز (مدفوع) → تدخل غرفة صديقك\n"
                "• تنزيلات الغرفة لا تظهر في الموجز العام"
            )
        await update.message.reply_text(body, parse_mode="Markdown", reply_markup=_squad_kb(user.id))
    elif text == "💎 الترقية المدفوعة":
        is_prem = await refresh_premium(store, user.id, context.bot, cfg.archive_channel_id)
        await update.message.reply_text(
            _premium_info_text(user.id),
            reply_markup=None if is_prem else premium_keyboard(),
        )
    elif text in ("ℹ️ معلومات", "❓ مساعدة"):
        await update.message.reply_text(INFO_TEXT)
    elif (link := extract_first_url(text)):
        await _handle_url(update, context, link)
    else:
        await update.message.reply_text("أرسل رابطاً أو استخدم الأزرار.", reply_markup=user_main_keyboard())


def _premium_info_text(user_id: int) -> str:
    site = (os.environ.get("NEXT_PUBLIC_SITE_URL") or os.environ.get("SITE_URL") or "https://ttbik-gate.jonsnowx1r.workers.dev").rstrip("/")
    if store.is_premium(user_id):
        return f"💎 الترقية المدفوعة مُفعّلة على حسابك.\nحدك اليومي الحالي: {PREMIUM_DAILY_LIMIT} تحميل."
    return (
        "💎 الترقية المدفوعة\n\n"
        f"• حد يومي أعلى ({PREMIUM_DAILY_LIMIT} تحميل بدل {store.daily_limit(user_id)})\n"
        "• أولوية أعلى في المعالجة\n\n"
        f"⭐ ادفع مباشرة بنجوم تيليجرام ({PREMIUM_STARS_PRICE} نجمة) من الزر أدناه — تفعيل فوري.\n\n"
        "— أو —\n"
        f"1) اطلب الخدمة من: {site}/service/media-bot-premium\n"
        "2) بعد موافقة الإدارة على طلبك، أرسل هنا: /premium ثم رمز طلبك\n"
        "مثال: /premium ABC123"
    )


async def premium_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    store.touch_user(user.id)
    if store.is_premium(user.id):
        await update.message.reply_text(f"💎 الترقية مُفعّلة بالفعل على حسابك.\nحدك اليومي: {PREMIUM_DAILY_LIMIT} تحميل.")
        return
    args = context.args or []
    if not args:
        await update.message.reply_text("استخدم: /premium ثم رمز طلبك، مثال:\n/premium ABC123")
        return
    ok, msg = await verify_premium_code(args[0], user.id)
    if ok:
        store.set_premium(user.id, args[0])
        await persist(context.bot, cfg.archive_channel_id, force=True)
    await update.message.reply_text(msg)


async def _handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE, url: str) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    store.touch_user(user.id)
    is_owner = user.id == cfg.owner_id
    if is_owner:
        store.set_share(user.id, True)
    if not is_owner:
        await refresh_premium(store, user.id, context.bot, cfg.archive_channel_id)
        await refresh_bonus(store, user.id)
    allowed, limit_msg = store.can_download(user.id, is_owner)
    if not allowed:
        await update.message.reply_text(limit_msg)
        return
    status_msg = await update.message.reply_text("⏳ جاري جلب معلومات الرابط...")
    err = ""
    try:
        info, err = await asyncio.wait_for(extract_info(url), timeout=EXTRACT_TIMEOUT + 15)
    except asyncio.TimeoutError:
        info, err = None, "timeout"
    except Exception as e:
        info, err = None, f"{type(e).__name__}: {e}"
    if not info:
        detail = f"\n\n🔧 {err[:200]}" if err and is_owner else ""
        await status_msg.edit_text("❌ تعذر قراءة الرابط.\nجرّب رابطاً مباشراً." + detail)
        return
    is_yt = "youtube" in (info.extractor or "").lower() or "youtu" in url.lower()
    tok = _pending.add(user.id, url, {"title": info.title, "thumbnail": info.thumbnail, "extractor": info.extractor, "is_youtube": is_yt})
    duration = f"{int(info.duration) // 60}:{int(info.duration) % 60:02d}" if info.duration else "؟"
    await status_msg.edit_text(f"✅ {info.title[:80]}\n⏱ {duration}\n📊 {limit_msg}\n\nاختر الجودة:", reply_markup=quality_keyboard(show_summary=is_yt, token=tok, promo=True))


NOTIFY_PAID_TEXT = (
    "💎 إيقاف إشعارات البوت ميزة مدفوعة.\n"
    "الإشعارات داخل التطبيق المصغّر تبقى دائماً. فعّل الترقية المدفوعة لتتحكم بما يصلك هنا."
)


def _notify_menu_text(data: dict, paid: bool) -> str:
    lines = ["🔔 إشعاراتي في البوت", ""]
    for t in data.get("types", []):
        lines.append(f"{'🔔' if t.get('on') else '🔕'} {t.get('label')}")
    lines.append("")
    lines.append("اضغط على نوع لتشغيله أو إيقافه." if paid else "اضغط على نوع لتجربة إيقافه 💎 (الإيقاف للمشتركين المدفوعين).")
    return "\n".join(lines)


async def notify_callbacks(query, context, data: str) -> None:
    """The 🔕 / ⚙️ buttons under every notification and the 🔔 settings menu (callback data: mn:<action>[:<type>])."""
    user_id = query.from_user.id
    paid = store.is_premium(user_id) or user_id == cfg.owner_id
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else "menu"
    ntype = parts[2] if len(parts) > 2 else "all"

    async def show_menu(edit: bool) -> None:
        res = await notify_prefs.call(user_id, "get")
        if not res or not res.get("ok"):
            await query.answer("تعذّر الوصول للإعدادات الآن، حاول بعد قليل.", show_alert=True)
            return
        text = _notify_menu_text(res, paid)
        kb = notify_settings_keyboard(res.get("types", []), paid, bool(res.get("pushOff")))
        await query.answer()
        if edit:
            await query.edit_message_text(text, reply_markup=kb)
        else:
            await context.bot.send_message(chat_id=query.message.chat_id, text=text, reply_markup=kb)

    if action == "menu":
        # opened from a notification: send a new message so the notification itself stays
        is_menu_msg = (query.message.text or "").startswith("🔔 إشعاراتي")
        await show_menu(edit=is_menu_msg)
        return

    if action == "tog":
        res = await notify_prefs.call(user_id, "get")
        if not res or not res.get("ok"):
            await query.answer("تعذّر الوصول للإعدادات الآن.", show_alert=True)
            return
        on = any(t.get("type") == ntype and t.get("on") for t in res.get("types", []))
        action = "off" if on else "on"

    if action == "off" and not paid:
        await query.answer("💎 ميزة مدفوعة", show_alert=True)
        await context.bot.send_message(chat_id=query.message.chat_id, text=NOTIFY_PAID_TEXT, reply_markup=premium_keyboard())
        return

    res = await notify_prefs.call(user_id, action, ntype, premium=paid)
    if not res or not res.get("ok"):
        if res and res.get("status") == 402:
            await query.answer("💎 ميزة مدفوعة", show_alert=True)
            await context.bot.send_message(chat_id=query.message.chat_id, text=NOTIFY_PAID_TEXT, reply_markup=premium_keyboard())
        else:
            await query.answer("تعذّر الحفظ الآن، حاول بعد قليل.", show_alert=True)
        return
    label = "كل الإشعارات" if ntype == "all" else notify_prefs.TYPE_LABELS.get(ntype, ntype)
    await query.answer(("🔕 أُوقف: " if action == "off" else "🔔 عاد: ") + label)
    if (query.message.text or "").startswith("🔔 إشعاراتي"):
        await query.edit_message_text(_notify_menu_text(res, paid), reply_markup=notify_settings_keyboard(res.get("types", []), paid, bool(res.get("pushOff"))))
    else:
        # under a notification: swap the stop button for an undo button
        undo = "mn:on:" + ntype
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        rows = []
        try:
            rows = [list(r) for r in (query.message.reply_markup.inline_keyboard if query.message.reply_markup else [])][:1]
        except Exception:
            rows = []
        rows.append([InlineKeyboardButton(("🔔 إعادة تشغيل: " if action == "off" else "🔕 إيقاف: ") + label, callback_data=("mn:on:" if action == "off" else "mn:off:") + ntype),
                     InlineKeyboardButton("⚙️ الإشعارات", callback_data="mn:menu")])
        try:
            await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup(rows))
        except Exception:
            pass


async def notifications_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    paid = store.is_premium(user.id) or user.id == cfg.owner_id
    res = await notify_prefs.call(user.id, "get")
    if not res or not res.get("ok"):
        await update.message.reply_text("تعذّر الوصول للإعدادات الآن، حاول بعد قليل.")
        return
    await update.message.reply_text(_notify_menu_text(res, paid), reply_markup=notify_settings_keyboard(res.get("types", []), paid, bool(res.get("pushOff"))))


async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user:
        return
    if (query.data or "").startswith("mn:"):
        await notify_callbacks(query, context, query.data or "")   # answers the query itself, exactly once
        return
    if query.data == "premium_stars_buy" and store.is_premium(query.from_user.id):
        # a callback can be answered once: this alert has to be that answer, not a second call after the generic one
        await query.answer("الترقية مفعّلة بالفعل.", show_alert=True)
        return
    await query.answer()
    data = query.data or ""
    user_id = query.from_user.id
    from_user = query.from_user
    is_owner = user_id == cfg.owner_id

    if data == "close_msg":
        await query.edit_message_text("تم.")
        return
    if data == "perk_info":
        code = store.get_user_squad(user_id)
        await query.edit_message_text(
            "🎁 نظام التحفيز:\n• بدون مشاركة: حد أساسي\n• موجز عام: للجميع + حد أعلى\n• غرفة خاصة: لأعضاء غرفتك + حد أعلى\n• يمكن تفعيل الاثنين معاً",
            reply_markup=user_settings_keyboard(store.get_share_public(user_id), store.get_share_room(user_id), has_squad=bool(code)),
        )
        return
    if data == "check_sub":
        ok = await require_subscription(context.bot, user_id, store.force_sub_channels, query.message.chat_id)
        if ok:
            await query.edit_message_text("✅ تم التحقق. أرسل الرابط الآن.")
        return
    if data == "premium_stars_buy":
        await context.bot.send_invoice(
            chat_id=query.message.chat_id,
            title="💎 ترقية بوت الوسائط",
            description=f"رفع حدك اليومي إلى {PREMIUM_DAILY_LIMIT} تحميل وأولوية أعلى في المعالجة.",
            payload="media_premium_stars",
            currency="XTR",
            prices=[LabeledPrice("ترقية بريميوم", PREMIUM_STARS_PRICE)],
        )
        return
    if data in ("toggle_share_feed", "share_public_toggle"):
        if store.get_share_public(user_id) and not (store.is_premium(user_id) or is_owner):
            await query.edit_message_text(
                "💎 إيقاف النشر في الموجز العام ميزة مدفوعة.\nفعّل الترقية المدفوعة (💎 الترقية المدفوعة) لتتحكم بما يُنشر.",
                reply_markup=user_settings_keyboard(True, store.get_share_room(user_id), has_squad=bool(store.get_user_squad(user_id))),
            )
            return
        new_val = not store.get_share_public(user_id)
        store.set_share(user_id, new_val)
        await _save(context.bot)
        code = store.get_user_squad(user_id)
        note = f"✅ الموجز العام: تشغيل\n{store.perk_label(user_id)}" if new_val else f"تم إيقاف الموجز العام.\n{store.perk_label(user_id)}"
        await query.edit_message_text(note, reply_markup=user_settings_keyboard(store.get_share_public(user_id), store.get_share_room(user_id), has_squad=bool(code)))
        return
    if data == "share_room_toggle":
        code = store.get_user_squad(user_id)
        if not code:
            await query.edit_message_text("لست في غرفة. أنشئ غرفة أولاً.", reply_markup=user_settings_keyboard(store.get_share_public(user_id), False, has_squad=False))
            return
        new_val = not store.get_share_room(user_id)
        store.set_share_room(user_id, new_val)
        await _save(context.bot)
        note = (
            f"🏠 نشر الغرفة ({code}): تشغيل\nالتنزيلات لأعضاء الغرفة فقط.\n{store.perk_label(user_id)}"
            if new_val
            else f"تم إيقاف نشر الغرفة.\n{store.perk_label(user_id)}"
        )
        await query.edit_message_text(note, reply_markup=user_settings_keyboard(store.get_share_public(user_id), store.get_share_room(user_id), has_squad=True))
        return
    if data == "share_off":
        if not (store.is_premium(user_id) or is_owner):
            await query.edit_message_text(
                "💎 إيقاف النشر العام ميزة مدفوعة.",
                reply_markup=user_settings_keyboard(True, store.get_share_room(user_id), has_squad=bool(store.get_user_squad(user_id))),
            )
            return
        store.set_share(user_id, False)
        store.set_share_room(user_id, False)
        await _save(context.bot)
        code = store.get_user_squad(user_id)
        await query.edit_message_text("⏹ تم إيقاف كل النشر.", reply_markup=user_settings_keyboard(False, False, has_squad=bool(code)))
        return

    if data == "squad_create":
        if store.get_user_squad(user_id):
            await query.edit_message_text("أنت بالفعل في غرفة.\nغادرها أولاً.", reply_markup=_squad_kb(user_id))
            return
        if not (store.is_premium(user_id) or user_id == cfg.owner_id):
            await query.edit_message_text(
                "💎 الغرف الخاصة (إنشاءً وانضماماً) ميزة مدفوعة.\n\nلإنشاء غرفتك أو الانضمام إلى غرفة صديق برمزه فعّل الترقية المدفوعة (💎 الترقية المدفوعة).",
                reply_markup=_squad_kb(user_id),
            )
            return
        code = store.create_squad(user_id)
        await _save(context.bot)
        await query.edit_message_text(
            f"✅ تم إنشاء غرفتك\n\nرمز: `{code}`\n\nتم تفعيل «نشر الغرفة» تلقائياً.\nيمكنك من الإعدادات تفعيل الموجز العام أيضاً أو إيقاف نشر الغرفة.",
            parse_mode="Markdown",
            reply_markup=_squad_kb(user_id),
        )
        return
    if data == "squad_info":
        code = store.get_user_squad(user_id)
        if not code:
            await query.edit_message_text("لست في غرفة.", reply_markup=_squad_kb(user_id))
            return
        sq = store.squads.get(code) or {}
        members = len(sq.get("members") or [])
        room_on = store.get_share_room(user_id)
        await query.edit_message_text(
            f"📋 غرفتك `{code}`\n👥 {members} أعضاء\n🏠 نشر الغرفة: {'تشغيل' if room_on else 'إيقاف'}\n\nالتنزيلات مع نشر الغرفة تظهر للأعضاء فقط وليس في الموجز العام.",
            parse_mode="Markdown",
            reply_markup=_squad_kb(user_id),
        )
        return
    if data == "squad_join":
        if not (store.is_premium(user_id) or is_owner):
            await query.edit_message_text(
                "💎 الغرف الخاصة (إنشاءً وانضماماً) ميزة مدفوعة.\nفعّل الترقية المدفوعة (💎 الترقية المدفوعة) لاستخدامها.",
                reply_markup=_squad_kb(user_id),
            )
            return
        _waiting_squad_join.add(user_id)
        await query.edit_message_text("🔑 أرسل رمز الغرفة الآن\nمثال: `8A038B`", parse_mode="Markdown")
        return
    if data == "squad_leave":
        msg = store.leave_squad(user_id)
        await _save(context.bot)
        await query.edit_message_text(f"{msg}\n\nيمكنك إنشاء غرفة جديدة.", reply_markup=_squad_kb(user_id))
        return

    if is_owner:
        if data == "owner_add_force_sub":
            if len(store.force_sub_channels) >= 2:
                await query.edit_message_text("الحد الأقصى قناتان.")
                return
            _waiting_channel.add(user_id)
            await query.edit_message_text("أرسل يوزر القناة أو آيديها.")
            return
        if data == "owner_clear_force_sub":
            await query.edit_message_text(store.clear_force_channels())
            await _save(context.bot)
            return
        if data.startswith("owner_del_force_"):
            try:
                idx = int(data.rsplit("_", 1)[-1])
                ch = store.force_sub_channels[idx]
                store.remove_force_channel(ch)
                await _save(context.bot)
                await query.edit_message_text(f"تم حذف {ch}", reply_markup=owner_force_sub_keyboard(store.force_sub_channels))
            except Exception:
                await query.edit_message_text("تعذر الحذف.")
            return

    # quality buttons carry the token of their own link ("dl_720:ab12cd34"); old buttons without it use the last link
    token: str | None = None
    if data.startswith("dl_"):
        data, token = split_callback(data)

    if data == "dl_summary":
        url, _ = _pending.get(user_id, token)
        if not url:
            await query.edit_message_text("انتهت صلاحية الطلب.")
            return
        await query.edit_message_text("🧠 جاري التلخيص...")
        plain, lang = await youtube_subtitle_text(normalize_url(url))
        if not plain:
            await query.edit_message_text("تعذر جلب ترجمة.", reply_markup=quality_keyboard(show_summary=False, token=token))
            return
        # the real summary comes from the site's AI (Groq, Sham Pro as the backup); without it the old three-sentence extract is shown
        is_prem = store.is_premium(user_id) or user_id == cfg.owner_id
        ai, why = await ai_summary("", sample_for_ai(plain), user_id, premium=is_prem)
        if ai:
            await query.edit_message_text(f"🧠 ملخص ({lang or 'auto'}):\n\n{ai[:3500]}\n\nهل تريد التحميل؟", reply_markup=quality_keyboard(show_summary=False, token=token))
            return
        points = summarize_points(plain, 3)
        body = "\n".join(f"• {p}" for p in points)
        # a free member who used the day's AI summaries still gets the short extract, with the way to more
        nudge = "\n\n⭐ وصلت حدّ الملخصات الذكية المجانية اليوم. الاشتراك المميز (/premium) يعطيك ملخصات أكثر." if why == "limit" and not is_prem else ""
        await query.edit_message_text(f"🧠 ملخص ({lang or 'auto'}):\n\n{body}{nudge}\n\nهل تريد التحميل؟", reply_markup=quality_keyboard(show_summary=False, token=token))
        return

    url, meta = _pending.get(user_id, token)
    if data == "dl_cancel":
        _pending.drop(user_id, token)
        await query.edit_message_text("تم الإلغاء.")
        return

    mapping = {"dl_720": ("720", "video"), "dl_480": ("480", "video"), "dl_360": ("360", "video"), "dl_audio": ("best", "audio"), "dl_voice": ("best", "voice")}
    if data not in mapping:
        return
    if not url:
        await query.edit_message_text("انتهت صلاحية الطلب.")
        return

    if not is_owner:
        await refresh_premium(store, user_id, context.bot, cfg.archive_channel_id)
        await refresh_bonus(store, user_id)
    allowed, limit_msg = store.can_download(user_id, is_owner)
    if not allowed:
        await query.edit_message_text(limit_msg)
        return

    quality, media_type = mapping[data]
    dname = getattr(from_user, "first_name", None) or "مستخدم"

    cached = get_cached_file_id(url, media_type, quality) or store.file_cache.get(store_cache_key(url, media_type, quality))
    if cached:
        await query.edit_message_text("⚡ من الأرشيف...")
        ok, fid = await send_from_cache_or_file(context.bot, query.message.chat_id, cached, None, media_type, meta.get("title") or "cached")
        if ok:
            store.record_download(user_id)
            feed_fid = get_cached_file_id(url, media_type, f"{quality}|stream") or store.file_cache.get(store_cache_key(url, media_type, f"{quality}|stream")) or fid or cached
            if media_type not in ("audio", "voice") and not await _streamable(context.bot, feed_fid):
                logger.info("cached clip is over the 20MB streaming limit and has no stream copy: not published to the feed (%s)", url[:60])
            else:
                await _maybe_publish_feed(user_id=user_id, file_id=feed_fid, media_type=media_type, title=meta.get("title") or "media", url=url, thumbnail=meta.get("thumbnail"), from_user=from_user, quality=quality)
            await _save(context.bot)
            await query.edit_message_text(f"✅ تم · {limit_msg}")
            return

    if _dl_lock.locked():
        await query.edit_message_text("⏳ في الطابور… يوجد تحميل آخر قيد المعالجة، وسيبدأ تحميلك تلقائياً بعده.")
    try:
        await asyncio.wait_for(_dl_lock.acquire(), timeout=_QUEUE_WAIT)
    except asyncio.TimeoutError:
        await query.edit_message_text("⏳ يوجد تحميل آخر قيد المعالجة.\nانتظر قليلاً ثم أعد المحاولة.")
        return

    result, dl_err = None, ""
    try:
        async with _holding(_dl_lock):
            # several links can wait in the queue at once: the daily limit is checked again when this one's turn comes
            allowed, limit_msg = store.can_download(user_id, is_owner)
            if not allowed:
                await query.edit_message_text(limit_msg)
                return
            await query.edit_message_text("⬇️ جاري التحميل...")
            try:
                result, dl_err = await download_media(url, quality=quality, media_type=media_type)
            except Exception as e:
                result, dl_err = None, str(e)
            if not result:
                detail = f"\n\n{(dl_err or '')[:250]}" if dl_err and is_owner else ""
                logger.warning("download failed url=%s err=%s", url, dl_err)
                await query.edit_message_text("❌ فشل التحميل.\n" + friendly_reason(dl_err) + detail)
                return

            file_id = await archive_and_get_file_id(
                context.bot, cfg.archive_channel_id, str(result.path), url, media_type, quality, result.title,
                downloader_name=dname, downloader_id=user_id,
            )
            ok, sent_id = await send_from_cache_or_file(context.bot, query.message.chat_id, file_id, str(result.path), media_type, result.title)
            if ok:
                store.record_download(user_id)
                await _maybe_publish_feed(user_id=user_id, file_id=sent_id or file_id or "", media_type=media_type, title=result.title or meta.get("title") or "media", url=url, thumbnail=meta.get("thumbnail") or getattr(result, "thumbnail", None), from_user=from_user, bot=context.bot, local_path=str(result.path), quality=quality)
                await _save(context.bot)
                await query.edit_message_text(f"✅ تم · {limit_msg}")
            else:
                await query.edit_message_text("❌ تعذر إرسال الملف.")
    except Exception as e:
        logger.exception("download pipeline failed: %s", e)
        await query.edit_message_text("❌ تعذر إكمال التحميل.")
    finally:
        if result is not None:
            cleanup_download_directory(result.path)
            try:
                import gc
                gc.collect()
            except Exception:
                pass


@contextlib.asynccontextmanager
async def _holding(sem: asyncio.Semaphore):
    """Releases a semaphore that was already acquired (with a wait limit) when the block ends."""
    try:
        yield
    finally:
        sem.release()


async def _streamable(bot, file_id: str) -> bool:
    """True when Telegram will hand the file out to the Mini App (Bot API getFile works up to 20MB). Network trouble counts as streamable."""
    try:
        await bot.get_file(file_id)
        return True
    except Exception as e:
        return "too big" not in str(e).lower()


async def _maybe_publish_feed(*, user_id: int, file_id: str, media_type: str, title: str, url: str, thumbnail: str | None, from_user, bot=None, local_path: str | None = None, quality: str = "") -> None:
    if not file_id:
        return
    is_owner = user_id == cfg.owner_id
    pub = store.get_share_public(user_id) or is_owner
    room = store.get_share_room(user_id)
    squad = store.get_user_squad(user_id)
    if not pub and not (room and squad):
        return
    name = getattr(from_user, "first_name", None) or "مستخدم"
    tags = guess_tags(title, "")
    duration = 0
    # The Mini App can only stream files up to 20MB (Bot API getFile limit): publish a compressed copy of a bigger clip.
    if local_path and bot is not None and media_type not in ("audio", "voice"):
        src = Path(local_path)
        copy = None
        try:
            copy, dur = await make_stream_copy(src)
            duration = int(dur or 0)
            if copy is not None and copy != src:
                fid2 = await archive_and_get_file_id(
                    bot, cfg.archive_channel_id, str(copy), url, media_type, f"{quality}|stream", title,
                    downloader_name=name, downloader_id=user_id,
                )
                if fid2:
                    file_id = fid2
                    logger.info("feed uses the compressed stream copy for %s", url[:60])
        except Exception as e:
            logger.warning("stream copy failed: %s", e)
        finally:
            drop_stream_copy(copy, src)
    try:
        if pub:
            await publish_feed_item(
                file_id=file_id, media_type=media_type, title=title, url=url or "",
                thumbnail=thumbnail or "", sharer_name=name, sharer_id=str(user_id),
                tags=tags, squad_code="", duration_sec=duration, quality=quality,
            )
        if room and squad:
            await publish_feed_item(
                file_id=file_id, media_type=media_type, title=title, url=url or "",
                thumbnail=thumbnail or "", sharer_name=name, sharer_id=str(user_id),
                tags=tags, squad_code=squad, duration_sec=duration, quality=quality,
            )
    except Exception as e:
        logger.warning("publish_feed_item failed: %s", e)


async def precheckout_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Must be answered within 10s. Nothing to validate — a flat balance-less
    # digital unlock, not stock/inventory — so this always approves.
    if update.pre_checkout_query:
        await update.pre_checkout_query.answer(ok=True)


async def successful_payment_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message or not update.message.successful_payment:
        return
    if update.message.successful_payment.invoice_payload != "media_premium_stars":
        return
    store.set_premium(user.id, "stars")
    await persist(context.bot, cfg.archive_channel_id, force=True)
    await sync_premium_grant(user.id, "telegram_stars")
    await update.message.reply_text(
        f"✅ تم الدفع بنجاح! الترقية مفعّلة الآن.\nحدك اليومي: {PREMIUM_DAILY_LIMIT} تحميل."
    )


async def version_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(f"yt-dlp: {_yt_dlp_version()}")


async def _error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Registered so a Conflict/NetworkError/TimedOut (already imported
    above but never actually wired to anything) is at least logged
    clearly instead of vanishing into python-telegram-bot's default
    handling. Does not by itself stop main()'s outer retry loop below
    from restarting polling -- that loop is what actually recovers."""
    err = context.error
    if isinstance(err, Conflict):
        logger.error("Telegram Conflict (another poller likely running briefly during a deploy): %s", err)
    elif isinstance(err, (NetworkError, TimedOut)):
        logger.warning("Network error talking to Telegram: %s", err)
    else:
        logger.exception("Unhandled error while processing an update", exc_info=err)


def _build_app() -> Application:
    app = (
        Application.builder()
        .token(cfg.bot_token)
        .connect_timeout(30.0)
        .read_timeout(30.0)
        .write_timeout(30.0)
        .pool_timeout(30.0)
        # Handle updates side by side: one download (up to minutes) no longer freezes the bot for
        # everyone; downloads themselves stay limited by _dl_lock and wait in its queue.
        .concurrent_updates(8)
        .build()
    )
    app.add_error_handler(_error_handler)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler(["restore_cancel", "restore_resume"], restore_flag_cmd))
    app.add_handler(CommandHandler("version", version_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("refeed", refeed_cmd))
    app.add_handler(CommandHandler("premium", premium_cmd))
    app.add_handler(CommandHandler("notifications", notifications_cmd))
    # Distinct groups: PTB runs only the first matching handler per group, and
    # owner_text_handler's filter matches every text (owner check is inside it).
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, pending_message_relay_handler), group=-1)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, owner_text_handler), group=0)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, user_text_handler), group=1)
    app.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment_callback))
    app.add_handler(CallbackQueryHandler(callbacks))
    return app


async def _startup(application: Application) -> None:
    await load_from_archive(application.bot, cfg.archive_channel_id)
    await _force_menu_button(application.bot)


# ---------------------------------------------------------------------------
# Vercel front door (src/lib/mediaFrontDoor.ts on the site): Telegram's webhook
# points at Vercel, which is always on and forwards every update here. When
# this Render service is suspended (free hours used up) or down, Vercel keeps
# answering users, serves mini-app "clone" links from the file_id cache, and
# saves download links; they are pulled back from there and replayed below.
# Set MEDIA_FRONT_DOOR=off to point Telegram straight at Render as before.
def _front_door_base() -> str:
    if os.environ.get("MEDIA_FRONT_DOOR", "").strip().lower() in ("off", "0", "false", "no"):
        return ""
    from services.feed import _api_url
    from urllib.parse import urlsplit

    u = urlsplit(_api_url())
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else ""


async def _register_front_door() -> str:
    """Tell the site where this bot lives; returns the webhook URL to use there, or ''."""
    base = _front_door_base()
    if not base or not WEBHOOK_BASE.startswith("https://"):
        return ""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(
                f"{base}/api/media-bot/front-door",
                json={"render_url": WEBHOOK_BASE, "role": ENGINE_ROLE},
                headers={"x-media-bot-key": _HOOK_SECRET},
            )
        if r.status_code == 200:
            return f"{base}/api/media-bot/webhook"
        logger.warning("Front door registration refused (%s) — using direct webhook.", r.status_code)
    except Exception as e:
        logger.warning("Front door unreachable (%s) — using direct webhook.", e)
    return ""


async def _drain_front_door_queue() -> None:
    """Replay download links the front door saved while this service was down."""
    base = _front_door_base()
    if not base:
        return
    import httpx

    while True:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(f"{base}/api/media-bot/front-door", headers={"x-media-bot-key": _HOOK_SECRET})
            updates = (r.json() or {}).get("updates") or [] if r.status_code == 200 else []
            for data in updates:
                if isinstance(data, dict):
                    await _enqueue_update(data)
            if updates:
                logger.info("Replayed %s queued update(s) from the front door.", len(updates))
                continue  # there may be more
        except Exception as e:
            logger.warning("Front door queue check failed: %s", e)
        # Outbound only — it never keeps the Render service awake.
        await asyncio.sleep(30)


async def _run_webhook() -> None:
    global _hook_loop, _hook_app
    app = _build_app()
    _hook_loop = asyncio.get_running_loop()
    _hook_app = app
    await app.initialize()
    await _startup(app)
    await app.start()
    # Re-registered on every wake-up: cheap, and keeps the URL right after a
    # token change or service rename. Pending updates are kept (not dropped)
    # because the message that woke the service is one of them.
    if ENGINE_ROLE == "lightning":
        _hook_ready.set()
        logger.info("Bot running (webhook mode, Lightning backup: updates arrive only from the front door).")
        try:
            await asyncio.Event().wait()
        finally:
            _hook_ready.clear()
            await app.stop()
            await app.shutdown()
        return
    front_door = await _register_front_door()
    await app.bot.set_webhook(
        url=front_door or f"{WEBHOOK_BASE}{_HOOK_PATH}",
        secret_token=_HOOK_SECRET,
        allowed_updates=Update.ALL_TYPES,
        max_connections=10,
    )
    _hook_ready.set()
    logger.info("Bot running (webhook mode, %s).", "via Vercel front door" if front_door else "direct")
    drain = asyncio.create_task(_drain_front_door_queue()) if front_door else None
    try:
        await asyncio.Event().wait()
    finally:
        if drain:
            drain.cancel()
        _hook_ready.clear()
        await app.stop()
        await app.shutdown()


def _run_polling() -> None:
    async def _post_init(application: Application) -> None:
        for attempt in range(3):
            try:
                await application.bot.delete_webhook(drop_pending_updates=True)
                break
            except Exception as e:
                logger.warning("delete_webhook attempt %s/3 failed: %s", attempt + 1, e)
                await asyncio.sleep(2)
        await _startup(application)

    app = _build_app()
    app.post_init = _post_init
    logger.info("Bot starting (polling, no WEBHOOK_BASE_URL/RENDER_EXTERNAL_URL)...")
    app.run_polling(
        drop_pending_updates=True,
        allowed_updates=Update.ALL_TYPES,
        bootstrap_retries=5,
        poll_interval=1.0,
        timeout=25,
    )


def main() -> None:
    _start_http_server()
    # Restart loop: if the bot loop ever stops or crashes, the same process
    # resumes within seconds instead of going silent until a manual redeploy.
    while True:
        try:
            if WEBHOOK_BASE:
                asyncio.run(_run_webhook())
            else:
                _run_polling()
            logger.warning("Bot loop returned — restarting in 5s.")
        except Exception:
            logger.exception("Bot loop crashed — restarting in 5s.")
        time.sleep(5)


if __name__ == "__main__":
    main()
