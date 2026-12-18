import { startGuide } from "./botStartGuide";
// Minimal AR/EN dictionary for the AD_BOT's end-user-facing screens (owner
// request 2026-08-31: "at least ar/en"). The Super Admin panel stays
// Arabic-only — it's a single-operator surface (the platform owner), not
// a multi-audience one, so translating it doubles the work for zero real
// benefit; everything an ordinary member or bot creator sees is covered.

export type Lang = "ar" | "en";
export const DEFAULT_LANG: Lang = "ar";

type Dict = Record<string, { ar: string; en: string }>;

export const STR: Dict = {
  btnCreateAd: { ar: "➕ ضع إعلانك", en: "➕ Create Ad" },
  btnMyAds: { ar: "📢 إعلاناتي", en: "📢 My Ads" },
  btnOwnerPanel: { ar: "🛠 لوحة المشرف", en: "🛠 Supervisor panel" },
  ownerPanelTitle: { ar: "🛠 لوحة المشرف — إدارة بوتك:", en: "🛠 Supervisor panel — manage your bot:" },
  btnWatchEarn: { ar: "👀 شاهد واربح", en: "👀 Watch & Earn" },
  btnWallet: { ar: "💰 المحفظة", en: "💰 Wallet" },
  btnReferrals: { ar: "🙌 الإحالات", en: "🙌 Referrals" },
  btnStats: { ar: "📊 إحصائيات", en: "📊 Stats" },
  btnLanguage: { ar: "🌐 اللغة", en: "🌐 Language" },
  btnAccounts: { ar: "👤 حساباتي", en: "👤 My accounts" },
  accountsTitle: { ar: "حساباتك المرتبطة. من هنا تربط يوتيوب أو تغيّره.", en: "Linked accounts. Link or change YouTube here." },
  btnYoutubeLink: { ar: "▶️ تسجيل يوتيوب", en: "▶️ Sign in to YouTube" },
  btnYoutubeChange: { ar: "✏️ تغيير يوتيوب", en: "✏️ Change YouTube" },
  btnXLink: { ar: "𝕏 تحقق تويتر", en: "𝕏 Verify X" },
  btnTiktokLink: { ar: "🎵 تحقق تيك توك", en: "🎵 Verify TikTok" },
  btnFacebookLink: { ar: "📘 تحقق فيسبوك", en: "📘 Verify Facebook" },
  btnInstagramLink: { ar: "📸 تحقق إنستغرام", en: "📸 Verify Instagram" },
  btnSiteLink: { ar: "🔗 تحقق الرابط", en: "🔗 Verify link" },
  socialNeedCode: { ar: "ضع كود التحقق في وصف الحساب ثم أعد الضغط.", en: "Put the code in the account bio, then press again." },
  youtubeLinkPrompt: {
    ar: "افتح الرابط، ضع الكود في وصف قناتك، ثم الصق رابط القناة. بلا مفاتيح.\n\n{link}",
    en: "Link YouTube once. The bot then checks the subscription automatically.\n\n{link}",
  },
  youtubeLinkUnconfigured: {
    ar: "ربط يوتيوب غير مفعّل بعد على الخادم.",
    en: "YouTube linking is not configured on the server yet.",
  },
  youtubeNeedLinkAlert: { ar: "اربط يوتيوب أولاً", en: "Link YouTube first" },
  youtubeNotSubscribedAlert: { ar: "لم يظهر اشتراك في هذه القناة", en: "No subscription to this channel" },
  btnFaq: { ar: "❓ الأسئلة الشائعة", en: "❓ FAQ" },
  btnAskNova: { ar: "✨ مساعد الذكاء", en: "✨ AI assistant" },
  askNovaPrompt: {
    ar: "✨ اكتب سؤالك وسيجيبك مساعد الذكاء: نبذة، نص إعلان، أول رسالة، أو أي سؤال يخص عملك هنا.",
    en: "✨ Type your question and the AI assistant will answer: a bio, ad copy, a first message, or any question about your work here.",
  },
  btnDeposit: { ar: "📥 إيداع", en: "📥 Deposit" },
  btnStarsDeposit: { ar: "⭐ إيداع بنجوم تيليجرام", en: "⭐ Deposit with Telegram Stars" },
  starsDepositPrompt: { ar: "⭐ اختر كمية النجوم لشحن رصيدك:", en: "⭐ Choose how many Stars to deposit:" },
  starsDepositDone: { ar: "✅ تم شحن {amount} في رصيدك.\n💰 رصيدك الحالي: {balance}", en: "✅ {amount} added to your balance.\n💰 Current balance: {balance}" },
  btnWithdraw: { ar: "📤 سحب", en: "📤 Withdraw" },
  btnBack: { ar: "🔙 القائمة الرئيسية", en: "🔙 Main Menu" },
  btnRetweet: { ar: "🔁 إعادة تغريد", en: "🔁 Retweet" },
  btnFollow: { ar: "➕ متابعة", en: "➕ Follow" },
  btnConfirmSend: { ar: "✅ تأكيد الإرسال", en: "✅ Confirm" },
  btnCancel: { ar: "❌ إلغاء", en: "❌ Cancel" },
  btnDepositNow: { ar: "💳 إيداع الآن", en: "💳 Deposit Now" },
  btnLangAr: { ar: "🇸🇦 العربية", en: "🇸🇦 Arabic" },
  btnLangEn: { ar: "🇬🇧 English", en: "🇬🇧 English" },
  btnSharePhone: { ar: "📱 مشاركة رقم الهاتف", en: "📱 Share phone number" },
  btnWantOwnBot: { ar: "ℹ️ أريد بوتاً مماثلاً", en: "ℹ️ I want a bot like this" },
  btnFreeTools: { ar: "🌐 أدوات مجانية إضافية", en: "🌐 More free tools" },
  freeToolsPromo: {
    ar: "🎁 لدينا أيضاً أدوات مجانية بالكامل تعمل مباشرة في متصفحك، بلا تسجيل ولا حدود استخدام — حاسبة الزكاة، محول التاريخ الهجري، مولّد سيرة ذاتية وفواتير عربية، بطاقة أعمال رقمية، ومحول عملات رقمية وغيرها:\n{link}",
    en: "🎁 We also have completely free tools that work right in your browser, no signup or usage limits — zakat calculator, Hijri date converter, Arabic CV and invoice generators, a digital business card, a crypto converter, and more:\n{link}",
  },
  btnProceedPurchase: { ar: "💳 متابعة للشراء", en: "💳 Proceed to purchase" },
  btnContactAdmin: { ar: "📩 راسل المنصة", en: "📩 Contact support" },
  contactAdminPrompt: {
    ar: "📩 اكتب رسالتك الآن وسأرسلها مباشرة للمنصة. سيصلك الرد هنا في نفس هذه المحادثة بمجرد أن يرد.",
    en: "📩 Type your message now and I'll send it straight to the platform. The reply will arrive right here.",
  },
  contactAdminSent: { ar: "✅ تم إرسال رسالتك للمنصة، بانتظار الرد.", en: "✅ Your message was sent to the platform — waiting for a reply." },

  welcome: {
    ar: startGuide("AD").replace("اضغط «معلومات»", "اضغط «❓ الأسئلة الشائعة»"),
    en:
      "📢 Welcome to the Ads & Earn platform\nPromote your project, or earn by watching other people's ads.\n\n" +
      "⚙️ How it works\n1️⃣ Tap «➕ Create Ad» to place your ad.\n2️⃣ Or tap «👀 Watch & Earn» to watch ads and earn.\n3️⃣ Track your balance in «💰 Wallet».\n\n" +
      "📂 Contents\n➕ Create Ad · 📢 My Ads · 👀 Watch & Earn · 💰 Wallet · 🙌 Referrals · 📊 Stats\n\n" +
      "ℹ️ For more, tap «❓ FAQ».",
  },
  adminNote: { ar: "\n\n🛠 أنت مالك المنصة — أرسل /admin لفتح لوحة التحكم.", en: "\n\n🛠 You're the platform owner — send /admin to open the control panel." },
  mainMenuTitle: { ar: "🏠 القائمة الرئيسية:", en: "🏠 Main menu:" },
  chooseUnknown: { ar: "يرجى الاختيار من القائمة السفلية فقط.", en: "Please choose from the menu below only." },

  createAdTitle: { ar: "📢 إضافة إعلان جديد\nاختر المنصة:", en: "📢 New ad\nChoose a platform:" },
  choosePlatform: { ar: "اختر المنصة:", en: "Choose a platform:" },
  walletTitle: { ar: "💳 قسم المحفظة", en: "💳 Wallet" },
  walletBalance: { ar: "رصيدك الحالي: {balance}\nاختر العملية المطلوبة:", en: "Your balance: {balance}\nChoose an action:" },
  referralLink: { ar: "🔗 رابط الإحالة الخاص بك:\n{link}", en: "🔗 Your referral link:\n{link}" },
  // {count} = real, live count of prisma.user.count({ referredBy: this
  // user's id }) — computed fresh every time this screen is shown, never
  // cached, so it can never drift from the real number.
  referralContestIntro: {
    ar: "🏆 مسابقة: أول 3 أشخاص يدعون 500 عضو حقيقي إلى هذا البوت يحصلون على بوت مماثل خاص بهم، بكل وظائفه — البوت نفسه مجاناً بالكامل (وليس الإعلانات عليه).\n\n📊 عدد من دعوتهم حتى الآن: {count} / 500",
    en: "🏆 Contest: the first 3 people to invite 500 real members to this bot get their own identical bot, with every feature — the bot itself is completely free (not the ads run on it).\n\n📊 Real invites so far: {count} / 500",
  },
  referralContestWon: {
    ar: "\n\n🎉 مبروك! وصلت إلى 500 دعوة حقيقية وأنت من أول 3 فائزين في هذه المسابقة. راسل المنصة الآن من زر «📩 راسل المنصة» ليفعّل بوتك الخاص.",
    en: "\n\n🎉 Congratulations! You've reached 500 real invites and are one of the first 3 winners of this contest. Contact the platform now via the \"📩 Contact support\" button to get your own bot activated.",
  },
  referralContestFull: {
    ar: "\n\nملاحظة: الفائزون الثلاثة في هذه المسابقة مكتملون بالفعل — يمكنك الاستمرار بالإحالة لربح عمولة حقيقية من كل شخص تدعوه.",
    en: "\n\nNote: this contest's 3 winner slots are already taken — you can still keep inviting for real, ongoing commission on everyone you refer.",
  },
  referralEarningInfo: {
    ar: "\n\n💰 بالإضافة إلى المسابقة: تربح 5% من أرباح كل شخص تدعوه من كل مهمة يُنجزها، مدى الحياة، بلا حد أقصى — تُضاف تلقائياً لرصيدك فور إنجازه المهمة.",
    en: "\n\n💰 On top of the contest: you earn 5% of every task reward completed by anyone you refer, for life, with no limit — credited to your balance automatically the moment they complete it.",
  },
  referralOwnerB2B: {
    ar: "\n\n🎁 كمنشئ لهذا البوت، رابط منفصل خاص بك لدعوة منشئي بوتات آخرين — تربح 5% من صافي أرباح المنصة من كل بوت يُفعَّل عبره، مدى الحياة:\n{link}",
    en: "\n\n🎁 As this bot's creator, here's your separate link for inviting other bot owners — you earn 5% of the platform's net profit from every bot activated through it, for life:\n{link}",
  },
  langCurrent: { ar: "اختر لغتك المفضّلة:", en: "Choose your preferred language:" },
  langSet: { ar: "✅ تم تعيين اللغة إلى العربية.", en: "✅ Language set to English." },
  faqBody: {
    ar: "ℹ️ بوت الإعلان والربح\n\nمنصة متكاملة للإعلان الرقمي والربح من المهام — روّج لمشروعك أو اكسب من تنفيذ المهام.\n\n━━━━━━━━━━━━━━━\n📢 ضع إعلانك (للمعلنين):\n• أنشئ إعلاناً لقناتك أو موقعك أو حسابك على أي منصة.\n• حدد المنصة المستهدفة: تلجرام، يوتيوب، تويتر، تيك توك، فيسبوك، انستغرام، أو رابط مباشر.\n• حدد ميزانيتك وسعر المهمة — تظهر لك تكلفة الزيارات والمهام المكتملة في تقارير الحملة.\n• تتبع أداء إعلانك من «إعلاناتي».\n\n━━━━━━━━━━━━━━━\n👀 شاهد واربح (للمستخدمين):\n• تصفح المهام المتاحة على المنصة التي تختارها.\n• نفّذ المهمة: انضم إلى قناة تيليجرام أو افتح رابط الإعلان الخارجي.\n• يُتحقق تلقائياً من تنفيذك وتُضاف الأرباح لرصيدك.\n\n━━━━━━━━━━━━━━━\n✅ نظام التحقق:\n• اشتراك قنوات ومجموعات تيليجرام يُتحقق منه مباشرة عبر عضوية تيليجرام.\n• المنصات الخارجية تُحتسب كزيارة للرابط بعد فتحه والانتظار 15 ثانية؛ لا نزعم إثبات المتابعة أو الاشتراك فيها.\n• أنظمة حماية ضد الحسابات المكررة والتلاعب.\n\n━━━━━━━━━━━━━━━\n💰 المحفظة:\n• 💵 إيداع — اشحن رصيدك لنشر الإعلانات.\n• 💸 سحب — اسحب أرباحك (حد أدنى مطلوب).\n\n━━━━━━━━━━━━━━━\n👥 الإحالات:\n• ادعُ أصدقاءك واكسب نسبة من أرباحهم.\n\n━━━━━━━━━━━━━━━\n📊 إحصائياتي:\n• تتبع أرباحك ومهامك وإعلاناتك.\n\n━━━━━━━━━━━━━━━\n🌐 اللغة:\n• البوت يدعم العربية والإنجليزية.\n\nهل تريد بوتاً كهذا لنفسك؟ اضغط الزر أدناه.",
    en: "ℹ️ Ad & Earn Bot\n\nA complete platform for digital advertising and earning from tasks — promote your project or earn by completing tasks.\n\n━━━━━━━━━━━━━━━\n📢 Create Ad (for advertisers):\n• Create an ad for your channel, website, or social media account.\n• Choose your target platform: Telegram, YouTube, Twitter, TikTok, Facebook, Instagram, or direct link.\n• Set your budget and task price; campaign reports show tracked visits and completed tasks.\n• Track your ad performance from \"My Ads\".\n\n━━━━━━━━━━━━━━━\n👀 Watch & Earn (for users):\n• Browse available tasks on your chosen platform.\n• Complete the task: join a Telegram channel or open the external ad destination.\n• Verification happens automatically and earnings are added to your balance.\n\n━━━━━━━━━━━━━━━\n✅ Verification System:\n• Telegram channel/group membership is checked directly through Telegram.\n• Other platforms are counted as outbound visits after opening the destination and waiting 15 seconds; follows and subscriptions are not independently verified.\n• Protection systems against duplicate accounts and fraud.\n\n━━━━━━━━━━━━━━━\n💰 Wallet:\n• 💵 Deposit — fund your account to run ads.\n• 💸 Withdraw — cash out your earnings (minimum required).\n\n━━━━━━━━━━━━━━━\n👥 Referrals:\n• Invite friends and earn a percentage of their earnings.\n\n━━━━━━━━━━━━━━━\n📊 My Stats:\n• Track your earnings, tasks, and ads.\n\n━━━━━━━━━━━━━━━\n🌐 Language:\n• The bot supports Arabic and English.\n\nWant a bot like this for yourself? Tap the button below.",
  },

  withdrawAmountPrompt: { ar: "أرسل المبلغ المراد سحبه بالدولار (الحد الأدنى ${min}):", en: "Send the amount to withdraw in USD (minimum ${min}):" },
  withdrawMinError: { ar: "الحد الأدنى للسحب ${min}. أرسل رقماً صحيحاً.", en: "Minimum withdrawal is ${min}. Send a valid number." },
  withdrawInsufficient: { ar: "رصيدك {balance} فقط.", en: "Your balance is only {balance}." },
  withdrawSent: { ar: "تم استلام طلب سحب {amount}، ويُعالَج تلقائياً وتصلك النتيجة هنا.", en: "Withdrawal request for {amount} received. It is processed automatically and you will get the result here." },
  withdrawAddressPrompt: { ar: "أرسل عنوان محفظتك (USDT-TRC20 أو TON) لاستلام السحب:", en: "Send your wallet address (USDT-TRC20 or TON) to receive the withdrawal:" },
  withdrawAddressError: { ar: "أرسل عنوان محفظة صالح.", en: "Send a valid wallet address." },

  phoneVerifyPrompt: {
    ar: "🔒 لحماية المنصة من الحسابات الوهمية، يرجى تأكيد رقم هاتفك أولاً بالضغط على الزر أدناه:",
    en: "🔒 To protect the platform from fake accounts, please verify your phone number first by tapping the button below:",
  },
  phoneVerified: { ar: "✅ تم تأكيد رقم هاتفك بنجاح. يمكنك الآن إتمام المهام.", en: "✅ Your phone number is verified. You can now complete tasks." },
  phoneMismatch: { ar: "⚠️ يجب مشاركة رقم هاتفك الخاص فقط.", en: "⚠️ You must share your own phone number." },
  phoneRequiredAlert: { ar: "🔒 يجب تأكيد رقم هاتفك أولاً — انظر الرسالة الجديدة.", en: "🔒 You must verify your phone number first — see the new message." },
  accountFlaggedAlert: { ar: "🚫 تم إيقاف حسابك مؤقتاً لأسباب أمنية. تواصل مع الدعم.", en: "🚫 Your account is temporarily on hold for security reasons. Contact support." },

  carouselReport: { ar: "🚩 إبلاغ", en: "🚩 Report" },
  reportAlready: { ar: "لقد أبلغت عن هذا الإعلان مسبقاً.", en: "You've already reported this ad." },
  reportReceived: { ar: "✅ تم استلام بلاغك، شكراً لك.", en: "✅ Report received, thank you." },

  adAutoRejected: {
    ar: "⚠️ تم رفض إعلانك تلقائياً لمخالفته شروط المحتوى (كلمات محظورة أو رابط غير آمن). لم يُخصم أي مبلغ من رصيدك.",
    en: "⚠️ Your ad was automatically rejected for violating content rules (banned words or an unsafe link). No amount was charged.",
  },

  btnScopeTargeted: { ar: "🎯 حملة خاصة بهذا البوت", en: "🎯 This bot only" },
  btnScopeGlobal: { ar: "🌐 حملة عامة في كافة البوتات", en: "🌐 Global — all bots" },
  adScopePrompt: {
    ar: "أين تريد عرض حملتك؟\n🎯 خاصة: تظهر فقط لمستخدمي هذا البوت.\n🌐 عامة: تظهر في كل البوتات على المنصة (أولوية لهذا البوت أولاً).",
    en: "Where should your campaign appear?\n🎯 This bot only: shown just to this bot's users.\n🌐 Global: shown across every bot on the platform (this bot gets priority).",
  },
  adReviewScope: { ar: "النطاق: {scope}", en: "Scope: {scope}" },
  adSubtypePrompt: { ar: "اختر نوع مهمة تويتر:", en: "Choose the Twitter task type:" },
  adDescriptionPrompt: { ar: "أرسل وصف حملتك (نص قصير يظهر للمستخدمين):", en: "Send your campaign description (short text shown to users):" },
  adTargetPrompt: { ar: "أرسل الرابط/الحساب/القناة الذي تريد الترويج له:", en: "Send the link/account/channel you want to promote:" },
  adBudgetPrompt: { ar: "حدد ميزانية حملتك بالدولار (مثال: 100):", en: "Set your campaign budget in USD (example: 100):" },
  adCpcPrompt: { ar: "حدد السعر لكل نقرة/مهمة بالدولار (الحد الأدنى ${min}):", en: "Set the cost per click/task in USD (minimum ${min}):" },
  adDescriptionEmptyError: { ar: "أرسل وصفاً غير فارغ.", en: "Send a non-empty description." },
  adTargetEmptyError: { ar: "أرسل رابطاً أو حساباً أو قناة فعلياً — لا يمكن ترك هذا الحقل فارغاً.", en: "Send an actual link, account, or channel — this field can't be empty." },
  adTelegramChannelNotFound: {
    ar: "⚠️ تعذّر العثور على {handle} على تيليجرام. تأكد من صحة معرّف القناة/المجموعة (يجب أن تكون عامة) وأرسله مجدداً.",
    en: "⚠️ Couldn't find {handle} on Telegram. Make sure the channel/group username is correct (it must be public) and send it again.",
  },
  adTelegramBotNotAdminWarning: {
    ar: "✅ تم العثور على {handle}، لكن يجب إضافة هذا البوت كـ«مشرف (Admin)» فيها ليتمكن من التحقق من انضمام المشاهدين — وإلا فلن يحصل أي مشاهد على المكافأة لاحقاً. أضف البوت كمشرف ثم تابع.",
    en: "✅ Found {handle}, but this bot must be added as an ADMIN there to verify viewers actually joined — otherwise no viewer will ever be able to claim the reward. Add the bot as admin, then continue.",
  },
  adTelegramBotTargetOwnPlatform: {
    ar: "✅ تم العثور على {handle} — وهو أحد بوتات منصتنا، لذا سيتم تأكيد مشاهدة كل مستخدم تلقائياً وفورياً بمجرد ضغطه «ابدأ» فيه، دون أي إعداد إضافي منك.",
    en: "✅ Found {handle} — it's one of our own platform's bots, so every viewer's visit is confirmed automatically the instant they tap Start there, no extra setup needed.",
  },
  adTelegramBotTargetExternal: {
    ar: "✅ تم العثور على {handle}. تنبيه: بما أنه بوت خارجي لا تديره منصتنا، لا يمكننا تأكيد ما يفعله المستخدم بداخله فعلياً — سيُعتمد بدلاً من ذلك على مرور الوقت المطلوب بعد فتحه، كما في إعلانات الروابط الخارجية.",
    en: "✅ Found {handle}. Note: since it's an external bot not run by our platform, we can't confirm what the user actually does inside it — verification will instead rely on the required time elapsing after they open it, same as external link ads.",
  },
  adBudgetError: { ar: "أرسل رقماً صحيحاً أكبر من صفر بالدولار.", en: "Send a valid number greater than zero, in USD." },
  adCpcMinError: { ar: "السعر لكل نقرة على {platform} لا يقل عن ${min}.", en: "Cost per click on {platform} must be at least ${min}." },
  adCpcOverBudgetError: { ar: "السعر لكل نقرة أكبر من الميزانية الكلية.", en: "Cost per click is greater than the total budget." },
  adReviewTitle: { ar: "مراجعة حملتك — {platform}", en: "Review your campaign — {platform}" },
  adReviewType: { ar: "النوع: {type}", en: "Type: {type}" },
  adReviewDesc: { ar: "الوصف: {desc}", en: "Description: {desc}" },
  adReviewTarget: { ar: "الهدف: {target}", en: "Target: {target}" },
  adReviewBudget: { ar: "الميزانية: {budget}", en: "Budget: {budget}" },
  adReviewCpc: { ar: "سعر النقرة: {cpc}", en: "Cost per click: {cpc}" },
  adReviewClicks: { ar: "عدد النقرات المتوقع: ~{clicks}", en: "Expected clicks: ~{clicks}" },
  adCancelled: { ar: "أُلغيت الحملة.", en: "Campaign cancelled." },
  adInsufficientBalance: {
    ar: "الميزانية {budget} أكبر من رصيدك ({balance}).\nأودع رصيداً ثم اضغط «✅ تأكيد الإرسال» مجدداً:\n{link}",
    en: "Budget {budget} is greater than your balance ({balance}).\nDeposit funds then tap \"✅ Confirm\" again:\n{link}",
  },
  adDepositThenConfirm: { ar: "بعد الإيداع اضغط «✅ تأكيد الإرسال» مجدداً لإطلاق حملتك.", en: "After depositing, tap \"✅ Confirm\" again to launch your campaign." },
  adLaunched: { ar: "تم إطلاق حملتك (خُصم {budget}). ستظهر الآن في «شاهد واربح» لكل المستخدمين.", en: "Your campaign is live (charged {budget}). It now appears in \"Watch & Earn\" for every user." },

  // "📢 إعلاناتي" — post-launch ad management (owner spec, 2026-08-31):
  // track clicks/remaining budget, pause/resume, cancel with refund, top up.
  myAdsEmpty: { ar: "لا توجد لديك إعلانات بعد. اضغط «➕ ضع إعلانك» لإنشاء أول حملة.", en: "You don't have any ads yet. Tap \"➕ Create Ad\" to launch your first campaign." },
  myAdsListTitle: { ar: "📢 إعلاناتك — اضغط على إعلان لإدارته:", en: "📢 Your ads — tap one to manage it:" },
  myAdNotFound: { ar: "لم يُعثر على هذا الإعلان أو أنه لا يخصك.", en: "That ad wasn't found, or it isn't yours." },
  myAdDetail: {
    ar: "📢 تفاصيل الإعلان #{id}\n\n🎯 المنصة: {platform}\n📌 الحالة: {status}\n💵 سعر النقرة: {cpc}\n💰 الميزانية الكلية: {total}\n💳 المتبقي: {remaining}\n📉 المُنفق حتى الآن: {spent}\n👆 عدد الإنجازات: {clicks}",
    en: "📢 Ad #{id} details\n\n🎯 Platform: {platform}\n📌 Status: {status}\n💵 Cost per click: {cpc}\n💰 Total budget: {total}\n💳 Remaining: {remaining}\n📉 Spent so far: {spent}\n👆 Completions: {clicks}",
  },
  myAdBtnPause: { ar: "⏸️ إيقاف مؤقت", en: "⏸️ Pause" },
  myAdBtnResume: { ar: "▶️ استئناف", en: "▶️ Resume" },
  myAdBtnCancel: { ar: "❌ إلغاء الإعلان", en: "❌ Cancel ad" },
  myAdBtnTopup: { ar: "💰 إضافة رصيد", en: "💰 Top up" },
  myAdBtnBackToList: { ar: "🔙 كل إعلاناتي", en: "🔙 All my ads" },
  myAdPaused: { ar: "⏸️ تم إيقاف الإعلان مؤقتاً. لن يظهر ضمن «شاهد واربح» حتى تستأنفه.", en: "⏸️ The ad is now paused. It won't appear in \"Watch & Earn\" until you resume it." },
  myAdResumed: { ar: "▶️ تم استئناف الإعلان، وأصبح ظاهراً في «شاهد واربح» مجدداً.", en: "▶️ The ad is active again and visible in \"Watch & Earn\"." },
  myAdCancelConfirm: {
    ar: "⚠️ سيتم إلغاء هذا الإعلان نهائياً واسترداد المتبقي منه ({amount}) إلى محفظتك. هل أنت متأكد؟",
    en: "⚠️ This will permanently cancel the ad and refund its remaining balance ({amount}) to your wallet. Are you sure?",
  },
  myAdCancelledOk: { ar: "❌ أُلغي الإعلان، وأُضيف {amount} إلى رصيد محفظتك.", en: "❌ The ad was cancelled and {amount} was added back to your wallet balance." },
  campaignEndedReport: {
    ar: "🏁 توقفت حملتك #{id} ({platform}) — لم تعد الميزانية المتبقية تكفي لمهمة أخرى.\n\n💰 إجمالي الإنفاق: {total}\n✅ المهام المكتملة: {clicks}\n\nيمكنك تشغيلها مجدداً بإضافة ميزانية من «إعلاناتي».",
    en: "🏁 Your campaign #{id} ({platform}) has stopped — the remaining budget is too small for another task.\n\n💰 Total spent: {total}\n✅ Completed tasks: {clicks}\n\nYou can resume it by adding more budget from \"My Ads\".",
  },
  myAdCancelAborted: { ar: "لم يتم الإلغاء.", en: "Cancellation aborted." },
  myAdBtnDelete: { ar: "🗑 حذف نهائياً", en: "🗑 Delete permanently" },
  myAdDeleteConfirm: {
    ar: "⚠️ سيُحذف هذا الإعلان نهائياً من قائمتك (هذه الحملة منتهية أصلاً ولا رصيد فيها لاسترداده). هل أنت متأكد؟",
    en: "⚠️ This will permanently delete this ad from your list (this campaign already ended, with nothing left to refund). Are you sure?",
  },
  myAdDeletedOk: { ar: "🗑 تم حذف الإعلان نهائياً.", en: "🗑 The ad was permanently deleted." },
  myAdTopupPrompt: { ar: "أرسل المبلغ الذي تريد إضافته لرصيد هذا الإعلان بالدولار:", en: "Send the amount in USD you want to add to this ad's budget:" },
  myAdTopupInvalid: { ar: "أرسل رقماً صحيحاً أكبر من صفر.", en: "Send a valid number greater than zero." },
  myAdTopupInsufficient: {
    ar: "المبلغ المطلوب {amount} أكبر من رصيد محفظتك ({balance}).\nأودع رصيداً أولاً:\n{link}",
    en: "The requested amount {amount} is greater than your wallet balance ({balance}).\nDeposit funds first:\n{link}",
  },
  myAdTopupDone: {
    ar: "✅ أُضيف {amount} لرصيد الإعلان. المتبقي الآن: {remaining}.",
    en: "✅ {amount} added to the ad's budget. Remaining balance is now: {remaining}.",
  },
  adStatusActive: { ar: "🟢 نشط", en: "🟢 Active" },
  adStatusPaused: { ar: "⏸️ متوقف مؤقتاً", en: "⏸️ Paused" },
  adStatusExpired: { ar: "🟡 نفذ الرصيد", en: "🟡 Out of budget" },
  adStatusCancelled: { ar: "⚪ ملغى", en: "⚪ Cancelled" },
  adStatusRejected: { ar: "🔴 مرفوض (مخالفة الشروط)", en: "🔴 Rejected (policy violation)" },
  adStatusFlagged: { ar: "🚩 موقوف (بلاغات مستخدمين)", en: "🚩 Flagged (user reports)" },

  watchNoAds: { ar: "لا حملات متاحة على هذه المنصة حالياً.", en: "No campaigns available on this platform right now." },
  watchForcedLabel: { ar: "🌟 عرض من المنصة", en: "🌟 Platform promotion" },

  // Single-ad InlineKeyboard carousel (owner instruction, 2026-08-31 — a
  // deliberate, explicit exception to the reply-keyboard-only rule for this
  // one screen only).
  carouselAdTitle: { ar: "🎯 {platform}", en: "🎯 {platform}" },
  carouselReward: { ar: "💰 المكافأة: {reward}", en: "💰 Reward: {reward}" },
  carouselTimerNotice: {
    ar: "⏱ بعد فتح الرابط ستظهر لك صفحة بها عدّاد {seconds} ثانية — انتظر حتى ينتهي، اضغط «متابعة» هناك، ثم عد واضغط «تحقق من الإنجاز» هنا. الضغط على «تحقق» قبل انتهاء العدّاد لن يُحتسب.",
    en: "⏱ After you open the link, a page with a {seconds}-second countdown will appear — wait for it to finish, tap \"Continue\" there, then come back and tap \"Verify completion\" here. Tapping Verify before the countdown ends won't count.",
  },
  carouselVerify: { ar: "✅ تحقق من الإنجاز", en: "✅ Verify completion" },
  carouselNext: { ar: "➡️ الإعلان التالي", en: "➡️ Next ad" },
  carouselExit: { ar: "❌ إلغاء/خروج", en: "❌ Cancel/Exit" },
  carouselNotDoneAlert: {
    ar: "⚠️ لم تكتمل مدة المراقبة بعد. إن كنت فتحت الرابط للتو، انتظر حتى ينتهي العدّاد في الصفحة ثم اضغط «متابعة» هناك، ثم أعد الضغط هنا.",
    en: "⚠️ The monitoring window hasn't finished yet. If you just opened the link, wait for the countdown on that page to finish and tap \"Continue\" there, then tap this button again.",
  },
  carouselSuccess: { ar: "🎉 تم إضافة {amount} لرصيدك بنجاح!\nرصيدك الآن: {balance}.", en: "🎉 {amount} added to your balance!\nYour balance is now: {balance}." },
  carouselSuccessReferralNudge: {
    ar: "\n\n💡 ادعُ صديقاً بهذا الرابط وستربح 5% إضافية من كل مهمة يُنجزها، مدى الحياة:\n{link}",
    en: "\n\n💡 Invite a friend with this link and earn an extra 5% of every task they complete, for life:\n{link}",
  },
  carouselCancelled: { ar: "تم إلغاء التصفح.", en: "Browsing cancelled." },
  carouselDone: { ar: "🎉 لا مزيد من الإعلانات المتاحة حالياً.", en: "🎉 No more ads available right now." },

  taskGone: { ar: "هذه المهمة لم تعد متاحة.", en: "This task is no longer available." },
  taskOwnCampaign: { ar: "لا يمكنك إتمام حملتك الخاصة.", en: "You can't complete your own campaign." },
  taskNotJoined: { ar: "لم يتم التحقق من انضمامك بعد إلى {channel}. انضم ثم أعد المحاولة.", en: "Couldn't verify you've joined {channel} yet. Join then try again." },
  taskVerifyFailed: { ar: "تعذّر التحقق من العضوية. تأكد أن رابط القناة صحيح وأن البوت مشرف فيها.", en: "Couldn't verify membership. Make sure the channel link is correct and the bot is an admin there." },
  taskAlreadyClaimed: { ar: "استفدت من هذه المهمة مسبقاً.", en: "You've already claimed this task." },
  taskRewarded: { ar: "أُضيف {amount}! رصيدك الآن: {balance}.", en: "{amount} added! Your balance is now: {balance}." },

  statsTitle: {
    ar: "📊 إحصائياتك:\nحملات أنشأتها: {ads}\nإجمالي الصرف: {spent}\nمهام أتممتها: {tasks}\nإجمالي أرباحك: {earned}",
    en: "📊 Your stats:\nCampaigns created: {ads}\nTotal spent: {spent}\nTasks completed: {tasks}\nTotal earned: {earned}",
  },

  depositChoose: { ar: "اختر مبلغ الإيداع وعملتك المفضّلة (USDT, TRX, TON, LTC, SOL...) في الصفحة:\n{link}", en: "Choose your deposit amount and preferred currency (USDT, TRX, TON, LTC, SOL...) on the page:\n{link}" },

  // Native TON deposit — a second, direct path alongside the NOWPayments
  // link above (owner spec, 2026-09-02), shown only when the platform's
  // shared hot wallet is configured.
  btnTonDeposit: { ar: "💎 إيداع TON / USDT مباشر", en: "💎 Direct TON / USDT Deposit" },
  tonDepositInfo: {
    ar: "💎 إيداع TON أو USDT مباشر (أسرع وأقل رسوماً من الدفع عبر NOWPayments)\n\n📮 العنوان: {address}\n🔖 رمز التعريف (Memo/Comment) الخاص بك: {memo}\n\n✅ يمكنك إرسال TON أو USDT (فقط على شبكة TON — لا ترسل USDT من شبكة أخرى مثل TRC20/ERC20 لهذا العنوان).\n⚠️ يجب إضافة رمز التعريف أعلاه بالضبط في خانة \"التعليق/Comment/Memo\" عند التحويل، وإلا لن يُحتسب إيداعك تلقائياً.\n\n⏳ يُضاف المبلغ لرصيدك تلقائياً خلال 24 ساعة من تأكيد المعاملة على الشبكة.",
    en: "💎 Direct TON or USDT deposit (faster and cheaper than paying via NOWPayments)\n\n📮 Address: {address}\n🔖 Your memo/comment code: {memo}\n\n✅ You can send either TON or USDT (TON network only — do not send USDT from another network like TRC20/ERC20 to this address).\n⚠️ You must add the code above exactly in the transfer's \"Comment/Memo\" field, or your deposit won't be credited automatically.\n\n⏳ The amount is added to your balance automatically within 24 hours of the transaction confirming on-chain.",
  },

  // "أريد بوتاً مماثلاً" — the paid bot-purchase flow (owner spec,
  // 2026-08-31). Deliberately says only what a buyer needs to decide: the
  // 50% user payout as a selling point, not the internal creator/platform
  // split or referral mechanics.
  wantOwnBotInfo: {
    ar: "ℹ️ إنشاء بوتك الخاص\n\nيمكنك امتلاك بوت إعلانات وربح خاص بك، يعمل بنفس نظام هذا البوت بالكامل:\n\n📌 كيف يعمل؟\n• مستخدمو بوتك يربحون 50% من قيمة كل مهمة يكملونها (مشاهدة إعلان، الانضمام لقناة، وغيرها).\n• يمكنهم أيضاً إنشاء إعلاناتهم الخاصة داخل بوتك.\n• أنت مشرف البوت وتحصل على عمولة من كل مهمة تُنجز داخله، قابلة للسحب.\n\n🆓 مجاني: عمولتك 10% من كل مهمة.\n💎 مدفوع (20$ مرة واحدة): عمولتك 20% من كل مهمة.\n\nكود التفعيل يصلك تلقائياً بعد اختيار الخطة. اضغط الزر أدناه:",
    en: "ℹ️ Create your own bot\n\nYou can own your own ads-and-earnings bot, running on the exact same system as this one:\n\n📌 How it works?\n• Your bot's users earn 50% of the value of every task they complete (watching an ad, joining a channel, etc.).\n• They can also create their own ad campaigns inside your bot.\n• As the bot's supervisor you earn a commission on every task done inside it, withdrawable.\n\n🆓 Free: your commission is 10% of each task.\n💎 Paid ($20 once): your commission is 20% of each task.\n\nYour activation code arrives automatically once you pick a plan. Tap below:",
  },
  purchaseBankInfo: {
    ar: "💳 لإتمام الشراء ({amount}$)، حوّل المبلغ عبر إحدى الطرق التالية:\n\n🏦 تحويل بنكي:\nالمستفيد: {holder}\nرقم الحساب: {account}\n\n💵 أو USDT ({usdtNet}):\n{usdtAddr}\n\nبعد التحويل، أرسل هنا اسمك أو رقم/مرجع عملية التحويل للمراجعة:",
    en: "💳 To complete the purchase (${amount}), transfer via one of the following:\n\n🏦 Bank transfer:\nBeneficiary: {holder}\nAccount number: {account}\n\n💵 Or USDT ({usdtNet}):\n{usdtAddr}\n\nAfter transferring, send your name or the transfer reference here for review:",
  },
  purchaseRefEmptyError: { ar: "أرسل اسمك أو رقم مرجع التحويل.", en: "Send your name or the transfer reference." },
  purchaseSubmitted: {
    ar: "✅ تم إرسال طلبك للمراجعة. بعد التحقق من التحويل سيصلك كود التفعيل وخطوات إنشاء بوتك خلال 24 ساعة.",
    en: "✅ Your request has been sent for review. Once your transfer is verified, you'll receive an activation code and setup steps within 24 hours.",
  },
};

export function t(lang: Lang, key: keyof typeof STR, vars?: Record<string, string | number>): string {
  let s = STR[key]?.[lang] ?? STR[key]?.ar ?? String(key);
  if (vars) {
    for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v));
  }
  return s;
}
