"""User-facing texts (Arabic default, English available)."""

TXT = {
    "ar": {
        "disclaimer": (
            "⚠️ إخلاء مسؤولية وتنبيه مخاطر\n\n"
            "• هذا روبوت تداول آلي تجريبي، وليس مستشاراً مالياً ولا يضمن أي ربح.\n"
            "• التداول في العملات الرقمية، خاصة بالرافعة، قد يؤدي إلى خسارة جزء من رأس المال أو كله.\n"
            "• الاختبارات السابقة لا تضمن النتائج المستقبلية، والاستراتيجيات المستخدمة لم تثبت ربحاً مستقراً.\n"
            "• أنت وحدك المسؤول عن قرار الاستخدام والمبلغ المخصص. لا تخصص مالاً لا تتحمل خسارته.\n"
            "• البوت يتداول بمال حقيقي فقط، ولا يفتح أي صفقة قبل أن تربط حسابك وتؤكد تفعيل التداول.\n"
            "• لا يطلب البوت أبداً كلمة مرور حسابك. الربط الافتراضي يتم برابط ورمز من موقع OKX الرسمي، ويمكنك بدلاً منه اختيار الربط بمفتاح API ترسله بنفسك (بصلاحيتَي القراءة والتداول فقط دون سحب). يمكنك إلغاء الربط في أي وقت بزر «🚪 تسجيل خروج» في القائمة أو من إعدادات حسابك في OKX.\n"
            "• لا يستطيع البوت السحب، ولا يستدعي أي أمر سحب أو تحويل."
        ),
        "agree": "✅ أفهم المخاطر وأوافق",
        "decline": "❌ لا أوافق",
        "declined": "لا مشكلة. لن يعمل البوت دون موافقتك على إخلاء المسؤولية. اضغط زر الموافقة عندما تريد.",
        "welcome": "أهلاً بك. استخدم أزرار القائمة بالأسفل 👇",
        "need_consent": "يجب الموافقة على إخلاء المسؤولية أولاً. اضغط زر الموافقة أدناه.",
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
        "live_disabled": "التداول الحقيقي مقفل حالياً من إدارة البوت. لا تُفتح صفقات حتى يُعاد فتحه.",
        "live_not_allowed": "التداول الحقيقي غير متاح لحسابك حالياً (يُفتح للمصرّح لهم فقط).",
        "live_need_amount": "حدد المبلغ أولاً بالأمر /amount.",
        "live_confirm": "⚠️ تأكيد: لن يُنفذ تداول حقيقي إلا بوجود إشارة تجتاز قواعد المخاطر. اكتب كلمة LIVE للتأكيد، أو أي شيء آخر للإلغاء.",
        "live_set": "✅ الوضع الآن: حقيقي. المبلغ المخصص {amount} USDT. للإيقاف الفوري: /pause أو /panic.",
        "live_cancelled": "تم الإلغاء. التداول غير مفعّل.",
        "status": "الحالة:\n• الربط: {conn}\n• الوضع: {mode}\n• المبلغ: {amount}\n• التداول: {paused}",
        "status_bal": "\n• الرصيد المتاح: {avail} USDT\n• صفقات على المنصة (كل الحساب): {pos}",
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
            "• The bot trades real money only, and opens nothing until you link your account and confirm activation.\n"
            "• The bot never asks for your account password. By default access is granted with a link and code on the official OKX site; alternatively you may choose to link with an API key you send yourself (Read and Trade permissions only, never Withdraw). You can revoke it any time with the «🚪 Log out» button in the menu or in your OKX account settings.\n"
            "• The bot cannot withdraw and never calls withdraw or transfer commands."
        ),
        "agree": "✅ I understand the risks and agree",
        "decline": "❌ I do not agree",
        "declined": "No problem. The bot will not work without your acceptance. Press the accept button when you are ready.",
        "welcome": "Welcome. Use the menu buttons below 👇",
        "need_consent": "You must accept the disclaimer first. Press the accept button below.",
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
        "live_disabled": "Real trading is locked by the bot admin for now. No trades are opened until it is unlocked.",
        "live_not_allowed": "Real trading is not available for your account (authorized users only).",
        "live_need_amount": "Set the amount first with /amount.",
        "live_confirm": "⚠️ Confirm: a real trade is placed only when a signal passes the risk rules. Type LIVE to confirm, anything else to cancel.",
        "live_set": "✅ Mode is now: live. Allocated amount {amount} USDT. To stop immediately: /pause or /panic.",
        "live_cancelled": "Cancelled. Trading is not activated.",
        "status": "Status:\n• Linked: {conn}\n• Mode: {mode}\n• Amount: {amount}\n• Trading: {paused}",
        "status_bal": "\n• Available balance: {avail} USDT\n• Positions on the exchange (whole account): {pos}",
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


# ---- engine / strategy texts (Phase 2) ----
TXT["ar"].update({
    "welcome": "أهلاً بك. الأوامر:\n/connect ربط حساب OKX\n/amount تحديد المبلغ\n/strategy اختيار طريقة التداول (أو التلقائي 🤖)\n/mode الوضع (تجريبي/حقيقي)\n/resume بدء التداول  /pause إيقافه\n/status الحالة  /positions الصفقات المفتوحة\n/report الأداء  /why سبب قرار الوضع التلقائي\n/panic إغلاق كل الصفقات وإيقاف التداول\n/logout إلغاء الوصول\n/disclaimer إخلاء المسؤولية  /lang اللغة",
    "strategy_pick": "اختر طريقة التداول. لا توجد طريقة تضمن ربحاً، واقرأ وصف كل واحدة:",
    "strat_momentum4h": "🧠 احترافي (زخم 4 ساعات)",
    "name_momentum4h": "احترافي (زخم 4 ساعات)",
    "desc_momentum4h": "🧠 الاحترافي: يتبع الزخم على شموع 4 ساعات في 5 عملات سائلة (BTC وETH وSOL وXRP وDOGE)، شراء فقط حين يكون BTC فوق متوسط 100 يوم. وقف أولي ومتحرك 3.5×ATR. نتائج الاختبار المنشورة خط أساس تاريخي قبل نموذج المخاطر الحالي، ولا تمثل نتيجة النسخة الجديدة أو وعداً بالعائد.",
    "strat_trend": "📈 الاتجاه (Donchian)", "strat_lottery": "🎰 اختراق الميم (يانصيب)", "strat_auto": "🤖 تلقائي (يحلل ويختار)",
    "name_trend": "الاتجاه (Donchian)", "name_lottery": "اختراق الميم (يانصيب)", "name_auto": "التلقائي",
    "desc_trend": ("📈 الاتجاه (Donchian يومي 55/20) على BTC وETH وSOL.\n"
                   "• تدخل عند اختراق أعلى/أدنى 55 يوماً ووقف 2×ATR، وتخرج عند كسر قناة 20 يوماً.\n"
                   "• في الاتجاه الهابط المؤكد للعملة تدخل بيعاً أبكر عند كسر أدنى 20 يوماً.\n"
                   "• الدليل: اجتازت الاختبار الصارم 2022-2026 بعد الرسوم، لكن بأقصى تراجع 24% وسنة 2025 شبه صفرية.\n"
                   "• العيب: بطيئة (3 إلى 7 صفقات فقط في كل فترة) والعائد السنوي صغير، وقد تمر أسابيع بلا صفقة.\n"
                   "• المخاطرة: 1.5% من مبلغك لكل صفقة، ورافعة حتى 3x."),
    "desc_lottery": ("🎰 اختراق الميم (يانصيب): شراء عملات ميم السائلة (PEPE وDOGE وWIF...) عند أعلى إغلاق 20 يوماً بحجم ضعف المعتاد.\n"
                     "• وقف 8% ويخرج عند كسر EMA10، والمخاطرة 0.5% فقط لكل صفقة.\n"
                     "• الدليل: ضعيف. حوالي 30% فقط من الصفقات تربح، والصفقة المتوسطة تخسر، والأرباح تأتي من صفقات نادرة ضخمة، وخسرت في 2026.\n"
                     "• مناسبة فقط لمن يقبل خسائر متكررة صغيرة مقابل فرصة نادرة."),
    "desc_auto": ("🤖 التلقائي: مدير محفظة يقسّم مبلغك على أقسام ويحلل كل قسم بنفسه.\n"
                  "• الاتجاه (حتى 45%): عندما يكون BTC في اتجاه قوي (ADX≥25) أو توجد إشارة اتجاه.\n"
                  "• نسخ المتداولين (حتى 30%): عندما يفتح أحد المتداولين الذين تحقق منهم البوت صفقة جديدة.\n"
                  "• اختراق الميم (حتى 15%): عند وجود إشارة وBTC فوق متوسط 50 يوماً.\n"
                  "• شبكة بيع على OKX (حتى 15%): فقط أثناء هبوط مؤكد (إغلاق تحت EMA20 وADX≥20) بنطاق حول السعر ورافعة 2x ووقف 3% فوق النطاق، وتُغلق عند ربح 2% من حجمها أو بعد 7 أيام، وخسارتها القصوى 3% من مبلغك. في الاختبار ربحت إجمالاً لكنها خسرت في 2024 و2025.\n"
                  "• يبقى 20% نقداً على الأقل دائماً، وأي قسم بلا فرصة يبقى مبلغه نقداً. المخاطرة 1.5% من حصة القسم لكل صفقة.\n"
                  "• زر «🤖 لماذا قرر؟» يعرض التوزيع الأخير وسببه.\n"
                  "• لا يضمن ربحاً، وقواعده بسيطة ومعلنة، وليست نموذجاً ذكياً مدرباً."),
    "strategy_set": "✅ الطريقة المختارة: {name}.\nاكتب /resume لبدء التداول بالوضع الحالي. للتأكد من الوضع: /mode",
    "need_setup": "حدد المبلغ بـ /amount والطريقة بـ /strategy أولاً.",
    "resume_live_need": "الوضع الحقيقي يحتاج حساباً مربوطاً بـ /connect.",
    "positions_none": "لا توجد صفقات مفتوحة.",
    "positions_title": "الصفقات المفتوحة:",
    "pos_line": "• {inst} {side} | دخول {entry} | وقف {stop} | حجم {notional} USDT | الآن {pnl} USDT ({mode})",
    "report": ("📊 الأداء ({mode}):\n• رأس المال المخصص: {alloc} USDT\n• الصفقات المغلقة: {n} (رابحة {wins})\n"
               "• الربح/الخسارة المحققة: {realized} USDT\n• غير المحققة: {unreal} USDT\n• الرصيد التقديري: {equity} USDT"),
    "why_none": "لا يوجد قرار تلقائي مسجل بعد. اختر الوضع التلقائي بـ /strategy ثم /resume.",
    "why_title": "آخر قرار للوضع التلقائي:",
    "opened": "📈 فُتحت صفقة ({mode}): {side} {inst}\nالحجم {notional} USDT | الدخول {entry} | الوقف {stop}\nالسبب: {reason}",
    "closed": "📉 أُغلقت صفقة {inst}: {pnl} USDT ({reason})",
    "closed_est": "📉 أُغلقت صفقة {inst} على المنصة: {pnl} USDT تقريباً ({reason})",
    "side_long": "شراء", "side_short": "بيع",
    "skip_size": "تعذّر الدخول على {inst}: {why}",
    "why_min_contract_too_big": "الحد الأدنى للعقد أكبر من المبلغ المسموح تعريضه",
    "why_min_contract_too_risky": "الحد الأدنى للعقد يتجاوز ميزانية المخاطرة المحددة لهذه الاستراتيجية.",
    "why_no_exposure_left": "لا يوجد تعرّض متاح",
    "why_bad_inputs": "بيانات غير صالحة",
    "why_existing": "لديك صفقة مفتوحة على هذه الأداة في حسابك، ولن يلمسها البوت",
    "why_balance": "رصيدك المتاح لا يكفي للهامش المطلوب",
    "order_error": "تعذّر تنفيذ أمر {inst}. لم تُفتح صفقة.",
    "live_blocked": "التداول غير متاح لحسابك الآن، فأُوقف فتح الصفقات. تأكد من ربط OKX ثم فعّل التداول.",
    "kill_switch": "🛑 انخفض رصيدك التقديري 15% عن أعلى قمة، فأُغلقت كل الصفقات وأُوقف التداول. راجع «📑 التقرير» ثم قرر.",
    "daily_cap": "⏸ بلغت حد الخسارة اليومي (5% من المبلغ). لن تُفتح صفقات جديدة حتى الغد.",
    "owner_entry_pause": "⏸ صيانة مؤقتة: أوقفنا فتح صفقات جديدة. يستمر البوت في متابعة المراكز المفتوحة ووقف الخسارة.",
    "mode_paper_short": "غير مفعّل", "mode_live_short": "مفعّل",
})
TXT["en"].update({
    "welcome": "Welcome. Commands:\n/connect link your OKX account\n/amount set the amount\n/strategy choose how to trade (or Auto 🤖)\n/mode paper/live mode\n/resume start trading  /pause stop it\n/status status  /positions open positions\n/report performance  /why reason of the Auto decision\n/panic close all positions and stop trading\n/logout revoke access\n/disclaimer disclaimer  /lang language",
    "strategy_pick": "Choose how to trade. No method guarantees profit: read each description:",
    "strat_momentum4h": "🧠 Pro (4H momentum)",
    "name_momentum4h": "Pro (4H momentum)",
    "desc_momentum4h": "🧠 Pro: 4-hour momentum on five liquid coins (BTC, ETH, SOL, XRP, DOGE), long only while BTC is above its 100-day average. 3.5xATR initial and trailing stop. Published results are a historical baseline from before the current risk engine, not a return promise.",
    "strat_trend": "📈 Trend (Donchian)", "strat_lottery": "🎰 Meme breakout (lottery)", "strat_auto": "🤖 Auto (analyses and chooses)",
    "name_trend": "Trend (Donchian)", "name_lottery": "Meme breakout (lottery)", "name_auto": "Auto",
    "desc_trend": ("📈 Trend (daily Donchian 55/20) on BTC, ETH and SOL.\n"
                   "• Enters on a break of the 55-day high/low with a 2xATR stop; exits when the 20-day channel breaks.\n"
                   "• In a confirmed downtrend of the coin it shorts earlier, on a break of the 20-day low.\n"
                   "• Evidence: passed the strict 2022-2026 test after fees, but with a 24% max drawdown and a flat 2025.\n"
                   "• Weakness: slow (only 3 to 7 trades per window) and a small yearly return; weeks may pass without a trade.\n"
                   "• Risk: 1.5% of your amount per trade, leverage up to 3x."),
    "desc_lottery": ("🎰 Meme breakout (lottery): buys liquid meme coins (PEPE, DOGE, WIF...) at a 20-day closing high on 2x volume.\n"
                     "• 8% stop, exits below EMA10, only 0.5% risk per trade.\n"
                     "• Evidence: weak. Only about 30% of trades win, the median trade loses, profit comes from rare huge winners, and it lost money in 2026.\n"
                     "• Only for those who accept frequent small losses for a rare big win."),
    "desc_auto": ("🤖 Auto: a small portfolio manager that splits your amount into sleeves and analyses each one itself.\n"
                  "• Trend (up to 45%): when BTC is in a strong trend (ADX>=25) or a trend signal exists.\n"
                  "• Copy traders (up to 30%): when a lead trader the bot has vetted opens a new position.\n"
                  "• Meme breakout (up to 15%): with a signal and BTC above its 50-day average.\n"
                  "• OKX short grid (up to 15%): only in a confirmed downtrend (close below EMA20 and ADX>=20), range around the price, 2x leverage, stop 3% above the range, closed at 2% profit on its size or after 7 days, maximum loss 3% of your amount. It made money overall in testing but lost in 2024 and 2025.\n"
                  "• At least 20% always stays in cash, and a sleeve with no opportunity stays in cash too. Risk is 1.5% of the sleeve per trade.\n"
                  "• The «🤖 Why this decision?» button shows the last split and its reason.\n"
                  "• No profit guarantee; the rules are simple and public, not a trained AI model."),
    "strategy_set": "✅ Chosen method: {name}.\nSend /resume to start trading in the current mode. Check the mode with /mode",
    "need_setup": "Set the amount with /amount and the method with /strategy first.",
    "resume_live_need": "Live mode needs a linked account (/connect).",
    "positions_none": "No open positions.",
    "positions_title": "Open positions:",
    "pos_line": "• {inst} {side} | entry {entry} | stop {stop} | size {notional} USDT | now {pnl} USDT ({mode})",
    "report": ("📊 Performance ({mode}):\n• Allocated: {alloc} USDT\n• Closed trades: {n} (winners {wins})\n"
               "• Realised P&L: {realized} USDT\n• Unrealised: {unreal} USDT\n• Estimated equity: {equity} USDT"),
    "why_none": "No Auto decision recorded yet. Choose Auto in /strategy and send /resume.",
    "why_title": "Last Auto decision:",
    "opened": "📈 Position opened ({mode}): {side} {inst}\nSize {notional} USDT | entry {entry} | stop {stop}\nReason: {reason}",
    "closed": "📉 Position {inst} closed: {pnl} USDT ({reason})",
    "closed_est": "📉 Position {inst} closed on the exchange: about {pnl} USDT ({reason})",
    "side_long": "long", "side_short": "short",
    "skip_size": "Could not enter {inst}: {why}",
    "why_min_contract_too_big": "the minimum contract is larger than the exposure allowed",
    "why_min_contract_too_risky": "The exchange minimum contract exceeds this strategy's risk budget.",
    "why_no_exposure_left": "no exposure left",
    "why_bad_inputs": "invalid data",
    "why_existing": "you already hold a position on this instrument in your account; the bot will not touch it",
    "why_balance": "your available balance does not cover the required margin",
    "order_error": "The order for {inst} failed. No position was opened.",
    "live_blocked": "Trading is not available for your account now, so no new trades are opened. Check your OKX link, then activate trading.",
    "kill_switch": "🛑 Your estimated equity fell 15% from its peak: all positions were closed and trading stopped. Review «📑 Report», then decide.",
    "daily_cap": "⏸ Daily loss limit reached (5% of your amount). No new positions until tomorrow.",
    "owner_entry_pause": "⏸ Maintenance pause: new entries are disabled. The bot continues managing existing positions and exchange stop losses.",
    "mode_paper_short": "not active", "mode_live_short": "active",
})


# ---- menu / buttons (no typed commands needed) ----
TXT["ar"].update({
    "menu_title": "القائمة الرئيسية 👇\n\n💰 المبلغ: {amount}\n🎯 الطريقة: {strategy}\n⚙️ الوضع: {mode}\n▶️ التداول: {run}",
    "btn_connect": "🔗 ربط المنصة (OKX / Binance)", "btn_amount": "💰 المبلغ", "btn_strategy": "🎯 طريقة التداول", "btn_mode": "⚙️ الوضع",
    "btn_pause": "⏸ إيقاف التداول", "btn_resume": "▶️ بدء التداول",
    "btn_status": "📊 الحالة", "btn_positions": "📈 الصفقات", "btn_report": "📑 التقرير", "btn_why": "🤖 لماذا قرر؟",
    "btn_panic": "🛑 إغلاق الكل وإيقاف", "btn_lang": "🌐 اللغة", "btn_disclaimer": "⚠️ إخلاء المسؤولية", "btn_logout": "🚪 تسجيل خروج",
    "btn_home": "🏠 القائمة الرئيسية", "btn_cancel": "↩️ رجوع", "btn_yes_panic": "✅ نعم، أغلق كل شيء", "btn_yes_logout": "✅ نعم، سجّل الخروج",
    "btn_live_yes": "✅ أؤكد التداول الحقيقي",
    "btn_prices": "💹 أسعار حية", "btn_feed": "📡 تنبيهات الإشارات", "btn_activity": "📋 النشاط",
    "panic_confirm": "🛑 سيتم إيقاف التداول وإغلاق كل صفقاتك المفتوحة في حساب OKX (بما فيها ما فتحته يدوياً)، وإيقاف كل بوتات الشبكة (Grid) في حسابك. هل أنت متأكد؟",
    "logout_confirm": "سيتم إلغاء وصول البوت وحذف بيانات الربط لديه. هل أنت متأكد؟",
    "welcome": "أهلاً بك. استخدم القائمة 👇",
    "declined": "لا مشكلة. لن يعمل البوت دون موافقتك على إخلاء المسؤولية. اضغط زر الموافقة عندما تريد.",
    "login_ok": "✅ تم ربط حسابك بنجاح. اختر المبلغ والطريقة من القائمة.",
    "login_timeout": "انتهت مهلة الرمز دون موافقة. اضغط «🔗 ربط المنصة (OKX / Binance)» من القائمة لإصدار رمز جديد.",
    "already_connected": "حسابك مرتبط بالفعل. يمكنك رؤية حالته من «📊 الحالة».",
    "not_connected": "حسابك غير مرتبط. اضغط «🔗 ربط المنصة (OKX / Binance)» من القائمة أولاً.",
    "need_consent": "يجب الموافقة على إخلاء المسؤولية أولاً. اضغط زر الموافقة أدناه.",
    "live_need_amount": "حدد المبلغ أولاً من «💰 المبلغ».",
    "live_confirm": "⚠️ تداول حقيقي بأموالك: قد تخسر جزءاً من المبلغ المخصص أو كله، ولا أحد يضمن الربح، والنتائج السابقة لا تضمن المستقبل. لن يُنفذ البوت صفقة إلا بإشارة تجتاز قواعد المخاطر، وكل صفقة لها وقف خسارة على OKX، ويمكنك الإيقاف أو إغلاق الكل في أي لحظة. اضغط الزر فقط إن كنت تقبل هذه المخاطر.",
    "live_set": "✅ الوضع الآن: حقيقي. المبلغ المخصص {amount} USDT. للإيقاف الفوري استخدم «⏸ إيقاف» أو «🛑 إغلاق الكل» من القائمة.",
    "strategy_set": "✅ الطريقة المختارة: {name}.\nاضغط «▶️ بدء التداول» من القائمة. وإن لم تفعّل التداول بعد فاضغط «⚙️ التفعيل».",
    "need_setup": "حدد المبلغ من «💰 المبلغ» والطريقة من «🎯 طريقة التداول» أولاً.",
    "resume_live_need": "الوضع الحقيقي يحتاج حساباً مربوطاً: اضغط «🔗 ربط المنصة (OKX / Binance)».",
    "why_none": "لا يوجد قرار تلقائي مسجل بعد. اختر «🤖 تلقائي» من «🎯 طريقة التداول» ثم «▶️ بدء التداول».",
    "kill_switch": "🛑 انخفض رصيدك التقديري 15% عن أعلى قمة، فأُغلقت كل الصفقات وأُوقف التداول. راجع «📑 التقرير» ثم قرر.",
    "logout_done": "تم إلغاء وصول البوت وحذف بيانات الربط. يمكنك أيضاً سحب الصلاحية من إعدادات حسابك في OKX. استخدم «🔗 ربط المنصة (OKX / Binance)» للربط من جديد.",
    "status": "الحالة:\n• الربط: {conn}\n• الوضع: {mode}\n• المبلغ: {amount}\n• التداول: {paused}",
})
TXT["en"].update({
    "menu_title": "Main menu 👇\n\n💰 Amount: {amount}\n🎯 Method: {strategy}\n⚙️ Mode: {mode}\n▶️ Trading: {run}",
    "btn_connect": "🔗 Link exchange (OKX / Binance)", "btn_amount": "💰 Amount", "btn_strategy": "🎯 Trading method", "btn_mode": "⚙️ Mode",
    "btn_pause": "⏸ Pause trading", "btn_resume": "▶️ Start trading",
    "btn_status": "📊 Status", "btn_positions": "📈 Positions", "btn_report": "📑 Report", "btn_why": "🤖 Why this decision?",
    "btn_panic": "🛑 Close all and stop", "btn_lang": "🌐 Language", "btn_disclaimer": "⚠️ Disclaimer", "btn_logout": "🚪 Log out",
    "btn_home": "🏠 Main menu", "btn_cancel": "↩️ Back", "btn_yes_panic": "✅ Yes, close everything", "btn_yes_logout": "✅ Yes, log out",
    "btn_live_yes": "✅ I confirm live trading",
    "btn_prices": "💹 Live prices", "btn_feed": "📡 Signal alerts", "btn_activity": "📋 Activity",
    "panic_confirm": "🛑 Trading will stop, ALL your open positions in your OKX account will be closed (including ones you opened by hand) and every contract grid bot in your account will be stopped. Are you sure?",
    "logout_confirm": "The bot's access will be revoked and its link data deleted. Are you sure?",
    "welcome": "Welcome. Use the menu 👇",
    "declined": "No problem. The bot will not work without your acceptance. Press the accept button when you are ready.",
    "login_ok": "✅ Account linked. Choose your amount and method from the menu.",
    "login_timeout": "The code expired without approval. Press «🔗 Link exchange (OKX / Binance)» in the menu for a new code.",
    "already_connected": "Your account is already linked. See it under «📊 Status».",
    "not_connected": "Your account is not linked. Press «🔗 Link exchange (OKX / Binance)» in the menu first.",
    "need_consent": "You must accept the disclaimer first. Press the accept button below.",
    "live_need_amount": "Set the amount first from «💰 Amount».",
    "live_confirm": "⚠️ Real trading with your own money: you can lose part or all of the allocated amount, nobody guarantees profit, and past results do not guarantee the future. The bot places a trade only on a signal that passes the risk rules, every trade has a stop loss on OKX, and you can pause or close all at any moment. Press the button only if you accept these risks.",
    "live_set": "✅ Mode is now: live. Allocated amount {amount} USDT. To stop immediately use «⏸ Pause» or «🛑 Close all» in the menu.",
    "strategy_set": "✅ Chosen method: {name}.\nPress «▶️ Start trading» in the menu. Check the mode with «⚙️ Mode».",
    "need_setup": "Set the amount from «💰 Amount» and the method from «🎯 Trading method» first.",
    "resume_live_need": "Live mode needs a linked account: press «🔗 Link exchange (OKX / Binance)».",
    "why_none": "No Auto decision recorded yet. Choose «🤖 Auto» in «🎯 Trading method», then «▶️ Start trading».",
    "kill_switch": "🛑 Your estimated equity fell 15% from its peak: all positions were closed and trading stopped. Review «📑 Report», then decide.",
    "logout_done": "Bot access revoked and link data deleted. You can also revoke it in your OKX account settings. Use «🔗 Link exchange (OKX / Binance)» to link again.",
    "status": "Status:\n• Linked: {conn}\n• Mode: {mode}\n• Amount: {amount}\n• Trading: {paused}",
})


TXT["ar"].update({
    "prices_title": "💹 الأسعار الحية (عقود OKX الدائمة)",
    "prices_foot": "🔄 تتحدث تلقائياً كل بضع ثوانٍ لمدة دقيقة تقريباً • {time} UTC",
})
TXT["en"].update({
    "prices_title": "💹 Live prices (OKX perpetuals)",
    "prices_foot": "🔄 Updates automatically every few seconds for about a minute • {time} UTC",
})

TXT["ar"]["digest"] = "📬 ملخص اليوم\n• أرباح/خسائر الصفقات المغلقة اليوم: {today} USDT ({n_today} صفقة)\n• صفقات مفتوحة: {n_open}\n• الإجمالي منذ البدء: {total} USDT ({n_total} صفقة، رابحة: {wins})\n\nتذكير: النتائج السابقة لا تضمن المستقبل."
TXT["en"]["digest"] = "📬 Daily summary\n• Closed P&L today: {today} USDT ({n_today} trades)\n• Open positions: {n_open}\n• Total since start: {total} USDT ({n_total} trades, winners: {wins})\n\nReminder: past results do not guarantee the future."

TXT["ar"].update({
    "card": "⚡ إشارة السوق\n\n{dot} {sym} ${price} · {chg}% خلال 24 ساعة\nالمؤشرات: {label}\nRSI {rsi} · وقف الخسارة {stop} · الهدف {tp}\n\n⚠️ مؤشرات فنية لا تضمن الربح. الضغط على الزر يفتح صفقة بوقف خسارة بمالك الحقيقي وفق مبلغك، بمخاطرة 1% منه.",
    "label_strong_buy": "شراء قوي", "label_strong_sell": "بيع قوي", "label_buy": "شراء", "label_sell": "بيع",
    "btn_long": "↗️ شراء {sym} (Long)", "btn_short": "↘️ بيع {sym} (Short)", "btn_next": "الإشارة التالية ⚡",
    "card_none": "لا توجد إشارة قوية الآن.", "card_stale": "تغيّر السعر أو انتهت صلاحية هذه الإشارة. اطلب «الإشارة التالية».",
    "card_exists": "لديك صفقة مفتوحة على هذه الأداة بالفعل.", "card_blocked": "لم تُفتح الصفقة (قواعد المخاطرة أو الحجم أو الرصيد). التفاصيل في الرسالة السابقة إن وجدت.",
    "feed_on": "✅ تنبيهات الإشارات: تعمل (بحد أقصى 5 يومياً، بين الساعة 05:00 و22:00 UTC).", "feed_off": "⏸ تنبيهات الإشارات: متوقفة.",
})
TXT["en"].update({
    "card": "⚡ Market signal\n\n{dot} {sym} ${price} · {chg}% in 24h\nIndicators: {label}\nRSI {rsi} · stop {stop} · target {tp}\n\n⚠️ Technical indicators do not guarantee profit. The button opens a stop-protected trade with your real money and amount, risking 1% of it.",
    "label_strong_buy": "strong buy", "label_strong_sell": "strong sell", "label_buy": "buy", "label_sell": "sell",
    "btn_long": "↗️ Buy {sym} (Long)", "btn_short": "↘️ Sell {sym} (Short)", "btn_next": "Next signal ⚡",
    "card_none": "No strong signal right now.", "card_stale": "The price moved or this signal expired. Ask for «Next signal».",
    "card_exists": "You already have an open position on this instrument.", "card_blocked": "The trade was not opened (risk rules, size or balance). See the previous message if any.",
    "feed_on": "✅ Signal alerts: on (max 5 a day, between 05:00 and 22:00 UTC).", "feed_off": "⏸ Signal alerts: off.",
})

TXT["ar"].update({
    "prot_stoploss": "حماية: ضُرب وقف الخسارة مرتين خلال 12 ساعة، فالدخول الجديد متوقف 12 ساعة",
    "prot_drawdown": "حماية: خسارة محققة تجاوزت 8% من مبلغك خلال 48 ساعة، فالدخول الجديد متوقف 24 ساعة",
    "prot_cooldown": "حماية: أُغلقت صفقة على هذه الأداة قبل أقل من 24 ساعة",
    "prot_lowprofit": "حماية: هذه الأداة خسرت في آخر 3 صفقات أو أكثر هذا الأسبوع، فهي محجوبة 48 ساعة",
    "prot_frequency": "حماية: بلغت الحد الأقصى للصفقات خلال 24 ساعة (كثرة الصفقات تأكل الربح بالرسوم)",
})
TXT["en"].update({
    "prot_stoploss": "protection: stop loss hit twice within 12h, new entries paused for 12h",
    "prot_drawdown": "protection: realized loss above 8% of your amount within 48h, new entries paused for 24h",
    "prot_cooldown": "protection: a trade on this instrument closed less than 24h ago",
    "prot_lowprofit": "protection: this instrument lost over 3+ trades this week, blocked for 48h",
    "prot_frequency": "protection: reached the cap on trades in 24h (too many trades let fees eat the edge)",
})

TXT["ar"].update({
    "ago_s": "قبل {n} ث", "ago_m": "قبل {n} د", "ago_h": "قبل {n} ساعة",
    "live_locked": "(التداول موقوف من الإدارة حالياً)",
    "settings_line": "⚙️ الإعدادات: وضع {mode} · طريقة {method} · مبلغ {amount} · فحص كل {interval} ث",
    "resumed_what": "ماذا يحدث الآن: يفحص البوت السوق تلقائياً ويدخل فقط عند إشارة تجتاز قواعد المخاطر، وكل صفقة لها وقف خسارة. ستصلك رسالة عند كل فتح أو إغلاق، وملخص يومي بعد 18:00 UTC. «📊 الحالة» تعرض حالة المحرك، و«📋 النشاط» آخر الأحداث.",
    "dash_title": "📊 لوحة البوت",
    "dash_state_running": "▶️ التداول: يعمل", "dash_state_paused": "⏸ التداول: متوقف",
    "dash_account": "🔗 حساب OKX: {conn}",
    "dash_engine_ok": "🟢 المحرك يعمل (آخر فحص {ago}، استغرق {ms} مللي ثانية)",
    "dash_engine_down": "🔴 المحرك لا يستجيب (آخر فحص {ago}). أبلغ المشرف.",
    "dash_engine_never": "🟡 المحرك لم يبدأ بعد.",
    "dash_pos": "📈 صفقات مفتوحة: {n} (غير محققة {unreal}) · نتيجة اليوم المحققة: {today} USDT",
    "dash_prot_ok": "🛡 الحمايات: لا قيود الآن", "dash_prot_on": "🛡 الحمايات مفعّلة: {why}",
    "dash_feed_on": "📡 تنبيهات الإشارات: تعمل", "dash_feed_off": "📡 تنبيهات الإشارات: متوقفة",
    "dash_decision": "🤖 آخر قرار تلقائي: {d}",
    "activity_title": "📋 آخر الأحداث (بتوقيت UTC):", "activity_none": "لا أحداث بعد.", "activity_foot": "الصفقات تظهر في «📈 الصفقات» و«📑 التقرير».",
    "ev_consent": "وافقت على إخلاء المسؤولية", "ev_login_started": "بدأ ربط الحساب", "ev_connected": "تم ربط الحساب", "ev_amount_set": "تحديد المبلغ",
    "ev_strategy": "اختيار الطريقة", "ev_mode": "تغيير الوضع", "ev_paused": "إيقاف التداول", "ev_resumed": "بدء التداول", "ev_opened": "فُتحت صفقة",
    "ev_closed": "أُغلقت صفقة", "ev_protection": "حماية منعت دخولاً", "ev_card_trade": "ضغط على بطاقة إشارة", "ev_skip_size": "تعذر الدخول",
    "ev_order_error": "فشل أمر", "ev_panic": "إغلاق الكل", "ev_logout": "تسجيل خروج", "ev_kill_switch": "إيقاف طارئ", "ev_live_blocked": "الحقيقي محجوب",
})
TXT["en"].update({
    "ago_s": "{n}s ago", "ago_m": "{n} min ago", "ago_h": "{n} h ago",
    "live_locked": "(trading is currently locked by the admin)",
    "settings_line": "⚙️ Settings: {mode} mode · {method} · amount {amount} · scan every {interval}s",
    "resumed_what": "What happens now: the bot scans the market automatically and enters only on a signal that passes the risk rules, every trade with a stop loss. You get a message on every open and close, and a daily summary after 18:00 UTC. «📊 Status» shows the engine state, «📋 Activity» the latest events.",
    "dash_title": "📊 Bot dashboard",
    "dash_state_running": "▶️ Trading: running", "dash_state_paused": "⏸ Trading: paused",
    "dash_account": "🔗 OKX account: {conn}",
    "dash_engine_ok": "🟢 Engine running (last scan {ago}, took {ms} ms)",
    "dash_engine_down": "🔴 Engine not responding (last scan {ago}). Tell the admin.",
    "dash_engine_never": "🟡 The engine has not started yet.",
    "dash_pos": "📈 Open positions: {n} (unrealized {unreal}) · realized today: {today} USDT",
    "dash_prot_ok": "🛡 Protections: no restrictions now", "dash_prot_on": "🛡 Protection active: {why}",
    "dash_feed_on": "📡 Signal alerts: on", "dash_feed_off": "📡 Signal alerts: off",
    "dash_decision": "🤖 Last automatic decision: {d}",
    "activity_title": "📋 Latest events (UTC):", "activity_none": "No events yet.", "activity_foot": "Trades are listed under «📈 Positions» and «📑 Report».",
    "ev_consent": "accepted the disclaimer", "ev_login_started": "account linking started", "ev_connected": "account linked", "ev_amount_set": "amount set",
    "ev_strategy": "method chosen", "ev_mode": "mode changed", "ev_paused": "trading paused", "ev_resumed": "trading started", "ev_opened": "position opened",
    "ev_closed": "position closed", "ev_protection": "a protection blocked an entry", "ev_card_trade": "tapped a signal card", "ev_skip_size": "entry skipped",
    "ev_order_error": "order failed", "ev_panic": "close all", "ev_logout": "logged out", "ev_kill_switch": "emergency stop", "ev_live_blocked": "live blocked",
})

TXT["ar"].update({
})
TXT["en"].update({
})


# ---- monetisation disclosure / referral ----
TXT["ar"].update({
    "fee_disclosure": "\n\n💬 شفافية: قد يحصل مشغّل البوت على جزء من رسوم تداول OKX التي تدفعها أصلاً (عمولة من المنصة)، ولا يُخصم منك شيء إضافي ولا نأخذ نسبة من أرباحك.",
    "no_account": "\n\nلا تملك حساباً في OKX؟ يمكنك التسجيل من هنا: {url}",
})
TXT["en"].update({
    "fee_disclosure": "\n\n💬 Transparency: the bot operator may receive a share of the OKX trading fees you already pay (a commission from the exchange). Nothing extra is charged to you and we take no share of your profits.",
    "no_account": "\n\nNo OKX account yet? You can sign up here: {url}",
})


# ---- copy-trading method + portfolio auto mode ----
TXT["ar"].update({
    "strat_copy": "👥 نسخ المتداولين", "name_copy": "نسخ المتداولين", "name_resmom": "الزخم المتبقي", "name_unlock": "بيع ما قبل فك التجميد",
    "desc_copy": "👥 نسخ المتداولين: يتابع البوت متداولين معلنين في نسخ التداول على OKX (يختار من سجلّهم العلني الذي يتحقق منه بنفسه: 15 صفقة على الأقل ومتوسط صافٍ موجب بعد الرسوم) وعندما يفتح أحدهم صفقة يفتح البوت صفقة مماثلة بحجمه هو ووقف خسارة ثابت 8% على المنصة، ويغلقها حين يغلق المتداول صفقته. اختبار على 90 يوماً: عامل الربح 1.56 بوقف 8% (1.82 في النصف الأول و1.29 في الثاني) وزال الأفضل مع وقف 2-3%. ليس مضموناً، وهو لا ينسخ بوتات مغلقة مثل جروك لأنها لا تنشر صفقاتها.",
    "strat_auto": "🤖 تلقائي (يقسّم المبلغ)", "name_auto": "التلقائي",
})
TXT["en"].update({
    "strat_copy": "👥 Copy traders", "name_copy": "Copy traders", "name_resmom": "Residual momentum", "name_unlock": "Pre-unlock short",
    "desc_copy": "👥 Copy traders: the bot follows public OKX copy-trading lead traders (picked from their public history, which it checks itself: at least 15 trades and a positive net mean after fees). When one opens a position the bot opens a similar one at its own size with a fixed 8% exchange-side stop, and closes it when the lead closes theirs. 90-day test: profit factor 1.56 with the 8% stop (1.82 first half, 1.29 second half); the edge vanished with a 2-3% stop. Not guaranteed. It cannot copy closed bots such as Grok because they publish no trades.",
    "strat_auto": "🤖 Auto (splits your amount)", "name_auto": "Auto",
})


# ---- short grid sleeve ----
TXT["ar"].update({
    "why_grid_too_small": "حصة شبكة البيع صغيرة جداً (الحد الأدنى للهامش {min} USDT)",
    "grid_reason": "شبكة بيع على OKX: نطاق {lo}–{hi}، {n} خلية",
})
TXT["en"].update({
    "why_grid_too_small": "the short-grid share is too small (minimum margin {min} USDT)",
    "grid_reason": "OKX short grid: range {lo}-{hi}, {n} cells",
})


# ---- lost OKX login ----
TXT["ar"].update({
    "relink_needed": "⚠️ انقطع ربط حسابك في OKX، فلا يستطيع البوت الآن متابعة صفقاتك الحقيقية أو إغلاقها. أوامر وقف الخسارة الموضوعة على المنصة باقية كما هي. أعد الربط من زر «🔗 ربط المنصة (OKX / Binance)» في القائمة.",
})
TXT["en"].update({
    "relink_needed": "⚠️ Your OKX link was lost, so the bot cannot follow or close your live positions right now. The stop losses already placed on the exchange stay in place. Relink with the \"🔗 Link exchange (OKX / Binance)\" button in the menu.",
})


# ---- risk engine, exchange reconciliation and monetisation ----
TXT["ar"].update({
    "disclaimer": (
        "⚠️ إخلاء مسؤولية وتنبيه مخاطر\n\n"
        "• هذا نظام تداول آلي تجريبي، وليس مستشاراً مالياً ولا يضمن أي ربح.\n"
        "• تداول العملات الرقمية والعقود الدائمة والرافعة قد يؤدي إلى خسارة جزء من رأس المال أو كله.\n"
        "• بعد ربط حساب OKX برابط ورمز رسميين، وتحديد المبلغ، والتأكيد الصريح، يمكن للمستخدم تفعيل التداول بمال حقيقي.\n"
        "• لا يطلب البوت كلمة مرور حسابك، ولا يستخدم مفتاح API إلا إذا اخترت هذه الطريقة بنفسك. لا يستدعي كود البوت أوامر السحب أو التحويل، لكن يجب مراجعة صلاحيات OAuth التي يعرضها موقع OKX قبل الموافقة.\n"
        "• توجد رسوم تداول وتمويل وانزلاق سعري، وقد تختلف النتائج الفعلية عن المحاكاة. النتائج السابقة لا تضمن المستقبل.\n"
        "• أنت المسؤول عن حسابك وعن المبلغ الذي تخصصه. لا تخصص أموالاً لا تتحمل خسارتها. يمكنك إيقاف فتح الصفقات الجديدة أو إغلاق صفقات البوت من القائمة.\n"
        "• قد يحصل مشغّل البوت على عمولة من OKX أو من الاشتراكات المدفوعة؛ تُعرض أي عمولة أو رسوم بوضوح قبل استخدامها.\n• لمشكلات الفواتير أو الاسترداد استخدم /paysupport."
    ),
    "live_confirm": "⚠️ أنت على وشك تفعيل التداول الحقيقي بأموالك. قد تخسر جزءاً من المبلغ أو كله. يبدأ التنفيذ فقط بعد اجتياز الإشارة لقواعد المخاطر، لكن وقف الخسارة لا يضمن سعراً أو خسارة قصوى أثناء الفجوات أو الأعطال. اضغط زر التأكيد فقط إذا كنت تقبل ذلك.",
    "panic_done": "🛑 أُوقف فتح الصفقات الجديدة. أُغلقت محلياً {n} صفقة.",
    "panic_err": "🛑 أُوقف فتح الصفقات الجديدة، لكن بقيت صفقات حقيقية لم يؤكد OKX إغلاقها. افتح تطبيق OKX وتحقق منها فوراً؛ لن يحذف البوت سجلاتها أو ربط الحساب.",
    "why_portfolio_risk": "بلغت المحفظة حد المخاطرة المسموح به؛ لن يضيف البوت تعرّضاً جديداً.",
    "order_recovered": "✅ تمت استعادة متابعة الأمر السابق من OKX: {inst}، الدخول {entry}، العقود {contracts}.",
    "why_min_contract_too_risky": "أصغر أمر قابل للتنفيذ {min_notional} USDT. خسارة الوقف المقدرة شاملة تكاليف التنفيذ {stop_risk} USDT عند مسافة وقف {stop_pct}%. ميزانية مخاطرة الصفقة المتاحة {risk_budget} USDT؛ لذلك رُفض الدخول لحماية رأس المال.",
    "why_grid_min_unavailable": "لم تُرجع OKX الحد الأدنى الدقيق للاستثمار في هذه الشبكة الحقيقية؛ رفض البوت التخمين في الهامش المطلوب.",
    "why_risk_budget_exhausted": "ميزانية المخاطرة المخصصة لهذه الصفقة انتهت.",
    "why_spread_too_wide": "فرق سعر الشراء والبيع أكبر من الحد المسموح.",
    "reconcile_pending": "ℹ️ ما زالت OKX لم ترسل التسوية النهائية لصفقة {inst}. أعيد المحاولة تلقائياً، والتداول على باقي الأدوات مستمر.",
    "position_size_mismatch": "⚠️ حجم مركز {inst} في OKX أكبر من سجل البوت أو لا يطابقه (تعديل يدوي على الأرجح). لن ألمس الزيادة، والتداول على باقي الأدوات مستمر.",
    "order_uncertain": "ℹ️ لم تتأكد بعد نتيجة أمر {inst}. أتحقق منه في OKX دون إعادة إرساله، ثم يستمر التداول تلقائياً.",
    "stop_missing": "⚠️ لم يظهر أمر وقف الخسارة الخاص بصفقة {inst} في OKX، فتعذّر تحريك الوقف. تحقق من وجود وقف خسارة على المركز في OKX.",
    "panic_managed_result": "🛑 توقف فتح الصفقات الجديدة. صفقات محلية أُغلقت: {paper}. طلبات إغلاق صفقات حقيقية أُرسلت: {live}. صفقات تحتاج تحققاً يدوياً أو مصالحة من OKX: {skipped}. قد يستغرق تسجيل التسوية بعض الوقت؛ لا تُلغِ الربط الآن.",
    "logout_blocked_positions": "لا يمكن تسجيل الخروج بينما توجد {n} صفقة يديرها البوت. أوقف التداول ثم أغلق أو سوِّ كل المراكز أولاً؛ حذف الربط الآن يمنع متابعة وقفها وتسويتها.",
    "logout_blocked_pending_order": "لا يمكن تسجيل الخروج بينما توجد أوامر تداول غير محسومة. سيواصل البوت فحص نتيجة الأمر لدى OKX؛ تحقق من مركزك قبل إزالة الربط.",
    "panic_pending_order": "⚠️ يوجد أمر سابق لم تتأكد نتيجته بعد. لن نعيد إرساله؛ سيستمر التحقق منه حتى نعرف هل أنشأ مركزاً في OKX.",
    "btn_analytics": "📊 التحليل الكمي",
    "btn_plans": "⭐ الخطط المدفوعة",
    "plan_offer": "⭐ Quant Pro\nتحليل متقدم لسجل صفقات البوت: نسبة الفوز، معامل الربحية، التوقع الرياضي، متوسط الربح والخسارة، أقصى تراجع وسلاسل الخسائر، مع تفصيل حسب الاستراتيجية.\nالسعر: {stars} نجمة Telegram لمدة {days} يوماً (دفعة واحدة، غير متجددة تلقائياً). التداول الأساسي يبقى متاحاً دون اشتراك.",
    "plan_active": "⭐ اشتراك Quant Pro فعال. المتبقي تقريباً {days} يوماً و{hours} ساعة.",
    "plan_invoice_title": "OKX Quant Analytics Pro",
    "plan_invoice_description": "تحليلات كمية متقدمة لسجل صفقاتك لمدة {days} يوماً. دفعة واحدة عبر Telegram Stars.",
    "plan_invoice_line": "Quant Pro لمدة 30 يوماً",
    "payment_invalid": "تعذر التحقق من عملية الدفع أو أن بيانات الفاتورة غير مطابقة. لم يُفعّل الاشتراك.",
    "payment_already_recorded": "تم تسجيل هذه الدفعة سابقاً؛ لم نمدد الاشتراك مرة ثانية.",
    "payment_activation_failed": "وصل إشعار الدفع، لكن لم يكتمل تفعيل الاشتراك. احتفظ بإيصال Telegram وتواصل مع الدعم.",
    "payment_success": "✅ تم تفعيل Quant Pro لمدة {days} يوماً. استخدم زر «📊 التحليل الكمي» لفتح التقرير.",
    "analytics_title": "📊 Quant Pro — تحليل سجل الصفقات المغلقة",
    "analytics_counts": "الصفقات: {n} | الرابحة: {wins} | الخاسرة: {losses} | الفوز: {win_rate:.1f}%",
    "analytics_profit": "صافي النتيجة: {pnl:+.2f} USDT | التوقع لكل صفقة: {expectancy:+.3f} | Profit Factor: {pf}",
    "analytics_drawdown": "أقصى تراجع محقق تقريبي: {amount:.2f} USDT ({pct:.2f}% من المبلغ المخصص) | أطول سلسلة خسائر: {streak}",
    "analytics_averages": "متوسط الربح: {win:.3f} USDT | متوسط الخسارة: {loss:.3f} USDT",
    "analytics_by_strategy": "حسب الاستراتيجية:",
    "analytics_note": "هذا تقرير تاريخي لسجل البوت وليس توقعاً أو توصية. بعض الصفقات القديمة المسجلة قبل المصالحة قد لا تتضمن تسوية OKX الكاملة.",
    "btn_support": "💬 دعم الدفع",
    "desc_momentum4h": "🧠 الاحترافي: يتبع الزخم على شموع 4 ساعات في 5 عملات سائلة (BTC وETH وSOL وXRP وDOGE)، شراء فقط حين يكون BTC فوق متوسط 100 يوم. وقف أولي ومتحرك 3.5×ATR. نتائج الاختبار المنشورة خط أساس تاريخي قبل نموذج المخاطر الحالي، ولا تمثل نتيجة النسخة الجديدة أو وعداً بالعائد.",
    "desc_trend": "📈 الاتجاه: اختراق قناة Donchian 55/20 على BTC وETH وSOL مع وقف ATR. نتائج الاختبار المنشورة تاريخية وبعينة محدودة؛ يجب انتظار تقرير إعادة الاختبار بعد تحديث أحجام المراكز وميزانية المخاطر قبل الاستناد إليها.",
    "desc_auto": "🤖 التلقائي: لا يوزع المال بأوزان ثابتة فقط. يصنف حالة BTC اليومية إلى صعود أو هبوط أو عرضي أو انتقالي أو تقلب مرتفع أو بيانات غير كافية. يحسب درجة أدلة كمية من ADX (40%) والزخم 20 يوماً (35%) ومحاذاة EMA (25%) ويخفض المخاطرة مع التقلب. يختار Trend وCopy وMeme، ولا يسمح بشبكة البيع إلا في هبوط مؤكد. وقد يضيف زخم 4 ساعات بحصة لا تتجاوز 5% تحت المراقبة، ويُسحب تلقائياً إن ساء أداؤه. يفحص التمويل والسبريد والفائدة المفتوحة قبل الدخول، ويمنع الصفقات عند البيانات المفقودة أو تجاوز مخاطرة المحفظة. يحتفظ بما لا يقل عن 20% نقداً، وقد يبقى نقداً بالكامل. هذا نظام نقاط حتمي قابل للتفسير وليس شبكة عصبية مدربة.",
    "support_unavailable": "تعذر إرسال طلب الدعم حالياً. احتفظ بإيصال Telegram وحاول مجدداً لاحقاً.",
    "support_received": "تم إرسال طلبك إلى فريق الدعم مع مرجع آخر دفعة مسجلة. احتفظ بإيصال Telegram وأرسل تفاصيل المشكلة عند الحاجة.",
    "refund_admin_only": "هذا الأمر مخصص للمشرف فقط.",
    "refund_usage": "الاستخدام: /refund <telegram_user_id> <telegram_payment_charge_id>",
    "refund_not_latest": "لا يمكن استرداد هذه الدفعة: يجب أن تكون أحدث دفعة مدفوعة وغير مستردة لهذا المستخدم.",
    "refund_failed": "لم يكتمل الاسترداد لدى Telegram. لم نغيّر حالة الاشتراك المحلية.",
    "refund_manual_review": "أكد Telegram الاسترداد، لكن تعذّر تحديث سجل الاشتراك. أُنشئ سجل مراجعة للمشرف؛ تحقق من حالة الدفع يدوياً.",
    "refund_user_notice": "تم رد دفعة Quant Pro الخاصة بك وإلغاء صلاحية الاشتراك المرتبطة بها.",
    "refund_success": "تم استرداد أحدث دفعة Quant Pro للمستخدم {uid} وإلغاء اشتراكها."
})
TXT["en"].update({
    "disclaimer": (
        "⚠️ Risk disclaimer\n\n"
        "• This is an experimental automated trading system, not financial advice, and it does not guarantee profit.\n"
        "• Crypto perpetuals and leverage can cause you to lose part or all of the allocated capital.\n"
        "• After linking an OKX account through its official link-and-code flow, setting an allocation and explicitly confirming, a user may activate real-money trading.\n"
        "• The bot does not ask for your account password and uses an API key only if you choose that method yourself. Its command allowlist does not call withdrawal or transfer commands, but review the OAuth permissions shown by OKX before approving.\n"
        "• Trading fees, funding and slippage apply; actual fills can differ from simulations. Past results do not guarantee future results.\n"
        "• You remain responsible for your account and allocated amount. Never allocate money you cannot afford to lose. You can stop new entries or close bot-managed positions from the menu.\n"
        "• The operator may receive disclosed OKX referral/fee commissions or paid-subscription revenue.\n• For invoice or refund help, use /paysupport."
    ),
    "live_confirm": "⚠️ You are about to enable real-money trading. You can lose part or all of the allocated amount. Orders are submitted only after a signal passes risk rules, but a stop loss cannot guarantee a price or maximum loss during gaps or outages. Press confirm only if you accept these risks.",
    "panic_done": "🛑 New entries are paused. {n} position(s) were closed locally.",
    "panic_err": "🛑 New entries are paused, but some live positions were not confirmed closed by OKX. Check them in the OKX app immediately; the bot will retain their records and account link.",
    "why_portfolio_risk": "The portfolio risk budget is exhausted; no additional exposure will be opened.",
    "order_recovered": "✅ The previous order was recovered from OKX: {inst}, entry {entry}, contracts {contracts}.",
    "why_min_contract_too_risky": "Smallest executable order: {min_notional} USDT. Estimated stop loss including execution costs: {stop_risk} USDT at a {stop_pct}% stop distance. Available trade-risk budget: {risk_budget} USDT; entry was rejected to protect capital.",
    "why_grid_min_unavailable": "OKX did not return the exact minimum investment for this live grid. The bot refused to guess the required margin.",
    "why_risk_budget_exhausted": "This trade's allocated risk budget is exhausted.",
    "why_spread_too_wide": "The bid/ask spread is wider than the allowed limit.",
    "reconcile_pending": "ℹ️ OKX has not sent the final settlement for {inst} yet. I keep retrying; trading on other instruments continues.",
    "position_size_mismatch": "⚠️ The {inst} position at OKX does not match the bot ledger (likely a manual change). I will not touch the extra size; trading on other instruments continues.",
    "order_uncertain": "ℹ️ The {inst} order outcome could not be confirmed yet. I am checking OKX without resubmitting it, then trading continues automatically.",
    "stop_missing": "⚠️ The stop-loss order for {inst} was not found at OKX, so the stop could not be moved. Check that the position has a stop loss in OKX.",
    "panic_managed_result": "🛑 New entries are paused. Local positions closed: {paper}. Live close requests sent: {live}. Positions needing manual review or OKX reconciliation: {skipped}. Settlement may take time; do not unlink the account yet.",
    "logout_blocked_positions": "Logout is blocked while {n} bot-managed position(s) remain. Pause trading and close or reconcile all positions first; deleting the link now would prevent monitoring and settlement.",
    "logout_blocked_pending_order": "Logout is blocked while an order outcome is unresolved. The bot will keep querying OKX; verify whether a position was created before unlinking.",
    "panic_pending_order": "⚠️ A previous order is still unresolved. It will not be resubmitted; the bot will keep checking OKX until it knows whether a position was created.",
    "btn_analytics": "📊 Quant analytics",
    "btn_plans": "⭐ Paid plans",
    "plan_offer": "⭐ Quant Pro\nAdvanced analytics for the bot's closed-trade ledger: win rate, profit factor, expectancy, average wins/losses, maximum drawdown, losing streaks and strategy breakdown.\nPrice: {stars} Telegram Stars for {days} days (one-time payment, no automatic renewal). Core trading remains available without a subscription.",
    "plan_active": "⭐ Quant Pro is active. Approximately {days} days and {hours} hours remain.",
    "plan_invoice_title": "OKX Quant Analytics Pro",
    "plan_invoice_description": "Advanced quantitative analytics of your trade history for {days} days. One-time Telegram Stars payment.",
    "plan_invoice_line": "Quant Pro — 30 days",
    "payment_invalid": "The payment could not be verified or the invoice details did not match. No subscription was activated.",
    "payment_already_recorded": "This payment was already recorded; the subscription was not extended twice.",
    "payment_activation_failed": "Telegram confirmed payment, but subscription activation did not complete. Keep your Telegram receipt and contact support.",
    "payment_success": "✅ Quant Pro is active for {days} days. Use the «📊 Quant analytics» button to open the report.",
    "analytics_title": "📊 Quant Pro — closed-trade analytics",
    "analytics_counts": "Trades: {n} | Wins: {wins} | Losses: {losses} | Win rate: {win_rate:.1f}%",
    "analytics_profit": "Net P&L: {pnl:+.2f} USDT | Expectancy/trade: {expectancy:+.3f} | Profit factor: {pf}",
    "analytics_drawdown": "Approx. realized max drawdown: {amount:.2f} USDT ({pct:.2f}% of allocation) | Longest losing streak: {streak}",
    "analytics_averages": "Average win: {win:.3f} USDT | Average loss: {loss:.3f} USDT",
    "analytics_by_strategy": "By strategy:",
    "analytics_note": "This is a historical report, not a forecast or recommendation. Some legacy trade records created before exchange reconciliation may not include final OKX settlement.",
    "btn_support": "💬 Payment support",
    "desc_momentum4h": "🧠 Pro: 4-hour momentum on five liquid coins (BTC, ETH, SOL, XRP, DOGE), long only while BTC is above its 100-day average. 3.5xATR initial and trailing stop. Published results are a historical baseline from before the current risk engine, not a return promise.",
    "desc_trend": "📈 Trend: Donchian 55/20 breakouts on BTC, ETH and SOL with an ATR stop. Published results are historical and based on a small sample; wait for the rerun using the current sizing and portfolio-risk model before relying on them.",
    "desc_auto": "🤖 Auto is not just a fixed-weight splitter. It classifies BTC daily conditions as uptrend, downtrend, sideways, transition, high volatility or insufficient data. It computes a transparent evidence score from ADX (40%), 20-day momentum (35%) and EMA alignment (25%), then reduces risk for volatility. It selects Trend, Copy and Meme, and allows Short Grid only in a confirmed downtrend. It may add 4H momentum on probation with at most 5% of your amount; it is removed automatically if its results turn bad. Funding, spread and open interest are checked before entries; missing data or exhausted portfolio risk blocks new entries. At least 20% stays in cash, and Auto may stay entirely in cash. This is deterministic, explainable scoring—not a trained neural network.",
    "support_unavailable": "Payment support could not be forwarded right now. Keep your Telegram receipt and try again later.",
    "support_received": "Your request was forwarded to the support administrators with your latest recorded payment reference. Keep your Telegram receipt and send any additional details if needed.",
    "refund_admin_only": "This command is restricted to administrators.",
    "refund_usage": "Usage: /refund <telegram_user_id> <telegram_payment_charge_id>",
    "refund_not_latest": "This payment cannot be refunded here: it must be the user's latest paid and unrefunded charge.",
    "refund_failed": "Telegram did not complete the refund. The local subscription status was not changed.",
    "refund_manual_review": "Telegram confirmed the refund, but the local subscription record could not be updated. An admin review record was created; verify the payment manually.",
    "refund_user_notice": "Your Quant Pro payment has been refunded and the associated subscription entitlement has been cancelled.",
    "refund_success": "The latest Quant Pro payment for user {uid} was refunded and its subscription was cancelled."
})


# ---- capital, button guide and opt-in service announcements ----
TXT["ar"].update({
    "btn_add_capital": "➕ إضافة رأس مال",
    "btn_help": "❔ شرح الأزرار",
    "btn_announcements": "🔔 الإعلانات العامة",
    "amount_pick": "حدد إجمالي رأس المال الذي تسمح للبوت بإدارته (USDT). هذا يغيّر السقف الإجمالي ولا يضيف إيداعاً إلى OKX.\nالمبلغ الحالي: {current}.\n\nلزيادة المبلغ فوق الحالي دون إيقاف البوت، استخدم زر «➕ إضافة رأس مال».",
    "amount_set": "✅ تم تحديث إجمالي رأس المال من {previous} إلى {amount} USDT. لم تتغير الصفقات المفتوحة؛ ستُستخدم القيمة الجديدة عند تقييم فرص الدخول التالية.",
    "amount_balance_check_failed": "تعذر التحقق من رصيد OKX المتاح الآن؛ لم يتم تعديل رأس المال. حاول مجدداً بعد عودة الاتصال.",
    "amount_exceeds_balance": "لا يمكن اعتماد الزيادة المطلوبة ({need} USDT) لأن الرصيد الحر في OKX هو {avail} USDT فقط. أودع USDT في حساب التداول أولاً ثم أعد المحاولة.",
    "add_capital_first_set": "حدد رأس المال الابتدائي أولاً من زر «💰 المبلغ»، ثم يمكنك إضافة زيادة إليه.",
    "add_capital_prompt": "💰 رأس المال المخصص حالياً: {current} USDT.\n\nاكتب مقدار الزيادة فقط، وليس الإجمالي الجديد. مثال: اكتب 5 لإضافة 5 USDT.\n\nلن يوقف البوت أو يعيد تشغيله، ولن يغير أحجام الصفقات المفتوحة. في الوضع الحقيقي يجب أن يكون المبلغ الإضافي متاحاً في رصيد OKX الحر. هذه العملية لا تنقل الأموال ولا تودعها.",
    "add_capital_invalid": "اكتب قيمة موجبة وصحيحة للزيادة، مثل 5 أو 10. لم يحدث أي تغيير.",
    "capital_added": "✅ أُضيف {added} USDT إلى تخصيص التداول. الإجمالي الجديد: {total} USDT.\nلم تتغير الصفقات المفتوحة ({positions})، ولم يُنفذ أي تحويل مالي. الصفقات الجديدة فقط ستُحسب على السقف الجديد.",
    "dash_announcements_on": "🔔 الإعلانات العامة من إدارة البوت: مفعّلة",
    "dash_announcements_off": "🔕 الإعلانات العامة من إدارة البوت: متوقفة",
    "announcements_on": "✅ ستصلك إعلانات إدارة البوت المهمة. رسائل فتح/إغلاق الصفقات والتنبيهات التشغيلية ليست ضمن هذا المفتاح.",
    "announcements_off": "🔕 أوقفت الإعلانات العامة. ستظل رسائل صفقاتك وإشعارات الأمان والتداول الضرورية تصلك.",
    "help_text": (
        "❔ دليل الأزرار\n\n"
        "🔗 ربط المنصة (OKX / Binance): يفتح رابطاً ورمزاً توافق عليهما داخل موقع OKX الرسمي؛ لا ترسل كلمة مرور. ويمكنك اختيار الربط بمفتاح API (قراءة وتداول فقط، دون سحب) كطريقة بديلة أثبت. لا ينقل أموالاً.\n"
        "💰 المبلغ: يحدد الإجمالي الذي يسمح للمحرك بإدارته، وليس مبلغ إيداع. تغييره لا يوقف البوت، لكن الزيادة في الوضع الحقيقي تتطلب رصيداً حراً إضافياً.\n"
        "➕ إضافة رأس مال: اكتب مقدار الزيادة فقط؛ يضيفه البوت إلى التخصيص الحالي دون إعادة تشغيل. المراكز القائمة تبقى كما هي، والزيادة تؤثر في الصفقات الجديدة.\n"
        "🎯 طريقة التداول: اختر استراتيجية؛ «التلقائي» يوزع رأس المال على الأقسام المؤهلة ولا يفتح صفقة لمجرد وجود رصيد.\n"
        "⚙️ التفعيل: التداول بمال حقيقي، ويبدأ بعد ربط OKX وتأكيدك الصريح.\n"
        "▶️ بدء التداول / ⏸ إيقاف التداول: يسمحان أو يمنعان فتح صفقات جديدة. الإيقاف لا يغلق الصفقات المفتوحة؛ يستمر المحرك بإدارتها.\n"
        "📊 الحالة: تعرض حالة المحرك والرصيد والصفقات والحمايات. 📈 الصفقات: تعرض المراكز التي يتابعها هذا البوت.\n"
        "💹 أسعار حية: تعرض أسعار السوق لفترة قصيرة. 📑 التقرير: ملخص النتائج المحققة وغير المحققة. 📋 النشاط: سجل آخر أحداث حسابك.\n"
        "🤖 لماذا قرر؟: يشرح آخر توزيع وقرار للوضع التلقائي.\n"
        "📡 تنبيهات الإشارات: تشغيل/إيقاف بطاقات فرص السوق الاختيارية؛ الضغط على شراء/بيع داخل البطاقة قد يفتح صفقة وفق وضعك ومخاطرتك.\n"
        "🛑 إغلاق الكل وإيقاف: يوقف الدخول ويغلق المراكز التي فتحها هذا البوت فقط، ولا يلمس صفقاتك اليدوية الأخرى.\n"
        "🔔 الإعلانات العامة: تفعيل أو إيقاف رسائل الإدارة الجماعية فقط؛ لا يعطل تنبيهات الصفقات والأمان.\n"
        "⭐ الخطط المدفوعة: اشتراك شهري بنجوم تلجرام لبعض طرق المال الحقيقي وللتحليل؛ الوضع اليدوي وطريقة «الاتجاه» وكل أزرار الأمان مجانية.\n"
        "🌐 اللغة: العربية أو الإنجليزية. ⚠️ إخلاء المسؤولية: يوضح المخاطر. 🚪 تسجيل خروج: يلغي الربط بعد تسوية المراكز والأوامر التي يتابعها البوت.\n\n"
        "مهم: الوضع التلقائي يحتفظ عادةً بما لا يقل عن 20% نقداً، وتبقى الأقسام التي لا تجد فرصة دون استثمار. لا توجد أرباح مضمونة."
    ),
    "broadcast_admin_only": "هذا الأمر مخصص لإدارة البوت فقط.",
    "broadcast_prompt": "📣 أرسل نص الإعلان الذي تريد إرساله إلى المستخدمين الذين وافقوا على الإعلانات العامة. ستظهر لك معاينة وعدد المستلمين قبل التأكيد.\nللإلغاء أرسل /cancel.",
    "broadcast_invalid": "النص فارغ أو يتجاوز حد Telegram البالغ 4096 حرفاً. أرسل نصاً أقصر أو /cancel.",
    "broadcast_preview": "معاينة الإعلان. المستلمون الموافقون حالياً: {count}. لن تُرسل الرسالة إلا بعد ضغط تأكيد الإرسال.",
    "broadcast_confirm": "✅ تأكيد الإرسال",
    "broadcast_cancel": "❌ إلغاء",
    "broadcast_cancelled": "تم إلغاء الإعلان؛ لم تُرسل أي رسالة.",
    "broadcast_expired": "انتهت جلسة المعاينة أو لم يعد نص الإعلان متاحاً. ابدأ من جديد باستخدام /broadcast.",
    "broadcast_busy": "يوجد إرسال جماعي آخر قيد التنفيذ؛ لم يبدأ هذا الإعلان.",
    "broadcast_sending": "بدأ إرسال الإعلان إلى {count} مستخدم وافقوا على إعلانات الإدارة. يتم الإرسال ضمن الحد المجاني؛ لا توجد تكلفة Stars.",
    "broadcast_progress": "تقدم الإرسال: {done}/{total} · تم التسليم: {sent}.",
    "broadcast_complete": "انتهى الإرسال. إجمالي المستلمين: {total} · تم التسليم: {sent} · تعذر الوصول/إلغاء الحظر: {blocked} · أخطاء أخرى: {failed}. تم استبعاد الحسابات التي منعت البوت من الإعلانات لاحقاً.",
    "input_cancelled": "تم إلغاء الإدخال الحالي. لم يتغير رأس المال ولم يُرسل إعلان."
})
TXT["en"].update({
    "btn_add_capital": "➕ Add capital",
    "btn_help": "❔ Button guide",
    "btn_announcements": "🔔 Public announcements",
    "amount_pick": "Set the total capital budget the bot may manage (USDT). This changes the total allocation; it does not deposit funds into OKX.\nCurrent allocation: {current}.\n\nTo increase the existing amount without pausing the bot, use «➕ Add capital».",
    "amount_set": "✅ Total allocation updated from {previous} to {amount} USDT. Open positions were not changed; the new value is used when evaluating future entries.",
    "amount_balance_check_failed": "Could not verify your available OKX balance; the allocation was not changed. Try again when the connection is back.",
    "amount_exceeds_balance": "The requested increase ({need} USDT) exceeds your free OKX balance ({avail} USDT). Add USDT to your trading account, then try again.",
    "add_capital_first_set": "Set your initial allocation first with «💰 Amount», then you can add to it.",
    "add_capital_prompt": "💰 Current allocation: {current} USDT.\n\nType only the amount to add, not the new total. Example: enter 5 to add 5 USDT.\n\nThe bot will not pause or restart, and open position sizes will not change. In live mode, the extra amount must be available in your free OKX balance. This action does not transfer or deposit funds.",
    "add_capital_invalid": "Enter a positive, valid increment such as 5 or 10. Nothing was changed.",
    "capital_added": "✅ Added {added} USDT to your trading allocation. New total: {total} USDT.\nOpen positions are unchanged ({positions}); no funds were transferred. Only future entries use the new budget.",
    "dash_announcements_on": "🔔 Owner announcements: enabled",
    "dash_announcements_off": "🔕 Owner announcements: disabled",
    "announcements_on": "✅ You will receive important owner announcements. Trade execution/exit and essential safety notifications are not controlled by this setting.",
    "announcements_off": "🔕 Public announcements disabled. Your trade and essential safety notifications will still be delivered.",
    "help_text": (
        "❔ Button guide\n\n"
        "🔗 Link OKX: opens an official OKX link and one-time code. Never send a password. You may instead link with an API key (Read and Trade only, never Withdraw) as a more stable alternative. It does not transfer funds.\n"
        "💰 Amount: sets the total budget available to the engine; it is not a deposit. Changing it does not stop the bot. Live increases require additional free balance.\n"
        "➕ Add capital: enter only the increment. It increases the current allocation without restarting. Open positions stay unchanged; future entries use the larger budget.\n"
        "🎯 Trading method: choose a strategy. Auto allocates capital to eligible sleeves; it does not open a trade merely because funds exist.\n"
        "⚙️ Activate: Real money only; it starts after you link OKX and confirm.\n"
        "▶️ Start / ⏸ Pause: allow or block new entries. Pause does not close open positions; the engine keeps managing them.\n"
        "📊 Status shows engine, balance, positions and protections. 📈 Positions lists bot-managed positions.\n"
        "💹 Live prices shows market prices briefly. 📑 Report summarizes realized/unrealized results. 📋 Activity lists recent account events.\n"
        "🤖 Why this decision explains the latest Auto allocation.\n"
        "📡 Signal alerts toggles optional market cards; tapping Buy/Sell on a card can open a trade under your current mode and risk limits.\n"
        "🛑 Close all and stop pauses entries and closes positions opened by this bot only; manual OKX positions are not touched.\n"
        "🔔 Public announcements controls owner broadcast messages only; trade and safety notifications remain enabled.\n"
        "⭐ Paid plans: a monthly Telegram Stars subscription for some real-money methods and the analytics; manual mode, the Trend method and all safety buttons are free.\n"
        "🌐 Language switches Arabic/English. ⚠️ Disclaimer explains risk. 🚪 Log out revokes the link after bot-managed positions and pending orders are reconciled.\n\n"
        "Important: Auto normally keeps at least 20% in cash. Sleeves without an eligible opportunity remain uninvested. Profits are not guaranteed."
    ),
    "broadcast_admin_only": "This command is restricted to bot administrators.",
    "broadcast_prompt": "📣 Send the announcement text for users who opted in to owner announcements. You will see a preview and recipient count before confirming.\nSend /cancel to abort.",
    "broadcast_invalid": "The text is empty or exceeds Telegram's 4096-character limit. Send a shorter message or /cancel.",
    "broadcast_preview": "Announcement preview. Current opted-in recipients: {count}. Nothing is sent until you press Confirm.",
    "broadcast_confirm": "✅ Confirm send",
    "broadcast_cancel": "❌ Cancel",
    "broadcast_cancelled": "Announcement cancelled; no messages were sent.",
    "broadcast_expired": "The preview session expired or the announcement text is unavailable. Start again with /broadcast.",
    "broadcast_busy": "Another broadcast is in progress; this announcement was not started.",
    "broadcast_sending": "Sending to {count} opted-in users. Delivery is rate-limited within Telegram's free tier; no Stars are spent.",
    "broadcast_progress": "Broadcast progress: {done}/{total} · delivered: {sent}.",
    "broadcast_complete": "Broadcast finished. Recipients: {total} · delivered: {sent} · blocked/inaccessible: {blocked} · other errors: {failed}. Users who blocked the bot were opted out for future announcements.",
    "input_cancelled": "Current input cancelled. No capital was changed and no announcement was sent."
})


# ---- clarify action-specific confirmation screens and absolute amount input ----
TXT["ar"].update({
    "amount_type": "اكتب إجمالي رأس المال الجديد بالأرقام (وليس مقدار الزيادة). للزيادة فوق الحالي استخدم «➕ إضافة رأس مال». الحد الأدنى {min} USDT.",
    "mode_pick": "تفعيل التداول: يرسل البوت أوامر إلى حساب OKX المرتبط بمالك الحقيقي، ويتطلب موافقتك الصريحة. يمكن أن تخسر رأس المال.",
    "panic_confirm": "🛑 سيتم إيقاف فتح الصفقات الجديدة وإغلاق المراكز التي فتحها هذا البوت ويتابعها فقط. لن يغلق الصفقات اليدوية أو المراكز الأخرى غير المسجلة في هذا البوت. قد تتطلب بعض عمليات الإغلاق تسوية من OKX. هل تؤكد؟"
});
TXT["en"].update({
    "amount_type": "Enter the new TOTAL allocation, not the increment. To increase the current amount, use «➕ Add capital». Minimum {min} USDT.",
    "mode_pick": "Activate trading: the bot sends orders to your linked OKX account with your real money, after your explicit confirmation. You can lose capital.",
    "panic_confirm": "🛑 This pauses new entries and closes only positions opened and tracked by this bot. It will NOT close manual trades or other positions not recorded by this bot. Some closures may still require OKX reconciliation. Confirm?"
});


# ---- precise emergency-action label ----
TXT["ar"].update({"btn_panic": "🛑 إيقاف وإغلاق صفقات البوت"});
TXT["en"].update({"btn_panic": "🛑 Stop & close bot positions"});

# ---- administrator broadcast menu item ----
TXT["ar"].update({"btn_broadcast": "📣 بث إعلان للمستخدمين"});
TXT["en"].update({"btn_broadcast": "📣 Broadcast announcement"});


# ---- unified capital control and native Telegram live reply streaming ----
for _lang in ("ar", "en"):
    for _key in (
        "btn_add_capital", "btn_announcements", "btn_broadcast",
        "dash_announcements_on", "dash_announcements_off", "announcements_on", "announcements_off",
        "add_capital_first_set", "add_capital_prompt", "add_capital_invalid", "capital_added",
        "broadcast_admin_only", "broadcast_prompt", "broadcast_invalid", "broadcast_preview",
        "broadcast_confirm", "broadcast_cancel", "broadcast_cancelled", "broadcast_expired",
        "broadcast_busy", "broadcast_sending", "broadcast_progress", "broadcast_complete",
    ):
        TXT[_lang].pop(_key, None)

TXT["ar"].update({
    "btn_amount": "💰 رأس المال",
    "amount_pick": (
        "💰 رأس المال المخصص حالياً: {current} USDT.\n\n"
        "اكتب الإجمالي الجديد الذي تريد أن يديره البوت، وليس مقدار الزيادة.\n"
        "مثال: إذا كان المبلغ الحالي 10 وتريد أن يصبح 15، فاكتب 15.\n\n"
        "لن يتوقف البوت ولن يعاد تشغيله. المراكز المفتوحة لا يتغير حجمها؛ يؤثر الإجمالي الجديد في الصفقات القادمة فقط. "
        "في الوضع الحقيقي يجب أن يكون فرق الزيادة متاحاً في رصيد OKX الحر. هذا الإعداد لا يحوّل ولا يودع الأموال."
    ),
    "amount_type": "اكتب الإجمالي الجديد لرأس المال (وليس مقدار الزيادة). مثال: 15 لتغيير 10 إلى 15 USDT. الحد المسموح يبدأ من {min} USDT.",
    "amount_set": "✅ تم تحديث تخصيص رأس المال من {previous} إلى {amount} USDT. لم تتغير المراكز المفتوحة، ولن تتغير أحجامها. سيستخدم المحرك القيمة الجديدة عند تقييم الصفقات القادمة دون إيقاف البوت.",
    "amount_exceeds_balance": "لا يمكن رفع التخصيص بهذا المقدار: الزيادة المطلوبة {need} USDT، بينما الرصيد الحر المتاح في OKX {avail} USDT فقط. لم يتغير التخصيص.",
    "help_text": (
        "❔ دليل الأزرار\n\n"
        "🔗 ربط OKX: يفتح رابطاً ورمزاً توافق عليهما في موقع OKX الرسمي؛ لا ترسل كلمة مرور. ويمكنك اختيار الربط بمفتاح API (قراءة وتداول فقط، دون سحب) كطريقة بديلة أثبت. لا ينقل أموالاً.\n"
        "💰 رأس المال: يعرض التخصيص الحالي ويطلب الإجمالي الجديد. مثال: غيّر 10 إلى 15 بكتابة 15، لا 5. لا يتوقف البوت ولا تتغير المراكز المفتوحة؛ يطبق التخصيص على الصفقات القادمة فقط.\n"
        "🎯 طريقة التداول: اختر استراتيجية؛ «التلقائي» يوزع الميزانية على الأقسام المؤهلة، ويترك النقد غير المستخدم دون استثمار عندما لا توجد فرصة.\n"
        "⚙️ التفعيل: التداول بمال حقيقي: يرسل أوامر إلى حساب OKX المرتبط بعد موافقتك الصريحة.\n"
        "▶️ بدء التداول / ⏸ إيقاف التداول: يسمحان أو يمنعان فتح صفقات جديدة. الإيقاف لا يغلق المراكز المفتوحة؛ يستمر البوت بإدارتها.\n"
        "📊 الحالة: حالة المحرك والرصيد والصفقات والحمايات. 📈 الصفقات: المراكز التي يتابعها البوت.\n"
        "💹 الأسعار الحية: أسعار السوق. 📑 التقرير: النتائج المحققة وغير المحققة. 📋 النشاط: سجل أحداث حسابك.\n"
        "🤖 لماذا قرر؟: يشرح آخر قرار للتوزيع التلقائي. ✋ في الوضع اليدوي تصلك إشارات الاستراتيجيات وأنت تقرر. 🛠 الإعدادات: الإشعارات واللغة والربط والخروج.\n"
        "🛑 إيقاف وإغلاق صفقات البوت: يوقف الدخول ويغلق المراكز التي يديرها هذا البوت فقط، ولا يلمس صفقاتك اليدوية.\n"
        "⭐ الخطط المدفوعة: اشتراك شهري بنجوم تلجرام لبعض طرق المال الحقيقي وللتحليل؛ الوضع اليدوي وطريقة «الاتجاه» وكل أزرار الأمان مجانية.\n"
        "🌐 اللغة: العربية أو الإنجليزية. ⚠️ إخلاء المسؤولية: يوضح المخاطر. 🚪 تسجيل الخروج: يتطلب تسوية مراكز وأوامر البوت أولاً.\n\n"
        "لا توجد أرباح مضمونة. لا تستثمر مالاً لا تستطيع تحمل خسارته."
    ),
    "input_cancelled": "تم إلغاء الإدخال. لم يتغير رأس المال.",
    "stream_connect_start": "جارٍ التحقق من اتصال OKX...",
    "stream_connect_create": "تم التحقق. جارٍ تجهيز رابط الربط ورمز الموافقة...",
    "stream_connect_check": "جارٍ التحقق من حالة موافقة OKX...",
    "stream_status_start": "جارٍ جمع حالة المحفظة والمحرك...",
    "stream_status_progress": "جارٍ تحديث الربح العائم للمراكز ({done}/{total})...",
    "stream_report_start": "جارٍ حساب التقرير والربح العائم...",
    "stream_report_progress": "جارٍ حساب المراكز المفتوحة ({done}/{total})..."
})
TXT["en"].update({
    "btn_amount": "💰 Capital",
    "amount_pick": (
        "💰 Current allocation: {current} USDT.\n\n"
        "Enter the new TOTAL budget the bot may manage, not the increment.\n"
        "Example: if the current amount is 10 and you want 15, enter 15.\n\n"
        "The bot will not pause or restart. Open positions are not resized; the new total affects future entries only. "
        "In live mode, the increase must be available in your free OKX balance. This setting does not transfer or deposit funds."
    ),
    "amount_type": "Enter the new TOTAL allocation, not the increment. Example: enter 15 to change 10 to 15 USDT. Minimum {min} USDT.",
    "amount_set": "✅ Allocation changed from {previous} to {amount} USDT. Open positions were not resized. The engine will use the new total for future entries without stopping the bot.",
    "amount_exceeds_balance": "The allocation cannot be increased by {need} USDT because your free OKX balance is only {avail} USDT. Nothing was changed.",
    "help_text": (
        "❔ Button guide\n\n"
        "🔗 Link OKX: opens an official OKX link and one-time code. Never send a password. You may instead link with an API key (Read and Trade only, never Withdraw) as a more stable alternative. It does not transfer funds.\n"
        "💰 Capital: shows the current allocation and asks for the new total. To change 10 to 15, enter 15, not 5. The bot does not pause and open positions are not resized; only future entries use the new total.\n"
        "🎯 Trading method: choose a strategy. Auto allocates to eligible sleeves and leaves unused capital in cash when there is no valid opportunity.\n"
        "⚙️ Activate: Real money only: orders go to your linked OKX account after your explicit confirmation.\n"
        "▶️ Start / ⏸ Pause: allow or block new entries. Pause does not close open positions; the engine keeps managing them.\n"
        "📊 Status shows engine, balance, positions and protections. 📈 Positions lists bot-managed positions.\n"
        "💹 Live prices shows market prices. 📑 Report summarizes realized/unrealized results. 📋 Activity lists recent account events.\n"
        "🤖 Why this decision explains the latest Auto allocation. ✋ In manual mode you receive strategy signals and general-indicator cards, and you decide.\n"
        "🛑 Stop & close bot positions pauses entries and closes only positions managed by this bot; manual OKX trades are untouched.\n"
        "⭐ Paid plans: a monthly Telegram Stars subscription for some real-money methods and the analytics; manual mode, the Trend method and all safety buttons are free.\n"
        "🛠 Settings: notification switches, language, disclaimer, linking and logout. 🚪 Log out requires bot-managed positions and orders to be reconciled first.\n\n"
        "Profits are not guaranteed. Never allocate money you cannot afford to lose."
    ),
    "input_cancelled": "Input cancelled. The capital allocation was not changed.",
    "stream_connect_start": "Checking your OKX connection...",
    "stream_connect_create": "Connection checked. Preparing the authorization link and code...",
    "stream_connect_check": "Checking the OKX authorization status...",
    "stream_status_start": "Loading wallet and engine status...",
    "stream_status_progress": "Refreshing unrealized P&L for open positions ({done}/{total})...",
    "stream_report_start": "Calculating the report and unrealized P&L...",
    "stream_report_progress": "Calculating open positions ({done}/{total})..."
})


# ---- connection stability, API-key connection, reorganized menu ----
TXT["ar"].update({
    "btn_more": "🧰 المزيد",
    "btn_oauth": "🔗 الربط عبر موقع OKX (رابط ورمز)",
    "btn_apikey": "🔑 الربط بمفتاح API",
    "more_title": "🧰 المزيد من الأدوات والإعدادات 👇",
    "old_button": "هذا الزر قديم ولم يعد مستخدماً. استخدم أزرار القائمة في الأسفل.",
    "connect_menu": ("🔗 ربط المنصة (OKX / Binance)\n\nاختر طريقة الربط:\n"
                     "• «🔗 الربط عبر موقع OKX»: رابط ورمز توافق عليهما في موقع OKX الرسمي، دون إرسال أي مفتاح.\n"
                     "• «🔑 الربط بمفتاح API»: طريقة بديلة أكثر ثباتاً؛ مفتاح API لا تنتهي صلاحيته ولا يرتبط بهوية الخادم مثل جلسة الربط. "
                     "أنشئ مفتاحاً بصلاحيتَي «قراءة» و«تداول» فقط، دون صلاحية «سحب» أبداً.\n"
                     "• «🟡 ربط حساب Binance (تجريبي)»: لمن لديه حساب في Binance."),
    "connect_menu_linked": ("✅ حسابك في OKX مرتبط حالياً ({how}).\n\nيمكنك تغيير طريقة الربط من الخيارين أدناه، "
                            "أو فصل الحساب من «🛠 الإعدادات» ثم «🚪 تسجيل خروج».\n"
                            "مستخدمو Binance: اضغط «🟡 ربط حساب Binance (تجريبي)»."),
    "conn_via_apikey": "بمفتاح API",
    "conn_via_oauth": "عبر موقع OKX",
    "apikey_prompt": ("🔑 الربط بمفتاح API\n\n"
                      "1) في موقع OKX افتح: الملف الشخصي ← API ← إنشاء مفتاح API.\n"
                      "2) امنح المفتاح صلاحيتَي «قراءة» و«تداول» فقط، ولا تمنحه صلاحية «سحب» أبداً.\n"
                      "3) أرسل هنا رسالة واحدة من ثلاثة أسطر بالترتيب:\n"
                      "<code>API Key</code>\n<code>Secret Key</code>\n<code>Passphrase</code>\n\n"
                      "سيحذف البوت رسالتك فوراً، ويحفظ المفتاح في مجلدك الخاص على الخادم، ولا يطلب كلمة مرور حسابك أبداً."),
    "apikey_bad_format": "لم أتعرف على البيانات. أرسل ثلاثة أسطر بالترتيب: API Key ثم Secret Key ثم Passphrase، أو اضغط «↩️ رجوع».",
    "apikey_invalid": "❌ رفضت OKX هذا المفتاح. تأكد من القيم الثلاث ومن صلاحية «قراءة»، ثم أعد المحاولة من «🔑 الربط بمفتاح API». لم يُحفظ شيء.",
    "apikey_withdraw": "⛔ رُفض المفتاح لأنه يملك صلاحية «سحب». لحماية أموالك لا يقبل البوت أي مفتاح يستطيع السحب. أنشئ في OKX مفتاحاً جديداً بصلاحيتَي «قراءة» و«تداول» فقط، ثم احذف المفتاح القديم. لم يُحفظ شيء.",
    "apikey_no_trade": "❌ رُفض المفتاح لأنه للقراءة فقط، ولا يستطيع البوت به فتح الصفقات أو وضع وقف الخسارة. أنشئ مفتاحاً بصلاحيتَي «قراءة» و«تداول» فقط (دون «سحب»). لم يُحفظ شيء.",
    "sl_restored": "🛡 اختفى وقف الخسارة لصفقة {inst} من OKX، فأعاد البوت وضعه تلقائياً عند {stop}.",
    "sl_emergency_closed": "🚨 كانت صفقة {inst} بلا وقف خسارة على OKX، وتعذّرت استعادته أو كان السعر قد تجاوزه، فأغلقها البوت فوراً لحمايتك.",
    "sl_close_failed": "🚨🚨 تنبيه عاجل: صفقة {inst} بلا وقف خسارة على OKX وفشل إغلاقها تلقائياً. أغلقها أو ضع وقف خسارة من تطبيق OKX الآن. سيعيد البوت المحاولة.",
    "sl_unconfirmed": "⚠️ وقف الخسارة لصفقة {inst} مفقود، ولم يتأكد البوت من نجاح إعادته بسبب مشكلة اتصال. سيتحقق مجدداً في الدورة التالية؛ يُستحسن أن تتحقق من OKX.",
    "apikey_unverified": "تعذّر الوصول إلى OKX الآن للتحقق من المفتاح بسبب مشكلة اتصال مؤقتة. حاول مرة أخرى بعد قليل.",
    "apikey_ok": "✅ تم ربط حسابك في OKX بمفتاح API والتحقق منه. هذه الطريقة لا تنتهي صلاحيتها مثل جلسة الربط.",
    "okx_outage": ("ℹ️ تعذّر الوصول إلى OKX مؤقتاً بسبب مشكلة اتصال، والبوت يعيد المحاولة تلقائياً. ربط حسابك سليم ولا حاجة لإعادة الربط. "
                   "أوامر وقف الخسارة الموضوعة على المنصة باقية كما هي."),
    "okx_restored": "✅ عاد الاتصال بـ OKX، واستأنف البوت متابعة حسابك تلقائياً.",
    "relink_restored": "✅ عاد ربط حسابك في OKX، واستأنف البوت متابعة صفقاتك.",
})
TXT["en"].update({
    "btn_more": "🧰 More",
    "btn_oauth": "🔗 Link on the OKX website (link + code)",
    "btn_apikey": "🔑 Link with an API key",
    "more_title": "🧰 More tools and settings 👇",
    "old_button": "This button is old and no longer used. Please use the menu buttons at the bottom.",
    "connect_menu": ("🔗 Link exchange (OKX / Binance)\n\nChoose a connection method:\n"
                     "• «🔗 Link on the OKX website»: a link and code you approve on the official OKX site, without sending any key.\n"
                     "• «🔑 Link with an API key»: a more stable alternative; an API key does not expire and is not tied to the server identity like the link session. "
                     "Create a key with only «Read» and «Trade» permissions, never «Withdraw».\n"
                     "• «🟡 Link Binance account (beta)»: if your account is on Binance."),
    "connect_menu_linked": ("✅ Your OKX account is currently linked ({how}).\n\nYou can change the connection method with the options below, "
                            "or unlink it from «🛠 Settings» then «🚪 Log out».\n"
                            "Binance users: press «🟡 Link Binance account (beta)»."),
    "conn_via_apikey": "with an API key",
    "conn_via_oauth": "through the OKX website",
    "apikey_prompt": ("🔑 Link with an API key\n\n"
                      "1) On OKX open: Profile → API → Create API key.\n"
                      "2) Give the key only «Read» and «Trade» permissions, never «Withdraw».\n"
                      "3) Send one message with three lines, in this order:\n"
                      "<code>API Key</code>\n<code>Secret Key</code>\n<code>Passphrase</code>\n\n"
                      "The bot deletes your message immediately, stores the key in your private folder on the server, and never asks for your account password."),
    "apikey_bad_format": "I could not read that. Send three lines in order: API Key, Secret Key, Passphrase, or press «↩️ Back».",
    "apikey_invalid": "❌ OKX rejected this key. Check the three values and the «Read» permission, then try again from «🔑 Link with an API key». Nothing was saved.",
    "apikey_withdraw": "⛔ This key was rejected because it has the «Withdraw» permission. To protect your funds the bot never accepts a key that can withdraw. Create a new OKX key with «Read» and «Trade» only, then delete the old one. Nothing was saved.",
    "apikey_no_trade": "❌ This key was rejected because it is read-only: the bot could not open trades or place stop losses with it. Create a key with «Read» and «Trade» only (no «Withdraw»). Nothing was saved.",
    "sl_restored": "🛡 The stop loss of {inst} had disappeared from OKX; the bot restored it automatically at {stop}.",
    "sl_emergency_closed": "🚨 {inst} had no stop loss on OKX, and it could not be restored or the price was already past it, so the bot closed the position to protect you.",
    "sl_close_failed": "🚨🚨 Urgent: {inst} has no stop loss on OKX and closing it failed. Close it or set a stop loss in the OKX app now. The bot will retry.",
    "sl_unconfirmed": "⚠️ The stop loss of {inst} is missing and a connection problem left the restore unconfirmed. The bot rechecks next cycle; please also check OKX.",
    "apikey_unverified": "OKX could not be reached to verify the key because of a temporary connection problem. Please try again shortly.",
    "apikey_ok": "✅ Your OKX account is linked with an API key and verified. This method does not expire like the link session.",
    "okx_outage": ("ℹ️ OKX is temporarily unreachable because of a connection problem; the bot keeps retrying automatically. Your link is intact, no relink is needed. "
                   "Stop-loss orders placed on the exchange stay in place."),
    "okx_restored": "✅ The connection to OKX is back, and the bot resumed following your account automatically.",
    "relink_restored": "✅ Your OKX link is back, and the bot resumed following your positions.",
})

# ---- bot server public IP for OKX "Trusted IPs" (shown to every user) ----
TXT["ar"].update({
    "server_ip_note": ("\n\n🌐 عنوان IP العام لخادم البوت (اضغط عليه لنسخه):\n<code>{ip}</code>\n"
                       "أضف هذا العنوان في OKX إلى «عناوين IP الموثوقة» عند إنشاء مفتاح API أو تعديله، ليبقى المفتاح صالحاً دائماً دون أن تنتهي صلاحيته بعد 14 يوماً."),
})
TXT["en"].update({
    "server_ip_note": ("\n\n🌐 Bot server public IP (tap to copy):\n<code>{ip}</code>\n"
                       "Add this address to «Trusted IPs» in OKX when creating or editing your API key, so the key stays valid permanently and does not expire after 14 days."),
})


# ---- trading-halt visibility ----
TXT["ar"].update({
    "dash_halt": "⏳ أتحقق من أمر لدى OKX ({why}). الصفقات الجديدة تعود تلقائياً بعد التأكد.",
    "halt_notice": "⚠️ مضت ساعة ولم أستطع التأكد من أمر {inst} في OKX، لذا لا أفتح صفقات جديدة بعد. أواصل المحاولة، وصفقاتك المفتوحة تحت المراقبة. تحقق من ربط OKX.",
})
TXT["en"].update({
    "dash_halt": "⏳ Checking an order with OKX ({why}). New entries resume automatically once it is confirmed.",
    "halt_notice": "⚠️ An {inst} order is still unconfirmed at OKX after an hour, so no new entries yet. I keep retrying and watching open positions. Please check your OKX link.",
})


# ---- size followed from OKX ----
TXT["ar"].update({"position_resized": "ℹ️ تغيّر حجم مركز {inst} في OKX إلى {contracts} عقد؛ حدّثتُ السجل وأواصل إدارته."})
TXT["en"].update({"position_resized": "ℹ️ The {inst} position at OKX is now {contracts} contracts; I updated the ledger and keep managing it."})


# ---- "patient" spot method ----
TXT["ar"].update({
    "strat_patient": "🐢 صبور (فوري، لا يبيع بخسارة)", "name_patient": "صبور",
    "desc_patient": ("🐢 صبور: تداول فوري (Spot) بلا رافعة على BTC وETH وSOL. يشتري دفعات صغيرة عند الهبوط ويضع فوراً أمر بيع على المنصة بربح نحو +3.8% بعد الرسوم، ولا يبيع أبداً بخسارة ولا يضع وقف خسارة. "
                     "الصفقة الخاسرة تنتظر حتى يرتفع السعر. حدوده: لا يستثمر أكثر من نصف مبلغك، ولا أكثر من دفعتين لكل عملة، ويتوقف عن الشراء إذا زادت الخسارة غير المحققة عن 10% من مبلغك. "
                     "المخاطرة: في 2023-2026 بلغ نحو 95% من الدخولات هدفه (نصفها خلال 3 أيام)، لكن نحو 5% لم تبلغه وكانت عند نهاية البيانات خاسرة بنحو 53%، وبعض ما بيع انتظر أكثر من سنة. "
                     "يعني أن مالك قد يبقى عالقاً في عملة هابطة مدة طويلة ولا يُسترد منه شيء حتى ترتفع. ليس مضموناً."),
    "patient_bought": "🐢 اشتريت {inst} بمبلغ {usdt} USDT بسعر {px}. أمر البيع بالربح موضوع على المنصة عند {target}.",
    "patient_sold": "✅ بِيعت دفعة {inst} عند {px} بربح {profit} USDT بعد {days} يوم. إجمالي أرباح صبور المحققة: {total} USDT.",
    "patient_attention": "⚠️ لم أستطع وضع أمر بيع {inst} بعد عدة محاولات. قد تكون العملة نُقلت أو بيعت يدوياً من حسابك. راجع حسابك على OKX.",
    "patient_brake": "⏸ توقف صبور عن شراء دفعات جديدة لأن الخسارة غير المحققة تجاوزت {pct}% من مبلغك. الدفعات الحالية تنتظر الربح ولا تُباع بخسارة.",
    "patient_status": "🐢 الشراء الفوري (صبور والشبكة): دفعات مفتوحة {lots} (مستثمر {deployed} USDT) | غير محقق {unreal} | محقق {realized} ({sold} دفعة بيعت) | أسوأ دفعة {worst}% | أقدمها {days} يوم.",
})
TXT["en"].update({
    "strat_patient": "🐢 Patient (spot, never sells at a loss)", "name_patient": "Patient",
    "desc_patient": ("🐢 Patient: spot trading with no leverage on BTC, ETH and SOL. It buys small lots on dips and immediately places a sell order on the exchange for about +3.8% after fees. It never sells at a loss and has no stop loss. "
                     "A losing lot simply waits until the price recovers. Limits: never more than half of your amount invested, at most two lots per coin, and it stops buying when unrealised losses exceed 10% of your amount. "
                     "Risk: in 2023-2026 about 95% of entries reached the target (half within 3 days), but about 5% never did and ended the data about 53% down, and some that sold waited more than a year. "
                     "Your money can stay locked in a falling coin for a long time and nothing is returned until it rises. Not guaranteed."),
    "patient_bought": "🐢 Bought {inst} for {usdt} USDT at {px}. The profit sell order is on the exchange at {target}.",
    "patient_sold": "✅ A {inst} lot sold at {px} for {profit} USDT profit after {days} days. Patient's total realised profit: {total} USDT.",
    "patient_attention": "⚠️ I could not place the sell order for {inst} after several tries. The coin may have been moved or sold by hand in your account. Check your OKX account.",
    "patient_brake": "⏸ Patient stopped buying new lots because unrealised losses passed {pct}% of your amount. Open lots wait for profit and are never sold at a loss.",
    "patient_status": "🐢 Spot lots (Patient and grid): {lots} open lots ({deployed} USDT invested) | unrealised {unreal} | realised {realized} ({sold} lots sold) | worst lot {worst}% | oldest {days} days.",
})


# ---- never-silent failures ----
TXT["ar"].update({
    "request_slow": "⏳ استغرق هذا الطلب وقتاً أطول من المعتاد فتوقفت عنه. جرّب مرة أخرى بعد قليل. إن تكرر ذلك فالاتصال بـ OKX بطيء الآن.",
    "request_failed": "⚠️ تعذّر تنفيذ هذا الطلب الآن. لم يتغيّر شيء في صفقاتك. جرّب مرة أخرى بعد قليل.",
})
TXT["en"].update({
    "request_slow": "⏳ This request took longer than normal, so I stopped it. Try again in a moment. If it keeps happening, the connection to OKX is slow right now.",
    "request_failed": "⚠️ I could not complete this request now. Nothing changed in your trades. Try again in a moment.",
})


# ---- two Auto paths (no leverage / leveraged) ----
TXT["ar"].update({
    "strat_auto1x": "🤖 تلقائي بلا رافعة (موصى به)", "name_auto1x": "التلقائي بلا رافعة",
    "strat_auto": "🤖 تلقائي برافعة (حتى 3x)", "name_auto": "التلقائي برافعة",
    "strat_trend": "📈 الاتجاه (برافعة حتى 3x)", "strat_copy": "👥 نسخ المتداولين (برافعة حتى 3x)",
    "strat_lottery": "🎰 اختراق الميم (برافعة حتى 3x)", "strat_momentum4h": "🧠 احترافي زخم 4 ساعات (برافعة حتى 3x)",
    "strat_patient": "🐢 صبور (فوري، بلا رافعة)",
    "desc_auto1x": ("🤖 تلقائي بلا رافعة: البوت يحلل السوق ويقسّم مبلغك بنفسه بين كل الطرق، ولا يقترض أبداً.\n"
                    "• يدخل: الاتجاه والنسخ والميم والزخم بمركز 1x (بلا اقتراض)، مع «صبور» و«الشبكة الفورية» (تبيع بخسارة إذا هبط السوق).\n"
                    "• وشبكة البيع في الهبوط المؤكد بلا رافعة (1x). يبقى جزء نقداً، وقد يبقى نقداً كله إن لم تظهر فرصة.\n"
                    "• خسارتك القصوى لكل صفقة أصغر لأن حجمها محدود بمبلغك دون رافعة.\n"
                    "⚠️ روبوت تداول وقد يخسر؛ لا ربح مضمون."),
    "desc_auto": ("🤖 تلقائي برافعة: نفس الذكاء، لكن بمراكز حتى 3x وفيه شبكة البيع في الهبوط المؤكد.\n"
                  "• أرباحه وخسائره أكبر من بلا رافعة. يضم «صبور» أيضاً (شراء فوري بلا رافعة).\n"
                  "• وقف خسارة على المنصة لكل صفقة، وإيقاف تلقائي عند خسارة 15% من الذروة.\n"
                  "⚠️ للمستخدم الذي يقبل مخاطرة أعلى؛ قد يخسر."),
})
TXT["en"].update({
    "strat_auto1x": "🤖 Auto, no leverage (recommended)", "name_auto1x": "Auto (no leverage)",
    "strat_auto": "🤖 Auto, leveraged (up to 3x)", "name_auto": "Auto (leveraged)",
    "strat_trend": "📈 Trend (leveraged, up to 3x)", "strat_copy": "👥 Copy traders (leveraged, up to 3x)",
    "strat_lottery": "🎰 Meme breakout (leveraged, up to 3x)", "strat_momentum4h": "🧠 Pro 4H momentum (leveraged, up to 3x)",
    "strat_patient": "🐢 Patient (spot, no leverage)",
    "desc_auto1x": ("🤖 Auto, no leverage: the bot analyses the market and splits your amount across every method itself, and never borrows.\n"
                    "• It trades Trend, Copy, Meme and Momentum at 1x (no borrowing) plus the Patient spot and the spot grid (sells at a loss if the market drops) sleeve.\n"
                    "• Plus the short grid in a confirmed downtrend, at 1x. Part stays in cash, and all of it may stay in cash when nothing qualifies.\n"
                    "• Per-trade loss is smaller because size is capped by your amount, with no leverage.\n"
                    "⚠️ A trading robot that can lose money; no profit is guaranteed."),
    "desc_auto": ("🤖 Auto, leveraged: same intelligence, but positions up to 3x and the short grid in a confirmed downtrend.\n"
                  "• Bigger gains and bigger losses than the no-leverage path. It also includes the Patient spot sleeve (bought without leverage).\n"
                  "• Exchange-side stop on every trade and an automatic stop at -15% from peak.\n"
                  "⚠️ For users who accept higher risk; it can lose money."),
})


# ---- smart Auto and factor adoption ----
TXT["ar"].update({
    "strat_auto_smart": "🧠 البوت يقرر (برافعة أو بدون)", "name_auto_smart": "البوت يقرر",
    "desc_auto_smart": ("🧠 البوت يقرر: يقرأ حالة السوق ويختار بنفسه.\n"
                        "• اتجاه واضح وقوي في BTC: يعمل برافعة حتى 3x.\n"
                        "• غير ذلك: يعمل بلا رافعة.\n"
                        "• الصفقات المفتوحة لا تُغلق عند تبديل الاختيار؛ لكل منها وقفها.\n"
                        "⚠️ روبوت تداول وقد يخسر؛ لا ربح مضمون."),
    "dash_factors_on": "🧪 عوامل تقليل المخاطرة المعتمدة: {names}",
    "dash_factors_wait": "🧪 عوامل المخاطرة: تجمع دليلها ({n}/{need} صفقة)، ولم يُعتمد أي منها بعد.",
})
TXT["en"].update({
    "strat_auto_smart": "🧠 Bot decides (leverage or not)", "name_auto_smart": "Bot decides",
    "desc_auto_smart": ("🧠 Bot decides: it reads the market and picks the path itself.\n"
                        "• Clear, strong BTC trend: leveraged, up to 3x.\n"
                        "• Otherwise: no leverage.\n"
                        "• Switching never closes open positions; each keeps its own stop.\n"
                        "⚠️ A trading robot that can lose money; no profit is guaranteed."),
    "dash_factors_on": "🧪 Adopted risk-reducing factors: {names}",
    "dash_factors_wait": "🧪 Risk factors are collecting evidence ({n}/{need} trades); none adopted yet.",
})


# ---- two general modes (automatic / manual) and the risk level ----
TXT["ar"].update({
    "group_pick": ("اختر من يتخذ القرار:\n\n🤖 الآلي: البوت يدخل ويخرج من الصفقات بنفسه، ولا يرسل لك بطاقات للضغط.\n"
                   "✋ اليدوي: البوت يرسل إشارات، وأنت تقرر. لا يفتح شيئاً بدونك.\n\nلا توجد طريقة تضمن ربحاً."),
    "grp_auto": "🤖 الوضع الآلي", "strat_manual": "✋ الوضع اليدوي", "name_manual": "اليدوي",
    "desc_manual": ("✋ الوضع اليدوي: تصلك بطاقات إشارة (حتى 5 يومياً) وأنت تضغط للتنفيذ.\n"
                    "⚠️ في الاختبار على نحو 9800 إشارة كانت الإشارات خاسرة في المجمل، فلا تعتمد عليها وحدها.\n"
                    "• البوت يدير وقف الخسارة للصفقات التي تفتحها."),
    "card_auto_mode": "البطاقات للوضع اليدوي فقط. في الوضع الآلي البوت يقرر وينفذ بنفسه.",
    "feed_moved": "تنبيهات الإشارات أصبحت جزءاً من «الوضع اليدوي»: اختره من «🎯 الطريقة».",
    "btn_risk": "🎚 مستوى المخاطرة",
    "risk_1": "🟢 عادي ×1", "risk_15": "🟡 متوسط ×1.5", "risk_2": "🔴 مرتفع ×2",
    "risk_pick": ("مستواك الآن: {now}\nيضاعف مخاطرة الصفقة، فيكبر الربح والخسارة معاً. في المحاكاة: العادي هبط 9% كحد أقصى، "
                  "والمتوسط 12%، والمرتفع 14%. حدود الخسارة اليومية والإيقاف عند -15% تبقى كما هي."),
    "risk_set": "✅ مستوى المخاطرة: {level}",
    "risk_auto": ("🤖 في الأوضاع التلقائية يحدد البوت المستوى بنفسه: ×1 عادة، و×1.5 فقط عندما يكون اتجاه البيتكوين واضحاً، "
                  "وآخر 20 صفقة رابحة في المجمل، والحساب قريب من أعلى رصيد له، ولا يوجد تحذير من عوامل السوق. تراه في «❓ لماذا»."),
})
TXT["en"].update({
    "group_pick": ("Who decides?\n\n🤖 Automatic: the bot opens and closes trades itself and sends no cards to tap.\n"
                   "✋ Manual: the bot sends signals and you decide. It opens nothing without you.\n\nNo method guarantees profit."),
    "grp_auto": "🤖 Automatic mode", "strat_manual": "✋ Manual mode", "name_manual": "Manual",
    "desc_manual": ("✋ Manual mode: you get signal cards (up to 5 a day) and tap to execute.\n"
                    "⚠️ Tested on about 9,800 signals, they lost money overall, so do not rely on them alone.\n"
                    "• The bot manages the stop-loss of the trades you open."),
    "card_auto_mode": "Cards are for manual mode only. In automatic mode the bot decides and executes itself.",
    "feed_moved": "Signal alerts are now part of Manual mode: choose it under «🎯 Method».",
    "btn_risk": "🎚 Risk level",
    "risk_1": "🟢 Normal ×1", "risk_15": "🟡 Medium ×1.5", "risk_2": "🔴 High ×2",
    "risk_pick": ("Your level now: {now}\nIt multiplies the risk per trade, so gains and losses grow together. In the replay the deepest "
                  "fall was 9% normal, 12% medium, 14% high. The daily loss limit and the -15% stop stay as they are."),
    "risk_set": "✅ Risk level: {level}",
    "risk_auto": ("🤖 In the automatic modes the bot picks the level: ×1 usually, ×1.5 only when the BTC trend is clear, the latest "
                  "20 trades are net positive, the account is near its best and no market factor warns. See «❓ Why»."),
})

# ---- paid plan (monthly Stars subscription) ----
TXT["ar"].update({
    "plan_offer": ("⭐ الخطة المدفوعة: {stars} نجمة تلجرام كل 30 يوماً، تتجدد تلقائياً، وتلغيها متى شئت من إعدادات تلجرام (نجومي).\n\n"
                   "تفتح بالمال الحقيقي: كل الأوضاع التلقائية (🧠 البوت يقرر، برافعة، بلا رافعة)، نسخ المتداولين، زخم 4 ساعات، اختراق الميم، صبور، مستوى المخاطرة التلقائي. وتفتح التحليل الكمي.\n"
                   "مجاني دائماً: الوضع اليدوي، طريقة «الاتجاه» الآلية، الإيقاف والإغلاق ووقف الخسارة.\n\n"
                   "⚠️ الاشتراك لا يضمن أي ربح، وقد تخسر."),
    "plan_pay_hint": "اضغط الزر للدفع داخل تلجرام:",
    "btn_subscribe": "⭐ اشترك — {stars} نجمة شهرياً",
    "plan_invoice_title": "الخطة المدفوعة (شهرياً)",
    "plan_invoice_description": "ميزات البوت المدفوعة، تتجدد كل 30 يوماً ويمكن إلغاؤها. لا تضمن ربحاً.",
    "plan_invoice_line": "اشتراك 30 يوماً",
    "plan_active": "⭐ اشتراكك فعّال. المتبقي من الفترة الحالية {days} يوماً و{hours} ساعة. يُلغى التجديد من إعدادات تلجرام (نجومي).",
    "plan_owner": "👑 أنت مالك البوت: كل الميزات مفتوحة لك مجاناً.",
    "plan_none": "كل الميزات متاحة حالياً دون اشتراك.",
    "plan_needed_live": "🔒 هذه الطريقة من الخطة المدفوعة: لن يفتح البوت بها صفقات حقيقية دون اشتراك. من «🧰 المزيد» ← «⭐ الخطط المدفوعة». المجاني: «الاتجاه» والوضع اليدوي.",
    "plan_free_in_paper": "ℹ️ تحتاج اشتراكاً.",
    "plan_locked_entries": "🔒 طريقتك من الخطة المدفوعة، فلا صفقات حقيقية جديدة دون اشتراك. صفقاتك المفتوحة ما زالت تُدار ومحمية.",
})
TXT["en"].update({
    "plan_offer": ("⭐ Paid plan: {stars} Telegram Stars every 30 days, renews automatically, cancel any time in Telegram settings (My Stars).\n\n"
                   "Unlocks with real money: every Auto mode (🧠 Bot decides, leveraged, no leverage), copy traders, 4H momentum, meme breakout, Patient, the automatic risk level. Also the analytics screen.\n"
                   "Always free: manual mode, the automatic Trend method, pause, close all and stops.\n\n"
                   "⚠️ A subscription does not guarantee any profit; you can lose money."),
    "plan_pay_hint": "Tap the button to pay inside Telegram:",
    "btn_subscribe": "⭐ Subscribe — {stars} Stars a month",
    "plan_invoice_title": "Paid plan (monthly)",
    "plan_invoice_description": "The bot's paid features, renewed every 30 days, cancellable. No profit is guaranteed.",
    "plan_invoice_line": "30-day subscription",
    "plan_active": "⭐ Your subscription is active. {days} days and {hours} hours left in this period. Cancel renewal in Telegram settings (My Stars).",
    "plan_owner": "👑 You own this bot: every feature is free for you.",
    "plan_none": "Every feature is currently available without a subscription.",
    "plan_needed_live": "🔒 This method is part of the paid plan: without a subscription it opens no real trades. See «🧰 More» → «⭐ Paid plans». Free: the Trend method and manual mode.",
    "plan_free_in_paper": "ℹ️ Needs a subscription.",
    "plan_locked_entries": "🔒 Your method is part of the paid plan, so no new real trades without a subscription. Open positions are still managed and protected.",
})

# ---- account protection limits on the status screen ----
TXT["ar"].update({"dash_limits": "🛡 الحماية: خسارة اليوم {day} من حد {daycap} (يوقف فتح الصفقات) • التراجع عن القمة {dd} من حد {kill} (يغلق الصفقات ويوقف البوت)"})
TXT["en"].update({"dash_limits": "🛡 Protection: today's loss {day} of {daycap} (stops new trades) • fall from peak {dd} of {kill} (closes and stops)"})

# ---- a grid whose creation could not be confirmed ----
TXT["ar"].update({"grid_uncertain": "⚠️ لم أتأكد من إنشاء شبكة {inst} (انقطع الاتصال بـ OKX). افتح «بوتات التداول» في OKX: إن وجدت شبكة لا تظهر في «📈 المراكز» فأوقفها."})
TXT["en"].update({"grid_uncertain": "⚠️ I could not confirm whether the {inst} grid was created (the OKX connection dropped). Open Trading bots on OKX: if you see a grid that is not listed under Positions, stop it."})


# ---- demo mode removed ----
TXT["ar"].update({
    "activate_needed": "⏸ أُزيل الوضع التجريبي. لا يفتح البوت أي صفقة قبل أن تربط OKX ثم تضغط «⚙️ التفعيل» وتؤكد.",
    "btn_mode": "⚙️ التفعيل", "mode_live": "💵 تفعيل التداول الحقيقي",
})
TXT["en"].update({
    "activate_needed": "⏸ Demo mode was removed. The bot opens no trade until you link OKX, press «⚙️ Activate» and confirm.",
    "btn_mode": "⚙️ Activate", "mode_live": "💵 Activate real trading",
})

# ---- manual mode: strategy signals and per-position selling ----
TXT["ar"].update({
    "desc_manual": ("✋ الوضع اليدوي (مجاني): تصلك إشارة من كل استراتيجية حين يتحقق شرطها، وأنت وحدك تقرر الدخول ومتى تبيع.\n"
                    "• البوت لا يبيع عنك، لكنه يضع وقف خسارة لكل صفقة عقود على المنصة.\n"
                    "• تبيع أي صفقة من «📂 الصفقات».\n⚠️ لا ربح مضمون؛ قد تخسر."),
    "sc_perp": "📡 إشارة من «{name}»\n{side} {sym} عند {price}\nوقف الخسارة: {stop}\nأنت تقرر الدخول ومتى تبيع.",
    "sc_grid": "📡 إشارة من «شبكة البيع»\n{sym} في هبوط مؤكد، السعر {price}، وقف الشبكة {stop}.\nتشغّلها أنت وتوقفها من «📂 الصفقات»، وتتوقف أيضاً عند وقف الشبكة أو بعد 7 أيام.",
    "sc_patient": "📡 إشارة من «صبور»\n{sym} هبط إلى {price}. شراء فوري بلا رافعة مع أمر بيع تلقائي عند {tp}، ويمكنك البيع قبله من «📂 الصفقات».",
    "btn_close_one": "✖️ إغلاق {side} {inst}", "btn_sell_lot": "✖️ بيع {inst} ({usdt} USDT)",
    "close_confirm": "تأكيد البيع الآن بسعر السوق؟ قد يكون بخسارة.", "btn_close_yes": "✅ نعم، بع الآن",
    "close_ok": "✅ أُرسل البيع.", "close_gone": "هذه الصفقة مغلقة بالفعل.",
    "close_pending": "لم تؤكد المنصة بعد؛ يتابعها البوت. تحقق من «📂 الصفقات» بعد قليل.",
})
TXT["en"].update({
    "desc_manual": ("✋ Manual mode (free): every strategy sends you a signal when its condition is met, and you alone decide whether to enter and when to sell.\n"
                    "• The bot does not sell for you, but it keeps a stop-loss on the exchange for every futures position.\n"
                    "• Sell any position from «📂 Positions».\n⚠️ No profit is guaranteed; you can lose money."),
    "sc_perp": "📡 Signal from «{name}»\n{side} {sym} at {price}\nStop-loss: {stop}\nYou decide whether to enter and when to sell.",
    "sc_grid": "📡 Signal from «Short grid»\n{sym} is in a confirmed downtrend at {price}, grid stop {stop}.\nYou start it and stop it from «📂 Positions»; it also stops at the grid stop or after 7 days.",
    "sc_patient": "📡 Signal from «Patient»\n{sym} dipped to {price}. A spot buy with no leverage and an automatic sell order at {tp}; you may sell earlier from «📂 Positions».",
    "btn_close_one": "✖️ Close {side} {inst}", "btn_sell_lot": "✖️ Sell {inst} ({usdt} USDT)",
    "close_confirm": "Sell now at market price? It may be at a loss.", "btn_close_yes": "✅ Yes, sell now",
    "close_ok": "✅ Sell sent.", "close_gone": "That position is already closed.",
    "close_pending": "The exchange has not confirmed yet; the bot is following it. Check «📂 Positions» shortly.",
})

# ---- settings screen and notification switches ----
TXT["ar"].update({
    "btn_settings": "🛠 الإعدادات",
    "settings_title": "🛠 الإعدادات\nاضغط على أي إشعار لتشغيله أو إيقافه. تنبيهات الأمان (وقف الخسارة وحدود الخسارة ومشاكل الأوامر والدخول) تبقى دائماً.",
    "ntf_trades_on": "🔔 إشعارات الصفقات ✅", "ntf_trades_off": "🔕 إشعارات الصفقات ❌",
    "ntf_signals_on": "🔔 الإشارات ✅", "ntf_signals_off": "🔕 الإشارات ❌",
    "ntf_digest_on": "🔔 الملخص اليومي ✅", "ntf_digest_off": "🔕 الملخص اليومي ❌",
    "ntf_name_trades": "إشعارات الصفقات", "ntf_name_signals": "الإشارات", "ntf_name_digest": "الملخص اليومي",
    "ntf_now_on": "✅ تم تشغيل {name}.", "ntf_now_off": "🔕 تم إيقاف {name}.",
    "card": "📊 مؤشرات عامة (ليست من استراتيجيات البوت)\n\n{dot} {sym} ${price} · {chg}% خلال 24 ساعة\nالاتجاه: {label}\nRSI {rsi} · وقف الخسارة {stop} · الهدف {tp}\n\n⚠️ خسرت في الاختبار التاريخي. الضغط على الزر يفتح صفقة بوقف خسارة بمالك الحقيقي وفق مبلغك، بمخاطرة 1% منه.",
})
TXT["en"].update({
    "btn_settings": "🛠 Settings",
    "settings_title": "🛠 Settings\nTap a notification to switch it on or off. Safety alerts (stop-loss, loss limits, order and login problems) always arrive.",
    "ntf_trades_on": "🔔 Trade notices ✅", "ntf_trades_off": "🔕 Trade notices ❌",
    "ntf_signals_on": "🔔 Signals ✅", "ntf_signals_off": "🔕 Signals ❌",
    "ntf_digest_on": "🔔 Daily summary ✅", "ntf_digest_off": "🔕 Daily summary ❌",
    "ntf_name_trades": "Trade notices", "ntf_name_signals": "Signals", "ntf_name_digest": "Daily summary",
    "ntf_now_on": "✅ {name} switched on.", "ntf_now_off": "🔕 {name} switched off.",
    "card": "📊 General indicators (not one of the bot's strategies)\n\n{dot} {sym} ${price} · {chg}% in 24h\nDirection: {label}\nRSI {rsi} · stop {stop} · target {tp}\n\n⚠️ These lost money in historical testing. The button opens a stop-protected trade with your real money and amount, risking 1% of it.",
})

TXT["ar"].update({"name_indicators": "المؤشرات اليومية"})
TXT["en"].update({"name_indicators": "Daily indicators"})

# ---- clearer wording: the chosen mode, readable reasons and position lines ----
TXT["ar"].update({
    "menu_title": "القائمة الرئيسية 👇\n\n💰 المبلغ: {amount}\n🎯 الوضع المختار: {strategy}\n💵 التداول الحقيقي: {mode}\n▶️ التداول: {run}",
    "settings_line": "🎯 الوضع المختار: {method}\n💵 التداول الحقيقي: {mode} · المبلغ {amount} · فحص كل {interval} ث",
    "real_on": "مفعّل", "real_off": "غير مفعّل",
    "mode_live_short": "حقيقي",
    "name_auto_smart": "آلي — البوت يقرر", "name_auto": "آلي — برافعة", "name_auto1x": "آلي — بدون رافعة",
    "name_manual": "يدوي — أنت تقرر",
    "pos_line": "• {inst} {side} — {how}\n  دخول {entry} | وقف {stop} | حجم {notional} USDT | الآن {pnl} USDT",
    "dash_engine_ok": "🟢 المحرك يعمل (آخر فحص {ago}، استغرق {sec} ثانية)",
    "why_none": "لا يوجد قرار مسجل بعد. اختر أحد أوضاع «آلي» من «🎯 طريقة التداول» ثم «▶️ بدء التداول».",
    "closed": "📉 أُغلقت صفقة {inst}: {pnl} USDT\nالسبب: {reason}",
    "closed_est": "📉 أُغلقت صفقة {inst} على المنصة: {pnl} USDT تقريباً\nالسبب: {reason}",
})
TXT["en"].update({
    "menu_title": "Main menu 👇\n\n💰 Amount: {amount}\n🎯 Chosen mode: {strategy}\n💵 Real trading: {mode}\n▶️ Trading: {run}",
    "settings_line": "🎯 Chosen mode: {method}\n💵 Real trading: {mode} · amount {amount} · scan every {interval}s",
    "real_on": "activated", "real_off": "not activated",
    "mode_live_short": "real",
    "name_auto_smart": "Auto — bot decides", "name_auto": "Auto — leveraged", "name_auto1x": "Auto — no leverage",
    "name_manual": "Manual — you decide",
    "pos_line": "• {inst} {side} — {how}\n  entry {entry} | stop {stop} | size {notional} USDT | now {pnl} USDT",
    "dash_engine_ok": "🟢 Engine running (last scan {ago}, took {sec} s)",
    "why_none": "No decision recorded yet. Choose an «Auto» mode in «🎯 Trading method», then «▶️ Start trading».",
    "closed": "📉 Position {inst} closed: {pnl} USDT\nReason: {reason}",
    "closed_est": "📉 Position {inst} closed on the exchange: about {pnl} USDT\nReason: {reason}",
})

# ---- weekly and monthly reports ----
_BODY_AR = ("\n\n🏦 حساب OKX (USDT)\n• الرصيد السابق: {acc_before}\n• الرصيد الحالي: {acc_now}"
            "\n\n🤖 رأس مال البوت\n• في البداية: {before} USDT\n• في النهاية: {after} USDT"
            "\n\n🟢 الأرباح: {gain} USDT ({wins} صفقة)\n🔴 الخسائر: {loss} USDT ({losses} صفقة)"
            "\n📌 الصافي: {net} USDT ({pct})\nعدد الصفقات المغلقة: {n}")
_BODY_EN = ("\n\n🏦 OKX account (USDT)\n• Previous balance: {acc_before}\n• Current balance: {acc_now}"
            "\n\n🤖 Bot capital\n• At the start: {before} USDT\n• At the end: {after} USDT"
            "\n\n🟢 Profits: {gain} USDT ({wins} trades)\n🔴 Losses: {loss} USDT ({losses} trades)"
            "\n📌 Net: {net} USDT ({pct})\nClosed trades: {n}")
TXT["ar"].update({
    "report_week": "🗓 التقرير الأسبوعي ({start} – {end})" + _BODY_AR,
    "report_month": "📅 التقرير الشهري ({start} – {end})" + _BODY_AR,
    "so_far_week": "🗓 هذا الأسبوع حتى الآن: أرباح {gain} | خسائر {loss} | الصافي {net} USDT ({n} صفقة)",
    "so_far_month": "📅 هذا الشهر حتى الآن: أرباح {gain} | خسائر {loss} | الصافي {net} USDT ({n} صفقة)",
    "ntf_reports_on": "🔔 التقرير الأسبوعي والشهري ✅", "ntf_reports_off": "🔕 التقرير الأسبوعي والشهري ❌",
    "ntf_name_reports": "التقرير الأسبوعي والشهري",
})
TXT["en"].update({
    "report_week": "🗓 Weekly report ({start} – {end})" + _BODY_EN,
    "report_month": "📅 Monthly report ({start} – {end})" + _BODY_EN,
    "so_far_week": "🗓 This week so far: profits {gain} | losses {loss} | net {net} USDT ({n} trades)",
    "so_far_month": "📅 This month so far: profits {gain} | losses {loss} | net {net} USDT ({n} trades)",
    "ntf_reports_on": "🔔 Weekly and monthly report ✅", "ntf_reports_off": "🔕 Weekly and monthly report ❌",
    "ntf_name_reports": "Weekly and monthly report",
})


# ---- 4H channel breakout ----
TXT["ar"].update({
    "strat_breakout4h": "🚀 اختراق 4 ساعات (برافعة حتى 3x)", "name_breakout4h": "اختراق 4 ساعات",
    "name_breakout_fast": "اختراق سريع 4 ساعات",
    "desc_breakout4h": ("🚀 اختراق 4 ساعات على BTC وETH وSOL، شراءً وبيعاً مع اتجاه BTC اليومي. "
                        "يدخل عند كسر أعلى أو أدنى 55 شمعة، ولا يضع هدفاً ثابتاً بل وقفاً متحركاً يترك الربح يكبر.\n"
                        "• في اختبار 2022-2026 بعد الرسوم ربح في كل سنة، لكن نحو 70% من صفقاته تخسر خسائر صغيرة. لا ضمان للمستقبل."),
})
TXT["en"].update({
    "strat_breakout4h": "🚀 4H breakout (leveraged, up to 3x)", "name_breakout4h": "4H breakout",
    "name_breakout_fast": "Fast 4H breakout",
    "desc_breakout4h": ("🚀 4H breakout on BTC, ETH and SOL, long and short with the BTC daily trend. Enters on a break of the "
                        "55-bar high or low; no fixed target, a trailing stop lets winners run.\n"
                        "• Profitable in every year of the 2022-2026 test after costs, but about 70% of trades lose a small amount. No promise for the future."),
})


# ---- volume breakout (under watch) and the two signal-only ideas ----
TXT["ar"].update({
    "btn_wgrid": "تشغيل شبكة العطلة على {sym}",
    "sc_wgrid": "شبكة العطلة على {sym} (السعر {price}): تشتري عند النزول وتبيع عند الصعود داخل نطاق ضيق حتى الأحد 21:00 UTC، مع وقف خسارة من الجهتين.",
    "wgrid_reason": "شبكة عطلة على OKX: نطاق {lo}–{hi}، {n} خلايا، تُغلق الأحد 21:00 UTC",
    "name_wgrid": "شبكة العطلة", "side_neutral": "بالاتجاهين",
    "name_deepdip": "صيّاد الانهيار",
    "strat_volume4h": "📊 اختراق الحجم (برافعة حتى 3x)", "name_volume4h": "اختراق الحجم",
    "name_momentum_x": "الزخم القوي", "name_trend_x": "الاتجاه المفلتر",
    "desc_volume4h": ("📊 اختراق الحجم على 4 ساعات، شراء فقط في صعود BTC، على 10 عملات: قفزة حجم 3 أضعاف ثم وقف متحرك واسع.\n"
                      "• تحت المراقبة: نحو 8 من كل 10 صفقات تخسر خسارة صغيرة، والربح من القليل الباقي. 2025 كانت خاسرة قليلاً."),
})
TXT["en"].update({
    "btn_wgrid": "Start the {sym} weekend grid",
    "sc_wgrid": "Weekend grid on {sym} (price {price}): it buys dips and sells rises inside a narrow range until Sunday 21:00 UTC, with a stop on each side.",
    "wgrid_reason": "weekend grid on OKX: range {lo}-{hi}, {n} cells, closes Sunday 21:00 UTC",
    "name_wgrid": "Weekend grid", "side_neutral": "Both ways",
    "name_deepdip": "Crash catcher",
    "strat_volume4h": "📊 Volume breakout (leveraged, up to 3x)", "name_volume4h": "Volume breakout",
    "name_momentum_x": "Strong momentum", "name_trend_x": "Filtered trend",
    "desc_volume4h": ("📊 4H volume breakout, long only while BTC trends up, 10 coins: a 3x volume burst, then a wide trailing stop.\n"
                      "• Under watch: about 8 in 10 trades lose a little and the few others pay for them. 2025 lost slightly."),
})


# ---- spot grid (Auto only) ----
TXT["ar"].update({
    "grid_exit_btc": "🕸 الشبكة الفورية: BTC انقلب هابطاً، فبعت دفعة {inst} بسعر السوق (قد يكون بخسارة) وتوقفت الشبكة.",
    "grid_exit_stop": "🕸 الشبكة الفورية: {inst} نزلت تحت آخر مستوى وخسرت أكثر من 5%، فبعت دفعتها بسعر السوق.",
})
TXT["en"].update({
    "grid_exit_btc": "🕸 Spot grid: BTC turned down, so I sold the {inst} lot at market (possibly at a loss) and the grid stopped.",
    "grid_exit_stop": "🕸 Spot grid: {inst} fell under the lowest level and is more than 5% down, so I sold its lot at market.",
})
TXT["ar"].update({
    "grid_bought": "🕸 الشبكة الفورية: اشتريت {inst} بمبلغ {usdt} USDT بسعر {px}. أمر البيع على المنصة عند {target}.",
    "grid_sold": "🕸 الشبكة الفورية: بِيعت دفعة {inst} عند {px}، النتيجة {profit} USDT بعد {days} يوم. مجموع الشراء الفوري: {total} USDT.",
})
TXT["en"].update({
    "grid_bought": "🕸 Spot grid: bought {inst} for {usdt} USDT at {px}. The sell order is on the exchange at {target}.",
    "grid_sold": "🕸 Spot grid: a {inst} lot sold at {px}, result {profit} USDT after {days} days. Spot total: {total} USDT.",
})
TXT["ar"].update({"name_breakout_alt": "اختراق العملات الأخرى"})
TXT["en"].update({"name_breakout_alt": "Alt-coin breakout"})


# ---------------------------------------------------------------- Binance (beta)
TXT["ar"].update({
    "btn_binance": "🟡 ربط حساب Binance (تجريبي)",
    "binance_prompt": ("🟡 ربط Binance (تجريبي)\n\nلا ترسل أي مفتاح سري. البوت صنع لك مفتاحاً سرياً يبقى عنده مشفّراً.\n\n"
                       "1) في Binance: الملف الشخصي ← API Management ← Create API ← اختر «Self-generated».\n"
                       "2) الصق هذا المفتاح العام كاملاً:\n<code>{pub}</code>\n"
                       "3) فعّل «Enable Futures» فقط. لا تفعّل السحب ولا التحويل.\n"
                       "4) قيّد المفتاح بعنوان IP المذكور أدناه.\n"
                       "5) اجعل وضع العقود «One-way».\n"
                       "6) انسخ «API Key» الذي تعطيك إياه Binance وأرسله هنا.\n\n"
                       "⚠️ دعم Binance جديد ولم يُجرَّب بعد على حساب حقيقي: ابدأ بمبلغ صغير وتابع صفقاتك في Binance. "
                       "الحد الأقصى حالياً {cap} USDT."),
    "binance_linked": "✅ حسابك في Binance مربوط. (تجريبي، الحد الأقصى {cap} USDT. طريقتا «شبكة البيع» و«صبور» متاحتان في OKX فقط.)",
    "binance_bad_format": "هذا لا يشبه API Key. انسخه من Binance وأرسله وحده.",
    "binance_invalid": "لم تقبل Binance المفتاح. تأكد من المفتاح العام وقيد عنوان IP وصلاحية Futures، ثم أرسل API Key مرة أخرى.",
    "binance_no_futures": "المفتاح لا يملك صلاحية «Enable Futures». فعّلها ثم أرسل API Key مرة أخرى.",
    "binance_hedge": "وضع العقود عندك «Hedge». غيّره في Binance إلى «One-way» ثم أرسل API Key مرة أخرى.",
    "binance_restricted": "Binance لا تسمح بالاتصال من موقع خادم البوت، فلا يمكن الربط حالياً.",
    "binance_unavailable": "ربط Binance غير متاح على هذا الخادم بعد.",
    "binance_cap": "دعم Binance تجريبي، لذا حُدد المبلغ بـ {cap} USDT.",
    "exchange_busy": "لديك صفقات حقيقية يديرها البوت. أغلقها أولاً ثم غيّر المنصة.",
    "method_okx_only": "هذه الطريقة غير متاحة على Binance بعد. اختر طريقة أخرى.",
})
TXT["en"].update({
    "btn_binance": "🟡 Link Binance account (beta)",
    "binance_prompt": ("🟡 Link Binance (beta)\n\nSend no secret. The bot made a private key for you and keeps it encrypted.\n\n"
                       "1) On Binance: Profile → API Management → Create API → choose «Self-generated».\n"
                       "2) Paste this whole public key:\n<code>{pub}</code>\n"
                       "3) Enable «Futures» only. Never enable withdrawals or transfers.\n"
                       "4) Restrict the key to the IP address below.\n"
                       "5) Keep futures in «One-way» position mode.\n"
                       "6) Copy the «API Key» Binance gives you and send it here.\n\n"
                       "⚠️ Binance support is new and not yet proven on a real account: start small and watch your trades on Binance. "
                       "The current maximum is {cap} USDT."),
    "binance_linked": "✅ Your Binance account is linked. (Beta, maximum {cap} USDT. «Short grid» and «Patient» are OKX only.)",
    "binance_bad_format": "That does not look like an API Key. Copy it from Binance and send it alone.",
    "binance_invalid": "Binance did not accept the key. Check the public key, the IP restriction and the Futures permission, then send the API Key again.",
    "binance_no_futures": "The key lacks «Enable Futures». Enable it, then send the API Key again.",
    "binance_hedge": "Your futures are in «Hedge» mode. Change it to «One-way» on Binance, then send the API Key again.",
    "binance_restricted": "Binance does not allow connections from the bot server's location, so linking is not possible now.",
    "binance_unavailable": "Binance linking is not available on this server yet.",
    "binance_cap": "Binance support is in beta, so the amount was set to {cap} USDT.",
    "exchange_busy": "The bot is still managing real positions. Close them before changing exchange.",
    "method_okx_only": "This method is not available on Binance yet. Choose another one.",
})

TXT["ar"]["status_slow"] = "⏳ المنصة بطيئة الآن فلم يظهر رصيدك. صفقاتك وأوقافها على المنصة كما هي؛ اضغط «الحالة» بعد قليل."
TXT["en"]["status_slow"] = "⏳ The exchange is slow right now, so the balance is not shown. Your positions and stops stay on the exchange; tap Status again shortly."

TXT["ar"].update({"name_trend_x_wide": "الاتجاه المفلتر الموسّع", "name_momentum4h_wide": "زخم 4 ساعات الموسّع", "name_breakout1h": "اختراق الساعة"})
TXT["en"].update({"name_trend_x_wide": "Wide filtered trend", "name_momentum4h_wide": "Wide 4H momentum", "name_breakout1h": "Hourly breakout"})

# ---- mode menu and the spot grid card ----
TXT["ar"].update({
    "btn_single": "🎯 طريقة واحدة فقط",
    "single_pick": "اختر طريقة واحدة ليتداول بها البوت وحدها. ليستخدم كل الطرق اختر «البوت يقرر» أو «برافعة» أو «بلا رافعة».",
    "sc_spotgrid": "📡 إشارة من «الشبكة الفورية»\n{sym} هبط إلى {price}. شراء فوري بلا رافعة لدفعة واحدة مع أمر بيع تلقائي قرب {tp}. تُباع بخسارة فقط إذا كسرت العملة أسفل الشبكة أو انقلب اتجاه BTC للهبوط.",
})
TXT["en"].update({
    "btn_single": "🎯 One method only",
    "single_pick": "Pick one method for the bot to trade with on its own. To use every method choose Bot decides, Leveraged or No leverage.",
    "sc_spotgrid": "📡 Signal from «Spot grid»\n{sym} dipped to {price}. One spot lot with no leverage and an automatic sell order near {tp}. It is sold at a loss only if the coin breaks under the grid or BTC turns down.",
})
