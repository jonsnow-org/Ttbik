/**
 * Live content for empty screens (owner's order 2026-12-17): the Mini Apps and sites must never look abandoned, and must never lie.
 * Three honest kinds of item, decided here in the backend (the Mini App only renders them):
 *  - "house": the owner's OWN real things — the Sham AI free tools, the sponsor / advertise / coffee pages, the live bots and Mini Apps,
 *    and the real public channels. They are clearly labelled «من شام AI». Sham Pro, Qalam, Sham 1 and Nova are excluded by the owner.
 *  - "external": real public job postings from free feeds that allow reuse (Remotive, Arbeitnow), each with its source and original link.
 *  - "educational": example items that show how a section looks. Every one carries the visible badge «محتوى تعليمي» / "Educational content",
 *    uses generic sample names marked as samples, can never be bought, ordered or applied to, and is never counted in any stat.
 * Nothing here creates a user, a listing, a sale, a review or a counter. Tests: src/lib/__tests__/liveContentShowcase.test.ts.
 */
import { FREE_TOOLS } from "@/lib/freeTools";
import { LIVE_BOTS } from "@/lib/liveBots";
import { publicSiteUrl } from "@/lib/siteUrl";

export type Lang = "ar" | "en";
export type ShowKind = "house" | "external" | "educational";
export type ShowItem = {
  id: string;
  kind: ShowKind;
  icon: string;
  title: string;
  sub: string;
  /** Badge shown on the card. Educational items always get «محتوى تعليمي» / "Educational content". */
  badge: string;
  /** Real link (house / external). Educational items never have one. */
  url?: string;
  /** "from Remotive" etc. for external items. */
  source?: string;
  at?: string;
};

export const EDU_BADGE: Record<Lang, string> = { ar: "محتوى تعليمي", en: "Educational content" };
export const HOUSE_BADGE: Record<Lang, string> = { ar: "مميز · من شام AI", en: "Featured · from Sham AI" };
const L = (lang: Lang, ar: string, en: string) => (lang === "en" ? en : ar);
const base = () => publicSiteUrl().replace(/\/$/, "");

/** The owner's real public channels (from the repo config: TELEGRAM_CHANNEL_ID and the coins channel). */
export const OWNER_CHANNELS: { username: string; ar: string; en: string }[] = [
  { username: (process.env.TELEGRAM_CHANNEL_ID || "@ttbik5").replace(/^@/, ""), ar: "قناة شام AI: أدوات مجانية وأخبار وبوتات بالعربية", en: "Sham AI channel: free tools, news and bots in Arabic" },
  { username: (process.env.TELEGRAM_COINS_CHANNEL_ID || "@Zenobiaton").replace(/^@/, ""), ar: "قناة زنوبيا: تاريخ تدمر ولعبة شفافة على TON", en: "Zenobia channel: Palmyra history and a transparent game on TON" },
].filter((c) => /^[A-Za-z][A-Za-z0-9_]{3,31}$/.test(c.username));

/** Where an advertiser goes: the existing sponsor flow (USDT TRC20 first), and the full packages page. */
export function advertiseLinks(lang: Lang) {
  const q = lang === "en" ? "?lang=en" : "";
  return { sponsor: base() + "/sponsor" + q, advertise: base() + (lang === "en" ? "/en/advertise" : "/advertise"), coffee: base() + "/coffee" + q };
}

const house = (id: string, icon: string, title: string, sub: string, url: string, lang: Lang): ShowItem => ({ id: "house:" + id, kind: "house", icon, title, sub, url, badge: HOUSE_BADGE[lang] });

/** Real house ads for the owner's own products, rotated by the hour so the slots stay fresh. No reward is ever paid for them. */
export function houseAds(lang: Lang, limit = 6): ShowItem[] {
  const a = advertiseLinks(lang);
  const fixed: ShowItem[] = [
    house("advertise", "📣", L(lang, "أعلن هنا: إعلانك أمام جمهور حقيقي", "Advertise here: reach real people"), L(lang, "رعاية أداة من $15، بنر في الموقع، أو حملة «شاهد واربح». الدفع بـ USDT (TRC20) أولاً.", "Sponsor a tool from $15, a site banner, or a watch & earn campaign. Pay with USDT (TRC20) first."), a.sponsor, lang),
    house("coffee", "☕", L(lang, "ادعم أدوات شام AI المجانية", "Support the free Sham AI tools"), L(lang, "قهوة بـ USDT تُبقي الأدوات مجانية للجميع.", "A USDT coffee keeps the tools free for everyone."), a.coffee, lang),
  ];
  const bots = LIVE_BOTS.filter((b) => !/test/i.test(b.href)).map((b) => house("bot:" + b.href, "🤖", b.title, b.desc, b.href, lang));
  const tools = FREE_TOOLS.map((t) => house("tool:" + t.href, "🧰", String(t.title), String(t.desc || ""), base() + t.href, lang));
  const rot = [...bots, ...tools];
  const start = rot.length ? Math.floor(Date.now() / 3600_000) % rot.length : 0;
  const rotated = [...rot.slice(start), ...rot.slice(0, start)];
  return [...fixed, ...rotated].slice(0, Math.max(1, limit));
}

/** Real services the owner's own projects offer — shown in the work section beside job postings. */
export function houseServices(lang: Lang): ShowItem[] {
  const a = advertiseLinks(lang);
  return [
    house("svc:sponsor", "🧰", L(lang, "رعاية أداة مجانية من شام AI", "Sponsor a free Sham AI tool"), L(lang, "سطر «برعاية…» أعلى أداة يستخدمها الناس يومياً، من $15.", "A «sponsored by» line above a tool people use daily, from $15."), a.sponsor, lang),
    house("svc:channels", "📢", L(lang, "إعلان في قنوات تيليجرام بضمان الدفع", "Telegram channel ads with escrow"), L(lang, "بورصة القنوات: أرقام مشاهدة مفحوصة، والمبلغ محفوظ حتى يُنشر إعلانك.", "Channel exchange: audited views, money held until your ad is posted."), base() + "/channels", lang),
    house("svc:audit", "🔎", L(lang, "فحص مجاني لأي قناة تيليجرام", "Free audit of any Telegram channel"), L(lang, "المشتركون والمشاهدات ونسبة الوصول قبل أن تدفع.", "Subscribers, views and reach before you pay."), base() + "/channel-audit", lang),
    house("svc:banner", "🖼", L(lang, "بنر في كل صفحات الموقع", "A banner on every site page"), L(lang, "7 أيام $15 · 15 يوماً $25 · 30 يوماً $40.", "7 days $15 · 15 days $25 · 30 days $40."), a.advertise, lang),
  ];
}

/** House products for the store screen: real things from the owner's projects, each linking to its own page (never bought in-app). */
export function houseProducts(lang: Lang): ShowItem[] {
  return [...houseServices(lang).slice(0, 2), ...houseAds(lang, 6).filter((x) => x.id.startsWith("house:bot:") || x.id.startsWith("house:tool:")).slice(0, 4)];
}

const edu = (id: string, icon: string, title: string, sub: string, lang: Lang): ShowItem => ({ id: "edu:" + id, kind: "educational", icon, title, sub, badge: EDU_BADGE[lang] });

/** Example items that show how each section works. Never purchasable/applyable, generic sample names, never counted. */
export function educationalItems(section: "jobs" | "store" | "wanted" | "shops" | "channels" | "ads", lang: Lang): ShowItem[] {
  const S = L(lang, "مثال توضيحي", "Sample");
  switch (section) {
    case "jobs": return [
      edu("job1", "💼", L(lang, "مثال: محاسب بدوام كامل", "Sample: full-time accountant"), L(lang, S + " · 📍 المدينة · 👥 1 — هكذا تظهر وظيفتك بعد النشر.", S + " · 📍 City · 👥 1 — this is how your job looks once posted."), lang),
      edu("job2", "💼", L(lang, "مثال: مصمم جرافيك عن بُعد", "Sample: remote graphic designer"), L(lang, S + " · عن بُعد · 👥 2 — اكتب المهام والراتب بوضوح.", S + " · Remote · 👥 2 — state tasks and pay clearly."), lang),
    ];
    case "store": return [
      edu("item1", "📦", L(lang, "مثال: هاتف مستعمل بحالة ممتازة", "Sample: used phone, excellent condition"), L(lang, "«بائع نموذجي (مثال)» · صورة واضحة وسعر وحالة المنتج.", "«Sample seller» · a clear photo, price and condition."), lang),
      edu("item2", "📦", L(lang, "مثال: طاولة خشبية مصنوعة يدوياً", "Sample: handmade wooden table"), L(lang, "«بائع نموذجي (مثال)» · اذكر المقاسات ومكان الاستلام.", "«Sample seller» · give sizes and pickup place."), lang),
    ];
    case "wanted": return [
      edu("want1", "🛍", L(lang, "مثال: أبحث عن لابتوب للدراسة", "Sample: looking for a study laptop"), L(lang, "«مشترٍ نموذجي (مثال)» · حدد الميزانية والمواصفات لتصلك العروض.", "«Sample buyer» · set a budget and specs to get offers."), lang),
    ];
    case "shops": return [
      edu("shop1", "🏪", L(lang, "مثال: متجر مستلزمات منزلية", "Sample: home goods shop"), L(lang, "«متجر نموذجي (مثال)» · يظهر متجرك هنا تلقائياً بعد أول منتج.", "«Sample shop» · your shop appears here after its first product."), lang),
    ];
    case "channels": return [
      edu("ch1", "📣", L(lang, "مثال: قناة أخبار تقنية", "Sample: tech news channel"), L(lang, "«قناة نموذجية (مثال)» · سعر المنشور وأرقام مشاهدة مفحوصة تظهر هنا.", "«Sample channel» · post price and audited views appear here."), lang),
    ];
    case "ads": return [
      edu("ad1", "📢", L(lang, "مثال: حملة لقناة طبخ", "Sample: a cooking channel campaign"), L(lang, "«معلن نموذجي (مثال)» · ميزانية ومكافأة لكل مشاهدة، وتتوقف تلقائياً عند نفاد الرصيد.", "«Sample advertiser» · budget and reward per view, stops when the balance runs out."), lang),
    ];
  }
}

// ---------------------------------------------------------------------------------------------------------------------------
// Real external job postings (optional, cheap, clearly sourced). Both feeds are free and public and ask only for a link back.
// Cached 6 h in Next's shared data cache plus a per-instance memo; never fetched on a timer.
// ---------------------------------------------------------------------------------------------------------------------------
const JOBS_TTL_S = 6 * 3600;
const MAX_AGE_MS = 30 * 24 * 3600_000;
let memo: { at: number; items: ShowItem[] } | null = null;

const strip = (s: string) => String(s || "").replace(/<[^>]*>/g, " ").replace(/&[a-z#0-9]+;/gi, " ").replace(/\s+/g, " ").trim();
async function getJson(url: string): Promise<any> {
  try {
    const init: RequestInit & { next?: { revalidate: number } } = { headers: { accept: "application/json", "user-agent": "ShamAI-Jobs/1.0 (+" + base() + ")" }, signal: AbortSignal.timeout(6000), next: { revalidate: JOBS_TTL_S } };
    const r = await fetch(url, init);
    return r.ok ? await r.json() : null;
  } catch { return null; }
}

export function normalizeExternalJobs(remotive: any, arbeitnow: any, now = Date.now()): ShowItem[] {
  const out: ShowItem[] = [];
  for (const j of (remotive?.jobs || []) as any[]) {
    if (!j?.url || !j?.title) continue;
    out.push({ id: "remotive:" + j.id, kind: "external", icon: "🌍", title: strip(j.title).slice(0, 120), sub: [strip(j.company_name), strip(j.candidate_required_location) || "Remote"].filter(Boolean).join(" · ").slice(0, 160), url: String(j.url), source: "Remotive", badge: "Remotive", at: j.publication_date ? new Date(j.publication_date).toISOString() : undefined });
  }
  for (const j of (arbeitnow?.data || []) as any[]) {
    if (!j?.url || !j?.title || !j?.remote) continue;
    out.push({ id: "arbeitnow:" + j.slug, kind: "external", icon: "🌍", title: strip(j.title).slice(0, 120), sub: [strip(j.company_name), strip(j.location) || "Remote"].filter(Boolean).join(" · ").slice(0, 160), url: String(j.url), source: "Arbeitnow", badge: "Arbeitnow", at: j.created_at ? new Date(Number(j.created_at) * 1000).toISOString() : undefined });
  }
  const seen = new Set<string>();
  return out
    .filter((x) => !x.at || now - Date.parse(x.at) < MAX_AGE_MS) // expire stale postings
    .filter((x) => { const k = (x.title + "|" + x.sub.split(" · ")[0]).toLowerCase().replace(/[^\p{L}\p{N}|]+/gu, ""); if (seen.has(k)) return false; seen.add(k); return true; })
    .sort((a, b) => Date.parse(b.at || "0") - Date.parse(a.at || "0"));
}

export async function externalJobs(q = "", limit = 20): Promise<ShowItem[]> {
  if (!memo || Date.now() - memo.at > JOBS_TTL_S * 1000) {
    const [remotive, arbeitnow] = await Promise.all([getJson("https://remotive.com/api/remote-jobs?limit=60"), getJson("https://www.arbeitnow.com/api/job-board-api")]);
    const items = normalizeExternalJobs(remotive, arbeitnow);
    if (items.length) memo = { at: Date.now(), items };
    else if (!memo) return [];
  }
  const s = q.trim().toLowerCase();
  const list = s ? memo!.items.filter((x) => (x.title + " " + x.sub).toLowerCase().includes(s)) : memo!.items;
  return list.slice(0, limit);
}
