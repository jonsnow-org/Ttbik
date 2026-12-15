/** Pure catalog, prices and license-state rules (no database, safe to import from the browser). Used by src/lib/templateSales.ts and /bots. */
export type Tier = "basic" | "pro";
export type PlanKey = "month" | "quarter" | "year" | "lifetime";
export const PLAN_DAYS: Record<PlanKey, number | null> = { month: 30, quarter: 90, year: 365, lifetime: null };
export const PLAN_LABEL: Record<PlanKey, string> = { month: "شهر", quarter: "3 أشهر", year: "سنة", lifetime: "بلا انتهاء" };
export const PRICES: Record<Tier, Partial<Record<PlanKey, number>>> = {
  basic: { month: 4, quarter: 10, year: 30 },
  pro: { month: 9, quarter: 24, year: 79, lifetime: 99 },
};
export const MAX_PRICE_USD = 99;
export const GRACE_DAYS = 3;
export const TPL_STARS_PREFIX = "TPLBUY:";
export const TPL_USDT_PREFIX = "tplbuy:";
export const TPL_ORDER_PREFIX = "TPL-";

export type CatalogItem = { template: string; title: string; blurb: string; tier: Tier };
export const CATALOG: CatalogItem[] = [
  { template: "MARRIAGE_BOT", title: "💍 بوت تعارف وزواج", blurb: "ملفات، بحث، مراسلة، توثيق، تطبيق مصغر", tier: "pro" },
  { template: "JOBS_BOT", title: "💼 بوت وظائف ومتجر", blurb: "وظائف وخدمات ومتجر مع ضمان وعروض", tier: "pro" },
  { template: "FAQ_BOT", title: "🧠 بوت معرفة يجيب من وثائقك", blurb: "تعلّمه نصوصك ويجيب أعضاءك بالذكاء الاصطناعي", tier: "pro" },
  { template: "HUB_APP_BOT", title: "🧱 صانع تطبيقات", blurb: "يحوّل فكرة إلى تطبيق ويب", tier: "pro" },
  { template: "HUB_REPURPOSE_BOT", title: "♻️ إعادة صياغة المحتوى", blurb: "يحوّل نصًا إلى منشورات متعددة", tier: "pro" },
  { template: "QUIZ_BOT", title: "❓ بوت مسابقات", blurb: "أسئلة ونقاط ولوحة متصدرين", tier: "basic" },
  { template: "STREAK_BOT", title: "🔥 بوت عادات وسلاسل", blurb: "تتبّع عادات يومية وتحفيز", tier: "basic" },
  { template: "PRAYER_BOT", title: "🕌 بوت مواقيت وأذكار", blurb: "مواقيت الصلاة وأذكار", tier: "basic" },
  { template: "CAPSULE_BOT", title: "⏳ كبسولة الزمن", blurb: "رسائل تصل إليك لاحقًا", tier: "basic" },
  { template: "CONFESSION_BOT", title: "🤫 بوت اعترافات", blurb: "نشر مجهول بإشراف", tier: "basic" },
  { template: "NAME_COMPAT_BOT", title: "💞 توافق الأسماء", blurb: "ترفيه وجذب أعضاء", tier: "basic" },
  { template: "HUB_LEGAL_BOT", title: "⚖️ صانع صيغ قانونية", blurb: "نماذج وعقود أولية", tier: "basic" },
  { template: "HUB_MIND_BOT", title: "🧘 بوت دعم نفسي خفيف", blurb: "تمارين ومزاج وتتبّع", tier: "basic" },
  { template: "HUB_DIALECT_BOT", title: "🗣 تحويل اللهجات", blurb: "بين الفصحى واللهجات", tier: "basic" },
  { template: "HUB_POINTS_BOT", title: "🏅 نقاط وجوائز", blurb: "نظام نقاط للمجتمعات", tier: "basic" },
];
const BY_TEMPLATE = new Map(CATALOG.map((c) => [c.template, c]));
export const catalogItem = (t: string) => BY_TEMPLATE.get(t) || null;
export const isSellable = (t: string) => BY_TEMPLATE.has(t);

/** Price in USD of a plan for a template (null when that plan is not offered for its tier). */
export function planPrice(template: string, plan: string): number | null {
  const c = catalogItem(template);
  if (!c || !(plan in PLAN_DAYS)) return null;
  const p = PRICES[c.tier][plan as PlanKey];
  return typeof p === "number" ? p : null;
}
export function plansFor(template: string): { plan: PlanKey; usd: number }[] {
  const c = catalogItem(template);
  if (!c) return [];
  return (Object.keys(PRICES[c.tier]) as PlanKey[]).map((plan) => ({ plan, usd: PRICES[c.tier][plan]! }));
}
/** New end date: a renewal starts from the later of now and the current end; lifetime has no end (null). */
export function nextExpiry(plan: PlanKey, now: Date, currentEnd: Date | null): Date | null {
  const d = PLAN_DAYS[plan];
  if (d === null) return null;
  const from = currentEnd && currentEnd.getTime() > now.getTime() ? currentEnd : now;
  return new Date(from.getTime() + d * 86400000);
}
export type LicenseState = "none" | "active" | "grace" | "expired";
export function licenseState(row: { expires_at: Date | null } | null | undefined, now = new Date()): LicenseState {
  if (!row) return "none";
  if (!row.expires_at) return "active";
  const t = row.expires_at.getTime();
  if (t > now.getTime()) return "active";
  return now.getTime() - t <= GRACE_DAYS * 86400000 ? "grace" : "expired";
}
export function catalogText(): string {
  return ["🧩 قوالب البوتات الجاهزة — بوت باسمك يعمل فورًا:", "", "• أساسي: " + plansLine("basic"), "• احترافي: " + plansLine("pro"), "", "اختر القالب:"].join("\n");
}
function plansLine(t: Tier): string {
  return (Object.keys(PRICES[t]) as PlanKey[]).map((p) => `${PLAN_LABEL[p]} ${PRICES[t][p]}$`).join(" · ");
}

