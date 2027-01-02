// Sham AI's internal ad network (owner's order 2026-12-28): the owner's own sites, bots and Mini Apps promote each other — Athar inside
// the dating app, Palmyra Launch and Zenobia in the ad bot and on the site's pages and tools, each bot showing another bot — beside the
// external Monetag ads, never in their place. External ads keep their own slots (lib/monetagGate.ts, components/MonetagAd.tsx); these
// promos fill the site's own house slots, cards between a Mini App's posts and one link row in a bot's messages.
//
// Rules: links only (no payment, wallet or Athar code is touched; Athar is reached by its public bot), a promo never shows the surface it
// sits in, the coins always carry their "not financial advice" line, and Sham Pro / the models are never promoted or carry promos
// (owner 2026-12-19: no ads in Sham Pro's app or the models). Tests: src/lib/__tests__/houseNetwork.test.ts.
import { publicSiteUrl } from "@/lib/siteUrl";

export type NetLang = "ar" | "en";
export type NetPromo = {
  /** Stable id, also the "self" key a surface passes to leave itself out. */
  id: string;
  icon: string;
  title: string;
  sub: string;
  cta: string;
  /** Absolute link: a t.me bot link or a page of the site. */
  url: string;
  /** Visual tint of the card. */
  tone: "amber" | "violet" | "rose" | "sky" | "emerald" | "slate";
};

type Entry = { id: string; icon: string; url: string; tone: NetPromo["tone"]; ar: [string, string, string]; en?: [string, string, string] };

const site = () => publicSiteUrl().replace(/\/$/, "");

// Wording from each project's own welcome (lib/liveBots.ts, lib/botLanding.ts). Order is the rotation order.
const ENTRIES: Entry[] = [
  { id: "athar", icon: "🕰", url: "https://t.me/AtharDaysBot", tone: "amber",
    ar: ["أثر: رمز لكل يوم في التقويم", "يوم ميلادك أو زواجك أو يوم تحبه، رمز حيّ واحد يمكنك إهداؤه. للذكرى والاقتناء، بلا وعد بربح.", "افتح أثر"],
    en: ["Athar: one token for every day", "Your birthday, your wedding, a day you love: one living token you can gift. A keepsake, no promise of profit.", "Open Athar"] },
  { id: "palmyra", icon: "🪙", url: "https://t.me/PalmyraLaunchBot", tone: "violet",
    ar: ["منصة تدمر لانش", "أطلق عملتك على شبكة TON بلا برمجة، أو تصفّح العملات التي أطلقها غيرك. الرسوم ثابتة وتظهر قبل التأكيد. ليست نصيحة مالية.", "افتح المنصة"],
    en: ["Palmyra Launch", "Launch your own coin on TON with no code, or browse coins others launched. Fixed fees shown before you confirm. Not financial advice.", "Open Palmyra Launch"] },
  { id: "zenobia", icon: "👑", url: "https://t.me/Zenobia_Palmyrabot", tone: "rose",
    ar: ["قافلة زنوبيا (ZNBt)", "عملة زنوبيا وجواز طريق الحرير ولوحة القافلة، مستوحاة من ملكة تدمر. ليست نصيحة مالية، والعملات الرقمية محفوفة بالمخاطر.", "انضم للقافلة"],
    en: ["Zenobia caravan (ZNBt)", "The Zenobia coin, the Silk Road passport and the caravan board. Not financial advice; crypto is risky.", "Join the caravan"] },
  { id: "media", icon: "🎬", url: "https://t.me/ArabicAds_bot", tone: "sky",
    ar: ["بوت تحميل الوسائط", "حمّل الفيديو والصوت والصور من تيك توك ويوتيوب وإنستغرام وغيرها: أرسل الرابط واستلم ملفك.", "جرّب البوت"],
    en: ["Media downloader bot", "Download video, audio and photos from TikTok, YouTube, Instagram and more: send the link, get the file.", "Try the bot"] },
  { id: "match", icon: "💞", url: "https://t.me/Saragptbot", tone: "rose",
    ar: ["بوت التعارف والزواج", "تعارف بنيّة الزواج بخصوصية: الإعجاب المتبادل أولاً ثم التواصل.", "ابدأ التعارف"] },
  { id: "jobs", icon: "💼", url: "https://t.me/Saragptbotbot", tone: "emerald",
    ar: ["بوت فرص العمل والمتجر", "وظائف يومية ومتجر للبيع والشراء في مكان واحد.", "تصفّح الفرص"] },
  { id: "ads", icon: "🚀", url: "https://t.me/Sham_test0_bot", tone: "violet",
    ar: ["بوت الإعلان والمهام", "روّج لقناتك أو مشروعك لجمهور حقيقي داخل تيليجرام، أو نفّذ مهاماً بسيطة يعرضها المعلنون.", "افتح البوت"] },
  { id: "medical", icon: "🩺", url: "https://t.me/Adsbyeadsbot", tone: "sky",
    ar: ["البوت الطبي", "للمرضى والأطباء والصيادلة والعيادات: كل دور بقائمته.", "افتح البوت"] },
  { id: "confession", icon: "🤫", url: "https://t.me/ie3terafatbot", tone: "slate",
    ar: ["بوت الاعترافات المجهولة", "أنشئ صندوق صارحني وشارك رابطك، واقرأ ما يقوله الناس عنك بسرية.", "أنشئ صندوقك"] },
  { id: "streak", icon: "🔥", url: "https://t.me/Slaselbot", tone: "amber",
    ar: ["السلاسل اليومية والختمة", "بطاقة يومية وسلسلة عادات، وختمة قرآن جماعية لمجموعتك.", "ابدأ سلسلتك"] },
  { id: "tools", icon: "🧰", url: "/tools", tone: "emerald",
    ar: ["أدوات شام آي المجانية", "حاسبة الزكاة ومولّد الفواتير والسيرة الذاتية وQR وأكثر من 30 أداة بلا تسجيل.", "افتح الأدوات"],
    en: ["Free Sham AI tools", "Zakat, invoices, CV, QR codes and more: over 30 tools, no sign-up.", "Open the tools"] },
  { id: "channels", icon: "📢", url: "/channels", tone: "amber",
    ar: ["بورصة قنوات تيليجرام", "أعلن في قنوات بأرقام مشاهدة مفحوصة، والمبلغ محفوظ حتى يُنشر إعلانك.", "تصفّح القنوات"] },
];

/** Every promo of the network in a language (English keeps only the entries that have English wording). */
export function networkPromos(lang: NetLang = "ar"): NetPromo[] {
  const base = site();
  return ENTRIES.flatMap((e) => {
    const w = lang === "en" ? e.en : e.ar;
    if (!w) return [];
    const url = e.url.startsWith("/") ? base + (lang === "en" && e.url === "/tools" ? "/en/free-tools" : e.url) : e.url;
    return [{ id: e.id, icon: e.icon, title: w[0], sub: w[1], cta: w[2], url, tone: e.tone }];
  });
}

const COINS = ["palmyra", "zenobia"];
// No coin promo inside these: crypto beside dating, medicine or confessions reads as a scam and gets a bot reported (2027-01-02).
const NO_COINS_INSIDE = ["match", "medical", "confession"];

/**
 * The promo for one slot: leaves out `self` (the surface's own project) and anything in `exclude`, and rotates by `seed` (a slot number,
 * a counter or the hour) so neighbouring slots and repeat visits show different projects. `prefer` puts chosen ids first in the rotation,
 * e.g. Athar inside the dating app (owner's example).
 */
export function pickPromo(opts: { self?: string | string[]; exclude?: string[]; seed?: number; lang?: NetLang; prefer?: string[] } = {}): NetPromo | null {
  const skip = new Set([...(Array.isArray(opts.self) ? opts.self : opts.self ? [opts.self] : []), ...(opts.exclude || [])]);
  const self = Array.isArray(opts.self) ? opts.self : opts.self ? [opts.self] : [];
  if (self.some((id) => NO_COINS_INSIDE.includes(id))) COINS.forEach((id) => skip.add(id));
  // a coin link says which project sent the person (lib/netArrivals.ts)
  const source = /^[a-z]{1,20}$/.test(self[0] || "") ? self[0] : "site";
  const pool = networkPromos(opts.lang || "ar")
    .filter((p) => !skip.has(p.id))
    .map((p) => (COINS.includes(p.id) ? { ...p, url: `${p.url}?start=n_${source}` } : p));
  if (!pool.length) return null;
  const n = Math.abs(Math.floor(opts.seed ?? Math.floor(Date.now() / 3_600_000)));
  const first = opts.prefer?.length ? pool.filter((p) => opts.prefer!.includes(p.id)) : [];
  const rest = pool.filter((p) => !first.includes(p));
  // the preferred projects take every other slot (even seeds); the rest rotate in between
  if (first.length && (!rest.length || n % 2 === 0)) return first[Math.floor(n / 2) % first.length];
  if (first.length) return rest[Math.floor(n / 2) % rest.length];
  return pool[n % pool.length];
}

/** Telegram templates (src/app/api/telegram/[botId]/route.ts) → the network id that is that bot itself. */
export const TEMPLATE_SELF: Record<string, string> = {
  AD_BOT: "ads", MARRIAGE_BOT: "match", JOBS_BOT: "jobs", MEDICAL_BOT: "medical", CONFESSION_BOT: "confession",
  ZENOBIA_BOT: "zenobia", FADAA_BOT: "fadaa", STREAK_BOT: "streak", QUIZ_BOT: "quiz", PRAYER_BOT: "prayer", CAPSULE_BOT: "capsule", NAME_COMPAT_BOT: "namecompat",
};
