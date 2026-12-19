"""User-facing texts (Arabic default, English available)."""

TXT = {
    "ar": {
        "disclaimer": (
            "⚠️ إخلاء مسؤولية وتنبيه مخاطر\n\n"
            "• هذا روبوت تداول آلي تجريبي، وليس مستشاراً مالياً ولا يضمن أي ربح.\n"
            "• التداول في العملات الرقمية، خاصة بالرافعة، قد يؤدي إلى خسارة جزء من رأس المال أو كله.\n"
            "• الاختبارات السابقة لا تضمن النتائج المستقبلية، والاستراتيجيات المستخدمة لم تثبت ربحاً مستقراً.\n"
            "• أنت وحدك المسؤول عن قرار الاستخدام والمبلغ المخصص. لا تخصص مالاً لا تتحمل خسارته.\n"
            "• البوت يعمل افتراضياً بوضع تجريبي (ورقي) بلا أموال حقيقية، والتداول الحقيقي معطل حالياً أو مقيّد.\n"
            "• لا يطلب البوت أبداً كلمة مرور أو مفتاح API. الوصول يتم برابط ورمز من موقع OKX الرسمي، ويمكنك إلغاؤه في أي وقت بالأمر /logout أو من إعدادات حسابك في OKX.\n"
            "• لا يستطيع البوت السحب، ولا يستدعي أي أمر سحب أو تحويل."
        ),
        "agree": "✅ أفهم المخاطر وأوافق",
        "decline": "❌ لا أوافق",
        "declined": "لا مشكلة. لن يعمل البوت دون موافقتك على إخلاء المسؤولية. اكتب /start عندما تريد.",
        "welcome": "أهلاً بك. الأوامر:\n/connect ربط حساب OKX\n/amount تحديد المبلغ\n/mode الوضع (تجريبي/حقيقي)\n/status الحالة\n/pause /resume إيقاف واستئناف\n/panic إغلاق كل الصفقات وإيقاف التداول\n/logout إلغاء الوصول\n/disclaimer إخلاء المسؤولية\n/lang اللغة",
        "need_consent": "يجب الموافقة على إخلاء المسؤولية أولاً. اكتب /start.",
        "login_intro": "لربط حسابك:\n1) افتح الرابط:\n{url}\n2) أدخل الرمز: {code}\n3) وافق على الصلاحيات.\n4) ارجع هنا واضغط الزر أدناه.\n\nالرمز صالح {minutes} دقائق.\nلن أطلب منك أبداً كلمة مرور أو مفتاح API.",
        "check_btn": "✅ وافقت، تحقق من الربط",
        "not_yet": "لم تتم الموافقة بعد. أكمل الخطوات على موقع OKX ثم اضغط الزر مجدداً.",
        "login_ok": "✅ تم ربط حسابك بنجاح. اختر المبلغ بالأمر /amount.",
        "login_timeout": "انتهت مهلة الرمز دون موافقة. اكتب /connect لإصدار رمز جديد.",
        "login_failed": "تعذر بدء الربط الآن. حاول لاحقاً.",
        "already_connected": "حسابك مرتبط بالفعل. استخدم /status.",
        "not_connected": "حسابك غير مرتبط. اكتب /connect أولاً.",
        "amount_pick": "اختر المبلغ الذي يخصصه البوت للتداول (بالدولار USDT):",
        "amount_other": "✍️ مبلغ آخر",
        "amount_type": "اكتب المبلغ بالأرقام (الحد الأدنى {min}):",
        "amount_set": "✅ تم تحديد المبلغ: {amount} USDT",
        "amount_invalid": "المبلغ غير صالح.",
        "amount_too_small": "المبلغ أقل من الحد الأدنى ({min} USDT).",
        "amount_too_large": "المبلغ أكبر من الحد الأقصى ({max} USDT).",
        "amount_exceeds_balance": "المبلغ أكبر من رصيدك المتاح ({avail} USDT).",
        "mode_pick": "اختر الوضع:",
        "mode_paper": "🧪 تجريبي (بلا أموال حقيقية)",
        "mode_live": "💵 حقيقي",
        "mode_paper_set": "✅ الوضع الآن: تجريبي.",
        "live_disabled": "التداول الحقيقي معطل حالياً. البوت في مرحلة اختبار أمامي تجريبي ولن يُفتح للجميع قبل نجاحها.",
        "live_not_allowed": "التداول الحقيقي غير متاح لحسابك حالياً.",
        "live_need_amount": "حدد المبلغ أولاً بالأمر /amount.",
        "live_confirm": "⚠️ تأكيد: لن يُنفذ تداول حقيقي إلا بوجود إشارة تجتاز قواعد المخاطر. اكتب كلمة LIVE للتأكيد، أو أي شيء آخر للإلغاء.",
        "live_set": "✅ الوضع الآن: حقيقي. المبلغ المخصص {amount} USDT. للإيقاف الفوري: /pause أو /panic.",
        "live_cancelled": "تم الإلغاء. الوضع تجريبي.",
        "status": "الحالة:\n• الربط: {conn}\n• الوضع: {mode}\n• المبلغ: {amount}\n• التداول: {paused}",
        "status_bal": "\n• الرصيد المتاح: {avail} USDT\n• صفقات مفتوحة: {pos}",
        "yes": "نعم", "no": "لا", "running": "يعمل", "paused": "متوقف",
        "paused_ok": "⏸ تم الإيقاف. لن يفتح البوت صفقات جديدة.",
        "resumed_ok": "▶️ تم الاستئناف.",
        "panic_done": "🛑 تم إيقاف التداول وإغلاق {n} صفقة مفتوحة.",
        "panic_err": "🛑 تم إيقاف التداول، لكن تعذر إغلاق الصفقات تلقائياً. أغلقها من تطبيق OKX فوراً.",
        "logout_done": "تم إلغاء وصول البوت وحذف بيانات الربط. يمكنك أيضاً سحب الصلاحية من إعدادات حسابك في OKX.",
        "lang_pick": "اختر اللغة:",
        "error": "حدث خطأ. حاول لاحقاً.",
    },
    "en": {
        "disclaimer": (
            "⚠️ Disclaimer and risk warning\n\n"
            "• This is an experimental automated trading robot. It is not financial advice and does not guarantee any profit.\n"
            "• Trading crypto, especially with leverage, can lose part or all of your capital.\n"
            "• Past tests do not guarantee future results, and the strategies used have not shown stable profit.\n"
            "• You alone are responsible for using it and for the amount you allocate. Never allocate money you cannot afford to lose.\n"
            "• By default the bot runs in paper mode with no real money. Real trading is currently disabled or restricted.\n"
            "• The bot never asks for a password or API key. Access is granted with a link and code on the official OKX site, and you can revoke it any time with /logout or in your OKX account settings.\n"
            "• The bot cannot withdraw and never calls withdraw or transfer commands."
        ),
        "agree": "✅ I understand the risks and agree",
        "decline": "❌ I do not agree",
        "declined": "No problem. The bot will not work without your acceptance. Send /start when you are ready.",
        "welcome": "Welcome. Commands:\n/connect link your OKX account\n/amount set the amount\n/mode paper/live mode\n/status status\n/pause /resume pause and resume\n/panic close all positions and stop trading\n/logout revoke access\n/disclaimer disclaimer\n/lang language",
        "need_consent": "You must accept the disclaimer first. Send /start.",
        "login_intro": "To link your account:\n1) Open:\n{url}\n2) Enter the code: {code}\n3) Approve the permissions.\n4) Come back here and press the button below.\n\nThe code is valid for {minutes} minutes.\nI will never ask for a password or API key.",
        "check_btn": "✅ I approved, check the link",
        "not_yet": "Not approved yet. Finish the steps on the OKX site, then press the button again.",
        "login_ok": "✅ Account linked. Choose your amount with /amount.",
        "login_timeout": "The code expired without approval. Send /connect for a new code.",
        "login_failed": "Could not start linking right now. Try again later.",
        "already_connected": "Your account is already linked. Use /status.",
        "not_connected": "Your account is not linked. Send /connect first.",
        "amount_pick": "Choose the amount the bot may trade (USDT):",
        "amount_other": "✍️ Other amount",
        "amount_type": "Type the amount as a number (minimum {min}):",
        "amount_set": "✅ Amount set: {amount} USDT",
        "amount_invalid": "Invalid amount.",
        "amount_too_small": "Amount is below the minimum ({min} USDT).",
        "amount_too_large": "Amount is above the maximum ({max} USDT).",
        "amount_exceeds_balance": "Amount exceeds your available balance ({avail} USDT).",
        "mode_pick": "Choose a mode:",
        "mode_paper": "🧪 Paper (no real money)",
        "mode_live": "💵 Live",
        "mode_paper_set": "✅ Mode is now: paper.",
        "live_disabled": "Real trading is currently disabled. The bot is in a forward paper-test phase and will not be opened to everyone before it passes.",
        "live_not_allowed": "Real trading is not available for your account yet.",
        "live_need_amount": "Set the amount first with /amount.",
        "live_confirm": "⚠️ Confirm: a real trade is placed only when a signal passes the risk rules. Type LIVE to confirm, anything else to cancel.",
        "live_set": "✅ Mode is now: live. Allocated amount {amount} USDT. To stop immediately: /pause or /panic.",
        "live_cancelled": "Cancelled. Mode is paper.",
        "status": "Status:\n• Linked: {conn}\n• Mode: {mode}\n• Amount: {amount}\n• Trading: {paused}",
        "status_bal": "\n• Available balance: {avail} USDT\n• Open positions: {pos}",
        "yes": "yes", "no": "no", "running": "running", "paused": "paused",
        "paused_ok": "⏸ Paused. The bot will not open new positions.",
        "resumed_ok": "▶️ Resumed.",
        "panic_done": "🛑 Trading stopped and {n} open position(s) closed.",
        "panic_err": "🛑 Trading stopped, but positions could not be closed automatically. Close them in the OKX app immediately.",
        "logout_done": "Bot access revoked and link data deleted. You can also revoke it in your OKX account settings.",
        "lang_pick": "Choose a language:",
        "error": "An error occurred. Try again later.",
    },
}


def t(lang: str, key: str, **kw) -> str:
    text = TXT.get(lang, TXT["ar"]).get(key) or TXT["ar"][key]
    return text.format(**kw) if kw else text
