/**
 * What the promotion supervisor knows about OUR work: the product catalog (scripts/promo/projects.json),
 * the site's free tools, and the public capabilities of Nova and Sham Pro (never Sham 1).
 * Used by each model's own strategist; the safety checks stay in promoSupervisor.ts.
 */
import catalog from "../../scripts/promo/projects.json";
import { FREE_TOOLS } from "@/lib/freeTools";
import { publicSiteUrl } from "@/lib/siteUrl";
import { LIVE_BOTS } from "@/lib/liveBots";
import type { Project } from "@/lib/promoSupervisor";

export type KnownItem = { id: string; title: string; pitch: string; link: string; kind: string };

const base = (): string => publicSiteUrl().replace(/\/$/, "");
const handleLink = (h: string): string => {
  const s = String(h || "").trim();
  if (!s) return "";
  if (/^https?:\/\//i.test(s)) return s.replace(/\/$/, "");
  if (/^t\.me\//i.test(s)) return `https://${s}`;
  if (/^@[A-Za-z][A-Za-z0-9_]{3,31}$/.test(s)) return `https://t.me/${s.slice(1)}`;
  return "";
};

type Raw = {
  id: string;
  name?: string;
  tagline?: string[];
  points?: string[][];
  shots?: Array<{ url?: string; path?: string }>;
  handle?: string;
  fine?: boolean;
};

function linkOf(p: Raw): string {
  return handleLink(p.handle || "") || String(p.shots?.[0]?.url || "").replace(/\/$/, "") || (p.shots?.[0]?.path ? `${base()}${p.shots[0].path}` : base());
}
function pitchOf(p: Raw): string {
  const tag = String(p.tagline?.[1] || p.tagline?.[0] || "").trim();
  const pts = (p.points || []).map((x) => String(x[1] || x[0] || "").trim()).filter(Boolean).slice(0, 3);
  return [tag, ...pts].filter(Boolean).join(" — ").slice(0, 400);
}

/** Every public product in the promo catalog (Athar included, with its own "not an investment" wording). */
export function catalogItems(): KnownItem[] {
  const list = ((catalog as { projects?: Raw[] }).projects || []) as Raw[];
  return list.map((p) => ({
    id: p.id,
    title: String(p.name || p.id).replace(/\s+/g, " ").trim().slice(0, 80),
    pitch: pitchOf(p),
    link: linkOf(p),
    kind: "catalog",
  })).filter((x) => x.title && x.link.startsWith("http"));
}

/** Negative ids from -100 so they never clash with the owner's registered ids or with toolProjects() (-1..-N). */
export function catalogProjects(): Project[] {
  return catalogItems().map((x, i) => ({ id: -(100 + i), title: x.title, link: x.link, pitch: x.pitch, enabled: true }));
}

/** Nova and Sham Pro only — Sham 1 is never part of this portfolio. */
export function modelBriefs(): KnownItem[] {
  const bot = "https://t.me/NovaAI_sy_bot";
  return [
    {
      id: "nova", kind: "model", title: "نوفا (Nova)", link: bot,
      pitch: "مساعد عملي: يصلح مشاريع GitHub ويبحث ويجدول ويفهم الصور ويصنع الصور والصوت والفيديو، بأدواته واستوديوهاته الخاصة.",
    },
    {
      id: "sham_v2", kind: "model", title: "شام برو (Sham Pro)", link: bot,
      pitch: "شام برو: نموذجه الخاص مع نظام T-LDM وأدواته ووسائطه وحاسوبه الداخلي، مستقل تمامًا عن نوفا، وله استوديوهاته وأدواته الخاصة.",
    },
  ];
}

export function toolItems(): KnownItem[] {
  return FREE_TOOLS.map((t) => ({
    id: `tool:${t.href}`,
    title: String(t.title).replace(/\s+/g, " ").trim().slice(0, 80),
    pitch: String(t.desc || "").slice(0, 300),
    link: `${base()}${t.href}`,
    kind: "tool",
  }));
}

/**
 * Growth items (owner, 2026-12-17: promote the Mini Apps and sites to bring real users and advertisers): the Mini Apps that need
 * activity and the offers for advertisers, each saying WHO it is for so the strategist targets the right groups. Real links only;
 * Sham Pro, Qalam, Sham 1 and Nova are not promoted as products here. Ids from -300 so they never clash with the other lists.
 */
export function growthItems(): KnownItem[] {
  const b = base();
  const bot = (re: RegExp) => (LIVE_BOTS.find((x) => re.test(x.href))?.href || "");
  const list: KnownItem[] = [
    { id: "growth:advertise", kind: "growth", title: "أعلن مع شام AI", link: b + "/advertise", pitch: "لمن: أصحاب المشاريع والمتاجر والقنوات. بنر في كل صفحات الموقع، رعاية أداة مجانية من $15، إعلان في قنوات تيليجرام بضمان، أو حملة «شاهد واربح». الدفع بـ USDT (TRC20) أولاً." },
    { id: "growth:sponsor", kind: "growth", title: "رعاية أداة مجانية", link: b + "/sponsor", pitch: "لمن: العلامات التجارية والمتاجر الصغيرة. سطر «برعاية…» أعلى أداة يستخدمها الناس يومياً، من $15 لأسبوع، الدفع بـ USDT (TRC20)." },
    { id: "growth:channels", kind: "growth", title: "بورصة القنوات", link: b + "/channels", pitch: "لمن: أصحاب قنوات تيليجرام والمعلنون. اعرض قناتك مجاناً واستلم طلبات مدفوعة مسبقاً، أو أعلن في قنوات بأرقام مشاهدة مفحوصة والمبلغ محفوظ حتى النشر." },
    { id: "growth:audit", kind: "growth", title: "فحص قنوات تيليجرام مجاناً", link: b + "/channel-audit", pitch: "لمن: من يشتري إعلاناً في قناة. يعرض المشتركين والمشاهدات ونسبة الوصول قبل الدفع، مجاناً وبلا تسجيل." },
    { id: "growth:jobs", kind: "growth", title: "بوت فرص العمل والمتجر", link: bot(/Saragptbotbot/), pitch: "لمن: الباحثون عن عمل وأصحاب العمل والتجار. وظائف ومهنيون ومتجر بيع وشراء بحجز آمن داخل تيليجرام، مع تطبيق مصغّر." },
    { id: "growth:adsbot", kind: "growth", title: "بوت الإعلان والمهام", link: bot(/Sham_test0_bot/), pitch: "لمن: أصحاب القنوات والمشاريع الذين يريدون جمهوراً حقيقياً، ومن يريد تنفيذ مهام بسيطة. حملات «شاهد واربح» وبورصة القنوات في تطبيق مصغّر." },
    { id: "growth:dating", kind: "growth", title: "بوت التعارف والزواج", link: bot(/Saragptbot$/), pitch: "لمن: الراغبون في الزواج والتعارف الجاد. ملف شخصي وتوافق بخصوصية داخل تيليجرام." },
    { id: "growth:media", kind: "growth", title: "بوت تحميل الوسائط", link: bot(/ArabicAds_bot/), pitch: "لمن: كل من يحفظ فيديوهات وصوراً من مواقع التواصل. أرسل الرابط واستلم الملف." },
  ];
  return list.filter((x) => x.link.startsWith("http"));
}

/** Owner-registered projects first, then catalog + free tools, de-duplicated by normalised link. */
export function mergePortfolio(owner: Project[]): Project[] {
  const seen = new Set<string>();
  const out: Project[] = [];
  const add = (p: Project) => {
    const k = p.link.replace(/\/$/, "").toLowerCase();
    if (!p.enabled || !k || seen.has(k)) return;
    seen.add(k);
    out.push(p);
  };
  for (const p of owner) add(p);
  for (const p of growthItems().map((x, i) => ({ id: -(300 + i), title: x.title, link: x.link, pitch: x.pitch, enabled: true }))) add(p);
  for (const p of catalogProjects()) add(p);
  for (const p of toolItems().map((x, i) => ({ id: -(i + 1), title: x.title, link: x.link, pitch: x.pitch, enabled: true }))) add(p);
  return out;
}

/** A short briefing the strategist reads so it knows the family (models + what we ship), in Arabic. */
export function familyBrief(): string {
  const models = modelBriefs().map((m) => `${m.title}: ${m.pitch}`).join("\n");
  const products = catalogItems().map((p) => `- ${p.title}: ${p.pitch} (${p.link})`).join("\n");
  return [
    "عائلتنا (كل نموذج مستقل، بلا توجيه متقاطع):",
    models,
    "منتجاتنا ومواقعنا وبوتاتنا:",
    products,
    "أولويتنا الآن: جلب مستخدمين حقيقيين للتطبيقات المصغّرة ومعلنين حقيقيين. اختر لكل مجموعة ما يناسب جمهورها (المعلنون وأصحاب القنوات لعروض الإعلان، الباحثون عن عمل لبوت الوظائف، وهكذا):",
    growthItems().map((g) => "- " + g.title + ": " + g.pitch + " (" + g.link + ")").join("\n"),
  ].join("\n");
}
