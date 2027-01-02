// Real, live Telegram bots the owner runs — single source of truth for
// the free-tools page, the homepage, and the telegram-post promo cron, so
// a new bot (or a change to one) only needs to be added here once.
//
// Owner directive 2026-09-23: the bot TEMPLATES stay private (deploying a
// copy of a template is owner-only), but the owner's own running bots are
// meant to be advertised publicly — each card links straight to the bot on
// Telegram, never to the builder/template page on the site. Links and
// wording are the owner's own.
//
// Never put a ?start=<id> payload on these links: adBotLogic.ts treats any
// /start payload as a referral, which would credit every visitor from a
// public card to one account (real bug fixed 2026-09-22).
export const LIVE_BOTS = [
  {
    href: "https://t.me/Sham_test0_bot",
    title: "بوت الإعلان والمهام",
    desc: "🚀 روّج لمشروعك أو قناتك لجمهور حقيقي داخل تليجرام، أو نفّذ مهاماً بسيطة يعرضها المعلنون.",
  },
  {
    href: "https://t.me/ArabicAds_bot",
    title: "بوت تحميل الوسائط",
    desc: "تحميل الفيديو والصوت والصور من جميع منصات التواصل الاجتماعي — فقط أرسل الرابط واحصل على ملفك بأعلى جودة.",
  },
  {
    href: "https://t.me/Saragptbotbot",
    title: "بوت فرص العمل والمتجر",
    desc: "بوابتك الشاملة لإيجاد فرص العمل والوظائف اليومية، واستعراض أفضل المنتجات والعروض الحصرية في متجر البيع والشراء.",
  },
  {
    href: "https://t.me/Saragptbot",
    title: "بوت التعارف والزواج",
    desc: "هنا تلتقي الأرواح الطيبة. بوت الزواج والتعارف الشرعي — خطوتك الأولى لإيجاد الشريك.",
  },
  {
    href: "https://t.me/Adsbyeadsbot",
    title: "البوت الطبي",
    desc: "بوت طبي مخصص بالأدوار ومبرمج بحسب المستخدم لكل من المرضى والأطباء والصيادلة والعيادات والمشافي 💎",
  },
  {
    href: "https://t.me/ie3terafatbot",
    title: "بوت الاعترافات المجهولة",
    desc: "أنشئ صندوق اعترافاتك الآن! شارِك الرابط في حساباتك، بوت صارحني واكتشف ما يُخفيه الآخرون عنك بكل سرية وأمان.",
  },
  // The owner's TON projects (2026-12-25), so the site's bot list and the Mini Apps' house slots show them too. Wording from each bot's own welcome.
  {
    href: "https://t.me/AtharDaysBot",
    title: "أثر: رمز لكل يوم",
    desc: "🕰 لكل يوم في التقويم رمز واحد فقط: يوم ميلادك أو زواجك أو يوم تحبه، رمز حيّ يمكنك إهداؤه. للذكرى والاقتناء، بلا وعد بربح.",
  },
  {
    href: "https://t.me/PalmyraLaunchBot",
    title: "منصة تدمر لانش",
    desc: "🪙 أطلق عملتك على شبكة TON بلا برمجة، أو تصفّح العملات التي أطلقها غيرك. الرسوم ثابتة وتظهر قبل التأكيد. ليست نصيحة مالية.",
  },
  {
    href: "https://t.me/Zenobia_Palmyrabot",
    title: "قافلة زنوبيا",
    desc: "👑 عملة زنوبيا تدمر (ZNBt) وجواز طريق الحرير ولوحة القافلة، مستوحاة من ملكة تدمر. ليست نصيحة مالية، والعملات الرقمية محفوفة بالمخاطر.",
  },
] as const;
