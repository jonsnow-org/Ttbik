"""Telegram keyboards — Owner Panel vs User Panel."""

import os
from telegram import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    WebAppInfo,
    MenuButtonWebApp,
    MenuButtonDefault,
)

MINI_APP_URL = os.getenv("MINI_APP_URL") or "https://ttbik-gate.jonsnowx1r.workers.dev/mini-app"   # the gate's address after the move (docs/HOSTING.md)

INFO_TEXT = (
    "ℹ️ طريقة الاستخدام\n\n"
    "1) أرسل رابط يوتيوب / تيك توك / إنستغرام / تويتر.\n"
    "2) اختر الجودة أو الصوت أو الرسالة الصوتية.\n"
    "3) على يوتيوب: زر «ملخص ذكي» يعرض 3 نقاط من الترجمة قبل التحميل.\n"
    "4) الملف يُحفظ في الأرشيف ويمكن استنساخه فوراً من التطبيق المصغر.\n\n"
    "🎁 المشاركة (اختر وضعاً)\n"
    "• موجز عام: افتراضي لكل المستخدمين (إيقافه للمشتركين المدفوعين)\n"
    "• غرفة خاصة: يظهر لأعضاء غرفتك فقط\n"
    "• إيقاف: لا يُنشر في التطبيق\n"
    "تفعيل أي وضع مشاركة يرفع الحد اليومي.\n\n"
    "👥 الغرف الخاصة\n"
    "أنشئ غرفة → يُفعَّل نشر الغرفة تلقائياً.\n"
    "شارك الرمز مع أصدقائك.\n\n"
    "📱 Mini-App: الزر المربع بجانب حقل الرسالة."
)


START_GUIDE = (
    "📥 أهلاً بك في «تحميل الوسائط»\n"
    "حمّل فيديو أو صوتاً من يوتيوب وتيك توك وإنستغرام وتويتر.\n\n"
    "⚙️ كيف يعمل؟\n"
    "1️⃣ أرسل الرابط مباشرة.\n"
    "2️⃣ اختر الجودة أو الصوت أو الرسالة الصوتية.\n"
    "3️⃣ يصلك الملف هنا، ويُحفظ في الأرشيف.\n\n"
    "📂 المحتويات\n"
    "📥 تحميل وسائط · 👥 غرفتي · ⚙️ إعداداتي · 💎 الترقية المدفوعة · 📱 التطبيق المصغر\n\n"
    "ℹ️ للمزيد اضغط «معلومات»."
)


def mini_app_info() -> WebAppInfo:
    return WebAppInfo(url=MINI_APP_URL)


def menu_button_webapp() -> MenuButtonWebApp:
    return MenuButtonWebApp(text="📱 التطبيق", web_app=mini_app_info())


def menu_button_default() -> MenuButtonDefault:
    return MenuButtonDefault()


def owner_main_keyboard() -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton("📊 إحصائيات"), KeyboardButton("📢 قنوات الاشتراك")],
        [KeyboardButton("⚙️ إعدادات البوت"), KeyboardButton("ℹ️ معلومات")],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def user_main_keyboard() -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton("📥 تحميل وسائط")],
        [KeyboardButton("👥 غرفتي"), KeyboardButton("⚙️ إعداداتي")],
        [KeyboardButton("💎 الترقية المدفوعة"), KeyboardButton("ℹ️ معلومات")],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def user_settings_keyboard(
    share_public: bool,
    share_room: bool,
    has_squad: bool = False,
) -> InlineKeyboardMarkup:
    """Three-way share control: public feed / private room / off."""
    pub_label = "🔴 إيقاف الموجز العام" if share_public else "🟢 تفعيل الموجز العام"
    rows = [[InlineKeyboardButton(pub_label, callback_data="share_public_toggle")]]
    if has_squad:
        room_label = "🔴 إيقاف نشر الغرفة" if share_room else "🏠 تفعيل نشر الغرفة"
        rows.append([InlineKeyboardButton(room_label, callback_data="share_room_toggle")])
    else:
        rows.append(
            [InlineKeyboardButton("💎 الغرف للمشتركين المدفوعين", callback_data="squad_create")]
        )
    if share_public or share_room:
        rows.append([InlineKeyboardButton("⏹ إيقاف كل النشر", callback_data="share_off")])
    rows.append([InlineKeyboardButton("🔔 إشعاراتي", callback_data="mn:menu")])
    rows.append([InlineKeyboardButton("🎁 عن المكافأة والحدود", callback_data="perk_info")])
    rows.append([InlineKeyboardButton("🔙 إغلاق", callback_data="close_msg")])
    return InlineKeyboardMarkup(rows)


def notify_settings_keyboard(types: list[dict], paid: bool, all_off: bool) -> InlineKeyboardMarkup:
    """One row per kind of notification (🔔 on / 🔕 off) and a switch for all of them. Stopping is the paid part."""
    rows: list[list[InlineKeyboardButton]] = []
    for t in types:
        icon = "🔔" if t.get("on") else "🔕"
        rows.append([InlineKeyboardButton(f"{icon} {t.get('label')}", callback_data=f"mn:tog:{t.get('type')}")])
    if all_off:
        rows.append([InlineKeyboardButton("🔔 تشغيل كل الإشعارات", callback_data="mn:on:all")])
    else:
        rows.append([InlineKeyboardButton("🔕 إيقاف كل الإشعارات" + ("" if paid else " 💎"), callback_data="mn:off:all")])
    rows.append([InlineKeyboardButton("🔙 إغلاق", callback_data="close_msg")])
    return InlineKeyboardMarkup(rows)


def squad_keyboard(has_squad: bool, code: str | None = None, members: int = 0) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if has_squad and code:
        rows.append(
            [InlineKeyboardButton(f"✅ غرفتك: {code} · {members} أعضاء", callback_data="squad_info")]
        )
        rows.append([InlineKeyboardButton("🏠 إعداد نشر الغرفة", callback_data="share_room_toggle")])
        rows.append([InlineKeyboardButton("📋 شرح الغرفة", callback_data="squad_info")])
        rows.append([InlineKeyboardButton("🚪 مغادرة الغرفة", callback_data="squad_leave")])
        rows.append([InlineKeyboardButton("🔑 الانضمام لغرفة أخرى", callback_data="squad_join")])
    else:
        rows.append([InlineKeyboardButton("➕ إنشاء غرفة", callback_data="squad_create")])
        rows.append([InlineKeyboardButton("🔑 الانضمام برمز", callback_data="squad_join")])
    rows.append([InlineKeyboardButton("🔙 إغلاق", callback_data="close_msg")])
    return InlineKeyboardMarkup(rows)


def premium_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("⭐ ادفع بنجوم تيليجرام", callback_data="premium_stars_buy")]]
    )


def owner_force_sub_keyboard(channels: list[str]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton("➕ إضافة قناة", callback_data="owner_add_force_sub")]]
    for i, ch in enumerate(channels):
        rows.append([InlineKeyboardButton(f"🗑 حذف {ch}", callback_data=f"owner_del_force_{i}")])
    if channels:
        rows.append([InlineKeyboardButton("🗑 حذف الكل", callback_data="owner_clear_force_sub")])
    rows.append([InlineKeyboardButton("🔙 إغلاق", callback_data="close_msg")])
    return InlineKeyboardMarkup(rows)


# Sham AI's internal network (owner's order 2026-12-28: the bots promote each other). Same projects and wording as the site's
# src/lib/houseNetwork.ts; never this bot itself. One URL button under the quality buttons on every 3rd link a user sends.
NETWORK_PROMOS = [
    ("🕰 أثر: رمز لكل يوم في التقويم", "https://t.me/AtharDaysBot"),
    ("🪙 منصة تدمر لانش: أطلق عملتك على TON", "https://t.me/PalmyraLaunchBot"),
    ("👑 قافلة زنوبيا (ZNB)", "https://t.me/Zenobia_Palmyrabot"),
    ("💞 بوت التعارف والزواج", "https://t.me/Saragptbot"),
    ("💼 بوت فرص العمل والمتجر", "https://t.me/Saragptbotbot"),
    ("🚀 بوت الإعلان والمهام", "https://t.me/Sham_test0_bot"),
    ("🔥 السلاسل اليومية والختمة", "https://t.me/Slaselbot"),
    ("🧰 أدوات شام آي المجانية", MINI_APP_URL.rsplit("/mini-app", 1)[0] + "/tools"),
]
_promo_calls = 0


def network_promo_row() -> list[InlineKeyboardButton] | None:
    """Every 3rd call: one row with a link to another project of the network (rotating); otherwise None."""
    global _promo_calls
    _promo_calls += 1
    if _promo_calls % 3 != 0:
        return None
    label, url = NETWORK_PROMOS[(_promo_calls // 3) % len(NETWORK_PROMOS)]
    return [InlineKeyboardButton("✨ " + label, url=url)]


def quality_keyboard(show_summary: bool = False, token: str | None = None, promo: bool = False) -> InlineKeyboardMarkup:
    """Quality buttons for one link; `token` ties them to that link (see services/pending.py). `promo`: may add the network's link row."""
    def cb(action: str) -> str:
        return f"{action}:{token}" if token else action

    rows = [
        [
            InlineKeyboardButton("🎬 720p", callback_data=cb("dl_720")),
            InlineKeyboardButton("🎬 480p", callback_data=cb("dl_480")),
            InlineKeyboardButton("🎬 360p", callback_data=cb("dl_360")),
        ],
        [
            InlineKeyboardButton("🎵 صوت MP3", callback_data=cb("dl_audio")),
            InlineKeyboardButton("🎙 رسالة صوتية", callback_data=cb("dl_voice")),
        ],
    ]
    if show_summary:
        rows.append([InlineKeyboardButton("🧠 ملخص ذكي من الترجمة", callback_data=cb("dl_summary"))])
    if promo:
        row = network_promo_row()
        if row:
            rows.append(row)
    rows.append([InlineKeyboardButton("❌ إلغاء", callback_data=cb("dl_cancel"))])
    return InlineKeyboardMarkup(rows)
