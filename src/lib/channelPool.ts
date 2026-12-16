import { FREE_TOOLS } from "@/lib/freeTools";
import { BOT_LANDINGS } from "@/lib/botLanding";
import { NEWS_ITEMS } from "@/lib/newsItems";
import { EVENT_ITEMS } from "@/lib/eventsIndex";
import { EVENT_EXTRAS } from "@/lib/eventsExtra";
import { ARTICLE_ITEMS } from "@/lib/articlesIndex";
import { SITE_URL } from "@/lib/siteUrl";
import { EXCLUDED_PUBLIC_BOT_SLUGS, ensureEnglishFirst } from "@/lib/publicChannelPolicy";
// One designed card per free tool (promo/remotion/scripts/tool-cards.mjs): tool name and promise beside the real page in a phone.
import TOOL_CARDS from "../../public/promo/tools/manifest.json";

// Everything the channel can promote, built from the site's own data so a new
// tool, bot page, news item, event or article joins the rotation by itself.
// Only public pages: nothing owner-only has a path in here.
export type PoolKind = "tool" | "bot" | "news" | "event" | "article" | "project" | "coin";
export type PoolItem = {
  kind: PoolKind;
  id: string;
  title: string;
  blurb: string;
  url: string; // page on our site (also used for the link preview)
  cta: string; // button label
  target?: { url: string; label: string }; // optional second button (e.g. the bot itself)
  tags: string[];
  emoji?: string; // leading emoji of the headline (taken from the source title when it has one)
  image?: string; // a designed card for this item (absolute URL); the post goes out as a photo with the text as its caption
  en?: string; // one short English line that opens the post (the public channel is English-first); item-specific, never a generic header
  // Evergreen content (tools, bots) may repeat after this many days; dated
  // content (news/events/articles) is posted once.
  repeatDays: number;
};

// The owner's own projects (Zenobia, Athar): fixed wording, written once here, never left to a model. No promise of any return, ever.
const ZENOBIA_BUY = "https://t.me/blum/app?startapp=memepadjetton_ZNB_gMTPq-ref_GcJK8kBUGD";
const ZENOBIA_BOT = "https://t.me/Zenobia_Palmyrabot";
const ZENOBIA_CHANNEL = "https://t.me/Zenobiaton";
const LITERIUM = (process.env.NEXT_PUBLIC_LITERIUM_URL || "https://literium.ai.studio/").trim();
const LITERIUM_APK = `${LITERIUM.replace(/\/$/, "")}/downloads/Literium.apk`;
const ATHAR_BOT = (process.env.NEXT_PUBLIC_ATHAR_BOT_URL || "https://t.me/AtharDaysBot").trim();

const clean = (s: string) => s.replace(/\s+/g, " ").trim();
const short = (s: string, n: number) => (clean(s).length > n ? clean(s).slice(0, n - 1).trimEnd() + "…" : clean(s));
// Strip decorative leading emoji so the template can add its own header.
const noEmoji = (s: string) => clean(s.replace(/^[\p{Extended_Pictographic}️\s]+/u, ""));
const leadEmoji = (s: string) => (clean(s).match(/^\p{Extended_Pictographic}️?/u) || [""])[0];

export type PoolFlags = { znbt: boolean; platform: boolean };
const PLATFORM_BOT = (process.env.NEXT_PUBLIC_PLATFORM_BOT_URL || "https://t.me/PalmyraLaunchBot").trim();

/** Posts about ZNBt and Palmyra Launch. Fixed wording, English line first, never a promise; they exist only once the owner has launched / opened. */
export function platformPosts(flags: PoolFlags): PoolItem[] {
  const out: PoolItem[] = [];
  if (flags.znbt) out.push({
    kind: "project", id: "project:znbt", title: "ZNBt · عملة زنوبيا الجديدة", emoji: "🪙",
    en: "ZNBt on TON · Not financial advice; crypto is risky.",
    blurb: "عملة زنوبيا الجديدة على شبكة TON، أُطلقت على منصتنا والرسوم ظاهرة في الصفحة قبل أي خطوة. ليست نصيحة مالية، والعملات الرقمية محفوفة بالمخاطر.",
    url: `${SITE_URL}/zenobia/coins.html`, cta: "🪙 Palmyra Launch", target: { url: PLATFORM_BOT, label: "🤖 Palmyra Launch bot" },
    tags: ["#ZNBt", "#TON"], repeatDays: 3,
  });
  if (flags.platform) out.push({
    kind: "project", id: "project:palmyra-launch", title: "Palmyra Launch · تدمر لانش", emoji: "🚀",
    en: "Launch a coin on TON in a few taps · Not financial advice.",
    blurb: "أطلق عملتك على شبكة TON بخطوات قليلة، أو تصفّح العملات التي أطلقها غيرك. الرسوم ثابتة وتظهر لك قبل التأكيد. ليست نصيحة مالية.",
    url: `${SITE_URL}/zenobia/coins.html`, cta: "🪙 Open Palmyra Launch", target: { url: PLATFORM_BOT, label: "🤖 Palmyra Launch bot" },
    tags: ["#PalmyraLaunch", "#TON"], repeatDays: 3,
  });
  return out;
}

export function buildPool(flags: PoolFlags = { znbt: false, platform: false }): Record<PoolKind, PoolItem[]> {
  const tools: PoolItem[] = FREE_TOOLS.filter((t) => !t.href.startsWith("/bashar")).map((t) => ({
    kind: "tool",
    id: `tool:${t.href}`,
    title: noEmoji(t.title),
    emoji: leadEmoji(t.title) || "🛠",
    blurb: short(t.desc, 190),
    url: `${SITE_URL}${t.href}`,
    image: (TOOL_CARDS as Record<string, string>)[t.href] ? `${SITE_URL}${(TOOL_CARDS as Record<string, string>)[t.href]}` : undefined,
    cta: "🚀 جرّب الأداة الآن",
    tags: ["#أدوات_مجانية", "#شام_AI"],
    repeatDays: 7,
  }));
  const bots: PoolItem[] = BOT_LANDINGS.filter((b) => !EXCLUDED_PUBLIC_BOT_SLUGS.has(b.slug)).map((b) => ({
    kind: "bot",
    id: `bot:${b.slug}`,
    title: noEmoji(b.name),
    emoji: leadEmoji(b.name) || "🤖",
    blurb: short(b.summary, 190),
    url: `${SITE_URL}/bot/${b.slug}`,
    cta: "ℹ️ تفاصيل البوت",
    target: { url: b.href, label: "🤖 افتح البوت" },
    tags: ["#بوتات_تليجرام", "#شام_AI"],
    repeatDays: 7,
  }));
  const news: PoolItem[] = NEWS_ITEMS.map((n) => ({
    kind: "news",
    id: `news:${n.slug}`,
    title: noEmoji(n.title),
    emoji: leadEmoji(n.title) || "📰",
    blurb: short(n.description, 220),
    url: `${SITE_URL}/news/${n.slug}`,
    cta: "📰 اقرأ التفاصيل",
    tags: ["#أخبار", "#شام_AI"],
    repeatDays: 3650,
  }));
  const events: PoolItem[] = [...EVENT_ITEMS, ...EVENT_EXTRAS].map((e) => ({
    kind: "event",
    id: `event:${e.slug}`,
    title: noEmoji(e.title),
    emoji: leadEmoji(e.title) || "📅",
    blurb: short(e.blurb || e.description, 220),
    url: `${SITE_URL}/events/${e.slug}`,
    cta: "📅 تفاصيل المناسبة",
    tags: ["#مناسبات", "#شام_AI"],
    repeatDays: 3650,
  }));
  const articles: PoolItem[] = ARTICLE_ITEMS.map((a) => ({
    kind: "article",
    id: `article:${a.slug}`,
    title: noEmoji(a.title),
    emoji: leadEmoji(a.title) || "📖",
    blurb: short(a.description, 220),
    url: `${SITE_URL}/articles/${a.slug}`,
    cta: "📖 اقرأ المقال",
    tags: ["#مقالات", "#شام_AI"],
    repeatDays: 3650,
  }));
  const ZNB_CONTRACT = "EQDai9iDv4fDlQHUDxx59QUZMGvTm9uzUL867c_Lxi4cDuCN";
  const coinPosts: PoolItem[] = [
    {
      kind: "coin", id: "coin:intro", title: "زنوبيا (ZNB): عملة تحمل اسم ملكة تدمر", emoji: "👑",
      en: "Zenobia (ZNB) on TON · Not financial advice; crypto is risky.",
      blurb: "عملة مجتمعية على شبكة TON مستوحاة من زنوبيا ملكة تدمر وقوافل طريق الحرير. ليست نصيحة مالية، والعملات الرقمية محفوفة بالمخاطر.",
      url: `${SITE_URL}/zenobia/hall.html`, cta: "🏆 لوحة القافلة", target: { url: ZENOBIA_BUY, label: "🛒 شراء ZNB" },
      tags: ["#زنوبيا", "#ZNB", "#TON"], repeatDays: 2,
    },
    {
      kind: "coin", id: "coin:how-to-buy", title: "كيف تشتري ZNB في ثلاث خطوات", emoji: "🧭",
      en: "How to buy ZNB · Check the contract first.",
      blurb: `1️⃣ افتح صفحة العملة على Blum من الزر\n2️⃣ اربط محفظتك واختر المبلغ\n3️⃣ أكّد العملية\n\nتحقق من عنوان العقد قبل الشراء:\n<code>${ZNB_CONTRACT}</code>\nلا تستخدم إلا ما تتحمل خسارته.`,
      url: ZENOBIA_CHANNEL, cta: "📢 قناة زنوبيا", target: { url: ZENOBIA_BUY, label: "🛒 افتح ZNB على Blum" },
      tags: ["#ZNB", "#TON", "#Blum"], repeatDays: 3,
    },
    {
      kind: "coin", id: "coin:palmyra", title: "تدمر: واحة على طريق الحرير", emoji: "🏛",
      en: "Palmyra · An oasis on the Silk Road",
      blurb: "كانت تدمر واحة في قلب الصحراء السورية ومحطة كبرى على طريق الحرير، تلتقي فيها القوافل بين الشرق والغرب. وعملة ZNB تحمل اسمها اليوم.",
      url: ZENOBIA_CHANNEL, cta: "📢 المزيد في القناة", target: { url: ZENOBIA_BUY, label: "🛒 شراء ZNB" },
      tags: ["#تدمر", "#طريق_الحرير", "#ZNB"], repeatDays: 5,
    },
    {
      kind: "coin", id: "coin:zenobia", title: "زنوبيا: الملكة التي تحدّت روما", emoji: "👑",
      en: "Zenobia · Queen of Palmyra (267–272 CE)",
      blurb: "حكمت زنوبيا تدمر نحو 267 إلى 272م وصيّةً على ابنها بعد وفاة زوجها أذينة، وامتد نفوذها إلى مصر وأجزاء من الأناضول، حتى هزمها الإمبراطور أورليان عام 272م.",
      url: ZENOBIA_CHANNEL, cta: "📢 قصتها في القناة", target: { url: ZENOBIA_BUY, label: "🛒 شراء ZNB" },
      tags: ["#زنوبيا", "#تدمر", "#ZNB"], repeatDays: 6,
    },
    {
      kind: "coin", id: "coin:quote", title: "من أقوال زنوبيا", emoji: "📜",
      en: "“A fine thing is a fetter on the wrist of a free, noble person.” — Zenobia",
      blurb: "«نِعْمَ مَا قَيْدٌ فِي مِعْصَمِ حُرٍّ أَبِيٍّ، وَبِئْسَ مَا تَاجٌ عَلَى رَأْسِ خَانِعٍ ذَلِيلٍ»",
      url: ZENOBIA_CHANNEL, cta: "📢 قناة زنوبيا", target: { url: ZENOBIA_BUY, label: "🛒 شراء ZNB" },
      tags: ["#زنوبيا", "#ZNB"], repeatDays: 8,
    },
    {
      kind: "coin", id: "coin:board", title: "لوحة القافلة: من احتفظ أطول؟", emoji: "🏆",
      en: "Caravan Board · Rankings only, no reward.",
      blurb: "تعرض لوحة القافلة من احتفظ بعملة ZNB أطول مدة. اربط محفظتك وشاهد مكانك في القافلة. ترتيب فقط بلا مكافأة.",
      url: `${SITE_URL}/zenobia/hall.html`, cta: "🏆 افتح اللوحة", target: { url: ZENOBIA_BUY, label: "🛒 شراء ZNB" },
      tags: ["#ZNB", "#TON"], repeatDays: 7,
    },
  ];
  const projects: PoolItem[] = [
    {
      kind: "project", id: "project:site-home", title: "كل ما تحتاجه في موقع واحد", emoji: "✨",
      en: "Sham AI · Free Arabic tools, news and bots",
      blurb: "أدوات مجانية بالعربية، وأخبار ومقالات ومناسبات، وبوتات تليجرام جاهزة للاستخدام. ابدأ من الصفحة الرئيسية.",
      url: SITE_URL, cta: "🏠 افتح الموقع", tags: ["#شام_AI", "#أدوات"], repeatDays: 5,
    },
    {
      kind: "project", id: "project:free-tools", title: "أكثر من 30 أداة مجانية بلا تسجيل", emoji: "🧰",
      en: "30+ free tools · No sign-up",
      blurb: "حاسبات ومولّدات ومساعد كتابة وضغط صور وغيرها، تعمل كلها داخل المتصفح مباشرة ومن الهاتف.",
      url: `${SITE_URL}/#free-tools`, cta: "🛠️ افتح الأدوات", tags: ["#أدوات_مجانية", "#شام_AI"], repeatDays: 4,
    },
    {
      kind: "project", id: "project:zenobia-passport", title: "جواز مرور طريق الحرير", emoji: "🪪",
      en: "Silk Road Passport · 2,500 only, a keepsake",
      blurb: "جواز محدود بـ2,500 نسخة لحاملي ZNB، يكبر بعمره من طفلة إلى ملكة ثم محاربة. يُقفل 30 يوماً ثم يُتداول بحرية. للاقتناء فقط وبلا أي وعد.",
      url: `${SITE_URL}/zenobia/silk.html`, cta: "🪪 احصل على جوازك", target: { url: ZENOBIA_BOT, label: "🤖 بوت زنوبيا" },
      tags: ["#زنوبيا", "#NFT", "#TON"], repeatDays: 4,
    },
    {
      kind: "project", id: "project:zenobia-channel", title: "قناة زنوبيا", emoji: "📢",
      en: "Zenobia's story, the coin and the passport",
      blurb: "تاريخ ملكة تدمر، وأخبار العملة والجواز أولاً بأول، في قناة واحدة.",
      url: ZENOBIA_CHANNEL, cta: "📢 انضم إلى القناة", target: { url: ZENOBIA_BOT, label: "🤖 بوت زنوبيا" },
      tags: ["#زنوبيا", "#تدمر"], repeatDays: 6,
    },
    {
      kind: "project", id: "project:athar-days", title: "أثر: ليومك رمز لا يتكرر", emoji: "🕰",
      en: "Athar · One token for every day of the calendar",
      blurb: "لكل يوم في التقويم رمز واحد فقط: يوم ميلادك، يوم زواجك، أو يوم لا تنساه. صورته حيّة تكبر معك، ويمكنك وضع صورتك عليه وإهداؤه. للذكرى والاقتناء فقط.",
      url: ATHAR_BOT, cta: "🕰 افتح أثر", tags: ["#أثر", "#TON"], repeatDays: 3,
    },
    {
      kind: "project", id: "project:athar-today", title: "رمز اليوم في أثر", emoji: "📅",
      en: "Athar · Today's date token",
      blurb: "كل يوم تاريخ جديد قد يصير رمزك. افتح أثر وشاهد رمز اليوم، واحجزه إن كان متاحاً. للذكرى والاقتناء فقط.",
      url: ATHAR_BOT, cta: "📅 رمز اليوم", tags: ["#أثر", "#TON"], repeatDays: 5,
    },
    {
      kind: "project", id: "project:literium", title: "ليتيريوم: حيث تلتقي الكلمة بالقرّاء", emoji: "📚",
      en: "Literium · An Arabic home for reading and writing",
      blurb: "منصة عربية للأدب والمقالات: اقرأ نصوصاً وأفكاراً جديدة كل يوم، وانشر مقالاتك وخواطرك القصيرة، وتابع كتّابك المفضلين.",
      url: LITERIUM, cta: "📚 افتح ليتيريوم", tags: ["#ليتيريوم", "#أدب"], repeatDays: 6,
    },
    {
      kind: "project", id: "project:literium-write", title: "عندك نص يستحق أن يُقرأ؟", emoji: "✍️",
      en: "Literium · Write, publish and be read",
      blurb: "افتح حساباً في ليتيريوم وانشر مقالك أو خاطرتك، وتواصل مع قرّاء يحبون الكلمة العربية.",
      url: LITERIUM, cta: "✍️ ابدأ الكتابة", tags: ["#ليتيريوم", "#كتابة"], repeatDays: 9,
    },
    {
      kind: "project", id: "project:literium-app", title: "ليتيريوم على هاتفك", emoji: "📲",
      en: "Literium for Android",
      blurb: "المقالات والتغريدات والرسائل في تطبيق واحد خفيف. حمّل التطبيق من الزر.",
      url: LITERIUM_APK, cta: "📲 حمّل التطبيق", tags: ["#ليتيريوم", "#أندرويد"], repeatDays: 12,
    },
  ];
  return { tool: tools, bot: bots, news, event: events, article: articles, project: [...projects, ...platformPosts(flags)], coin: coinPosts };
}

// Wider rotation: more tools, bots and projects so the channel covers the whole site.
export const ROTATION: PoolKind[] = [
  "tool", "coin", "bot", "project", "tool", "news",
  "coin", "tool", "bot", "project", "event", "tool",
  "coin", "bot", "article", "project", "tool", "coin",
];

export const HEADERS: Record<PoolKind, string> = {
  tool: "🛠 أداة مجانية",
  bot: "🤖 بوت تليجرام",
  news: "📰 خبر",
  event: "📅 مناسبة",
  article: "📖 مقال",
  project: "✨ من مشاريعنا",
  coin: "🏛 عملة زنوبيا",
};

/** The English line that opens each post (the public channel is English-first): short, specific to the kind, never "Sham AI update". */
export const EN_KICKER: Record<PoolKind, string> = {
  tool: "Free tool · Sham AI",
  bot: "Telegram bot · Sham AI",
  news: "News · Sham AI",
  event: "Dates · Sham AI",
  article: "Guide · Sham AI",
  project: "Sham AI projects",
  coin: "Zenobia (ZNB) · TON",
};

/** One short line on what the reader gets, per kind (true for every item of that kind). */
const PERKS: Partial<Record<PoolKind, string>> = {
  tool: "✅ مجانية بالكامل · تعمل من المتصفح مباشرة",
  bot: "✅ مجاني ويعمل داخل تيليجرام مباشرة",
};

/** The call to action under the text, pointing at the button. */
const NUDGE: Record<PoolKind, string> = {
  tool: "👇 جرّبها الآن من الزر",
  bot: "👇 افتح البوت من الزر",
  news: "👇 التفاصيل من الزر",
  event: "👇 التفاصيل من الزر",
  article: "👇 اقرأ المقال كاملاً من الزر",
  project: "👇 من الزر بالأسفل",
  coin: "👇 من الزر بالأسفل",
};

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
// Fixed wording may carry its own <code> tag (the coin contract); everything else is escaped.
const escKeepCode = (s: string) => esc(s).replace(/&lt;(\/?)code&gt;/g, "<$1code>");

/**
 * A clean channel post: one specific English line, a bold headline, the Arabic text, one perk line, a nudge to the button, tags.
 * The link lives in the button and the large preview above the text, so no raw URL is printed.
 * Three layouts rotate so the channel does not look copy-pasted.
 */
export function formatPost(item: PoolItem, variant: number): string {
  const en = esc(item.en || EN_KICKER[item.kind]);
  const head = `${item.emoji ? item.emoji + " " : ""}${esc(item.title)}`;
  const b = escKeepCode(item.blurb);
  const tags = item.tags.join(" ");
  const perk = PERKS[item.kind];
  const nudge = NUDGE[item.kind];
  switch (variant % 3) {
    case 0:
      return ensureEnglishFirst(`<i>${en}</i>\n\n<b>${head}</b>\n\n${b}${perk ? `\n\n${perk}` : ""}\n\n${nudge}\n${tags}`);
    case 1:
      return ensureEnglishFirst(`<i>${en}</i>\n\n<b>${head}</b>\n${b}\n\n${nudge}\n\n${tags}`);
    default:
      return ensureEnglishFirst(`<i>${en}</i>\n\n<b>${head}</b>\n\n<blockquote>${b}</blockquote>${perk ? `\n${perk}` : ""}\n\n${nudge}\n${tags}`);
  }
}
