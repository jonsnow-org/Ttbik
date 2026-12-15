/**
 * Automatic review of paid site banners (owner, 2026-12-15: «اجعل كل شيء آلي»). Until now every paid banner waited for the owner to tap «موافقة وتفعيل».
 * Now, the moment the payment is confirmed (NOWPayments IPN, Stars, on-chain USDT) the banner is checked by rules and then decided by itself:
 *
 *   approve : the banner goes live at once; the owner only gets an FYI with a «إيقاف» button (the old reject button still works afterwards).
 *   reject  : the banner is REJECTED, the payment goes to REFUND_REVIEW, and the reason is stored so the buyer's page shows it.
 *   hold    : a transient problem (the target site did not answer, the banner file is not readable yet): checked again by the cron, and
 *             rejected by itself after 24 h so nothing ever sits waiting for a person.
 *
 * The rules are deliberately plain and public in this file. The owner's switch (coder_flags key `ad_review`):
 *   { "auto": true, "adult": "reject" | "allow" }   — adult defaults to "reject": explicit banners on pages that are opened inside Telegram Mini
 *   Apps put the bots at risk of a Telegram ban. `auto: false` returns to the old manual queue.
 * The pure part (`classifyAd`) has no I/O and is unit-tested; `autoReviewSiteAd` adds the two network checks (target page, banner file).
 */
import { prisma } from "@/lib/prisma";
import { prismaDb } from "@/lib/coderAuth";

export type AdInput = { targetUrl: string; altText: string; bannerUrl: string; kind: string };
export type Verdict = { verdict: "approve" | "reject" | "hold"; reasons: string[]; soft: string[] };
export type ReviewConfig = { auto: boolean; adult: "reject" | "allow" };
export const DEFAULT_REVIEW: ReviewConfig = { auto: true, adult: "reject" };

const ADULT = /(\bporn|\bxxx\b|\bsex(?:y|ual)?\b|\bnude|\bnaked|\bnsfw\b|\bhentai\b|\bescort|\b18\s*\+|\bonlyfans\b)|🔞|سكس|نيك|عاري|عارية|اباحي|إباحي|بورن|شرموط|محارم|مثير(?:ة|ات)?\s+(?:جدا|جداً|للغاية)|ما\s+قدر[تن]ش\s+تمسك/i;
const SCAM = /(seed\s*phrase|recovery\s*phrase|private\s*key|connect\s+(?:your\s+)?wallet\s+to\s+claim|claim\s+(?:your\s+)?(?:airdrop|reward)|double\s+your\s+(?:btc|eth|usdt|crypto)|عبارة\s+الاسترداد|كلمات\s+الاسترجاع|المفتاح\s+الخاص|ضاعف\s+(?:أموالك|اموالك|عملاتك))/i;
const ILLEGAL = /(\bcvv\b|\bfullz\b|\bcarding\b|stolen\s+(?:cards?|accounts?)|fake\s+(?:passport|id\b)|مخدرات\s+للبيع|حشيش\s+للبيع|بطاقات\s+مسروقة|جواز\s+مزور)/i;
const SHORTENER = /^(?:bit\.ly|t\.co|tinyurl\.com|goo\.gl|cutt\.ly|is\.gd|rb\.gy|shorturl\.at|ow\.ly|tiny\.cc)$/i;

/** Pure rules: the URL, the visible text and (when we managed to read it) the target page's text. */
export function classifyAd(ad: AdInput, page: { status: number; text: string } | null | "unreachable", cfg: ReviewConfig = DEFAULT_REVIEW, ownHosts: string[] = []): Verdict {
  const reasons: string[] = [], soft: string[] = [];
  let u: URL | null = null;
  try { u = new URL(String(ad.targetUrl || "").trim()); } catch { /* handled below */ }
  if (!u || !/^https?:$/.test(u.protocol)) reasons.push("رابط الوجهة غير صالح (يجب أن يبدأ بـ http أو https)");
  else {
    const h = u.hostname.toLowerCase();
    if (u.username || u.password) reasons.push("رابط الوجهة يحوي بيانات دخول");
    if (/^\d{1,3}(\.\d{1,3}){3}$/.test(h) || h.includes(":") || h === "localhost" || h.endsWith(".local") || h.endsWith(".internal") || h.endsWith(".onion")) reasons.push("رابط الوجهة عنوان داخلي أو IP مباشر");
    if (ownHosts.some((o) => h === o) && /^\/(admin|api\/admin|api\/cron)/i.test(u.pathname)) reasons.push("رابط الوجهة يشير إلى مسار إداري");
    if (/\.(apk|exe|msi|scr|bat|dmg)$/i.test(u.pathname)) reasons.push("رابط الوجهة تنزيل مباشر لملف تنفيذي");
    if (SHORTENER.test(h)) soft.push("رابط مختصر");
  }
  const own = `${ad.altText || ""}`;
  const pageText = page && page !== "unreachable" ? page.text : "";
  const hay = `${own}\n${decodeURIComponent(safe(ad.targetUrl))}\n${pageText}`;
  if (ADULT.test(hay) && cfg.adult === "reject") reasons.push("محتوى للبالغين غير مسموح");
  if (SCAM.test(hay)) reasons.push("نمط احتيال محتمل (مفاتيح أو عبارات استرداد أو وعود مضاعفة)");
  if (ILLEGAL.test(hay)) reasons.push("محتوى غير قانوني");
  if (page && page !== "unreachable" && (page.status === 404 || page.status === 410)) reasons.push("رابط الوجهة لا يعمل (404)");
  if (reasons.length) return { verdict: "reject", reasons, soft };
  if (page === "unreachable" || (page && page.status >= 500)) return { verdict: "hold", reasons: ["موقع الوجهة لم يستجب الآن"], soft };
  return { verdict: "approve", reasons: [], soft };
}
function safe(s: string): string { try { return decodeURIComponent(String(s || "")); } catch { return String(s || ""); } }

export function parseReviewConfig(raw: string | null | undefined): ReviewConfig {
  let o: any = null; try { o = raw ? JSON.parse(raw) : null; } catch { o = null; }
  return { auto: o?.auto === false ? false : true, adult: o?.adult === "allow" ? "allow" : "reject" };
}
export async function reviewConfig(): Promise<ReviewConfig> {
  try {
    await prismaDb.exec(`CREATE TABLE IF NOT EXISTS coder_flags (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    const r = await prismaDb.query<{ value: string }>(`SELECT value FROM coder_flags WHERE key = $1`, "ad_review");
    return parseReviewConfig(r[0]?.value);
  } catch { return DEFAULT_REVIEW; }
}

async function fetchPage(url: string): Promise<{ status: number; text: string } | "unreachable"> {
  try {
    const r = await fetch(url, { redirect: "follow", signal: AbortSignal.timeout(7000), headers: { "user-agent": "ShamAdReview/1.0 (+https://ttbik.vercel.app)", accept: "text/html,*/*" } });
    const ct = r.headers.get("content-type") || "";
    let text = "";
    if (/text|html|json|xml/i.test(ct)) text = (await r.text()).slice(0, 40_000).replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/gi, " ").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
    return { status: r.status, text };
  } catch { return "unreachable"; }
}
async function bannerOk(ad: AdInput): Promise<boolean> {
  if (ad.kind !== "image" && ad.kind !== "video") return true;
  if (!/^https?:\/\//i.test(ad.bannerUrl || "")) return true;
  try {
    const r = await fetch(ad.bannerUrl, { method: "HEAD", signal: AbortSignal.timeout(6000) });
    if (!r.ok) return false;
    const ct = r.headers.get("content-type") || "";
    return ad.kind === "image" ? /^image\//i.test(ct) : /^video\//i.test(ct) || /octet-stream/i.test(ct);
  } catch { return false; }
}

async function ensureTable() {
  await prismaDb.exec(`CREATE TABLE IF NOT EXISTS ad_reviews (code TEXT PRIMARY KEY, verdict TEXT NOT NULL, reasons TEXT NOT NULL DEFAULT '', soft TEXT NOT NULL DEFAULT '', attempts INT NOT NULL DEFAULT 1, first_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
  await prismaDb.exec(`ALTER TABLE ad_reviews ENABLE ROW LEVEL SECURITY`).catch(() => null);
}
export async function reviewNote(code: string): Promise<{ verdict: string; reasons: string[] } | null> {
  try { await ensureTable(); const r = await prismaDb.query<any>(`SELECT verdict, reasons FROM ad_reviews WHERE code = $1`, code); return r[0] ? { verdict: r[0].verdict, reasons: String(r[0].reasons || "").split(" | ").filter(Boolean) } : null; } catch { return null; }
}

/** Reviews one PAID banner that is waiting (PENDING_APPROVAL) and decides it. Never throws; returns what it did. */
export async function autoReviewSiteAd(code: string): Promise<"approved" | "rejected" | "held" | "manual" | "skipped"> {
  const { activateAd, notifyAdminText } = await import("@/lib/siteAds");
  const ad = await prisma.siteBannerAd.findUnique({ where: { reservationCode: code } }).catch(() => null);
  if (!ad || ad.paymentStatus !== "PAID" || ad.adStatus !== "PENDING_APPROVAL") return "skipped";
  const cfg = await reviewConfig();
  if (!cfg.auto) return "manual";
  const input: AdInput = { targetUrl: ad.targetUrl, altText: ad.altText || "", bannerUrl: ad.bannerUrl, kind: ad.kind };
  const [page, file] = await Promise.all([fetchPage(ad.targetUrl), bannerOk(input)]);
  const host = (() => { try { return new URL(process.env.NEXT_PUBLIC_SITE_URL || process.env.SITE_URL || "https://ttbik.vercel.app").hostname; } catch { return "ttbik.vercel.app"; } })();
  let v = classifyAd(input, page, cfg, [host, "ttbik.vercel.app"]);
  if (v.verdict === "approve" && !file) v = { verdict: "hold", reasons: ["ملف البانر غير قابل للقراءة الآن"], soft: v.soft };
  await ensureTable();
  const prev = await prismaDb.query<any>(`SELECT attempts, first_at FROM ad_reviews WHERE code = $1`, code).catch(() => [] as any[]);
  const heldTooLong = prev[0] && Date.now() - new Date(prev[0].first_at).getTime() > 24 * 3600_000;
  if (v.verdict === "hold" && heldTooLong) v = { verdict: "reject", reasons: [...v.reasons, "لم يُحلّ خلال 24 ساعة"], soft: v.soft };
  await prismaDb.exec(`INSERT INTO ad_reviews (code, verdict, reasons, soft) VALUES ($1,$2,$3,$4) ON CONFLICT (code) DO UPDATE SET verdict = $2, reasons = $3, soft = $4, attempts = ad_reviews.attempts + 1, updated_at = now()`, code, v.verdict, v.reasons.join(" | "), v.soft.join(" | ")).catch(() => null);
  if (v.verdict === "approve") {
    await activateAd(code);
    await notifyAdminText(`✅ فُعّل تلقائياً بعد فحص آلي: ${code}\n${ad.totalPrice}$ / ${ad.durationDays} يوم · ${ad.kind}/${ad.placement}\n${ad.targetUrl}${v.soft.length ? `\nملاحظات: ${v.soft.join("، ")}` : ""}`, code, "stop").catch(() => null);
    return "approved";
  }
  if (v.verdict === "reject") {
    await prisma.siteBannerAd.update({ where: { reservationCode: code }, data: { adStatus: "REJECTED", paymentStatus: "REFUND_REVIEW" } }).catch(() => null);
    await notifyAdminText(`⛔ رُفض تلقائياً: ${code}\n${ad.totalPrice}$ · الدفع الآن بانتظار الاسترداد\nالأسباب: ${v.reasons.join("، ")}\n${ad.targetUrl}`, code, "none").catch(() => null);
    return "rejected";
  }
  return "held";
}

/** Cron step: decides every paid banner still waiting (missed hooks, held ones), a few at a time. */
export async function sweepAdReviews(): Promise<{ approved: number; rejected: number; held: number }> {
  const out = { approved: 0, rejected: 0, held: 0 };
  const waiting = await prisma.siteBannerAd.findMany({ where: { paymentStatus: "PAID", adStatus: "PENDING_APPROVAL" }, orderBy: { createdAt: "asc" }, take: 8, select: { reservationCode: true } }).catch(() => []);
  for (const w of waiting) {
    const r = await autoReviewSiteAd(w.reservationCode).catch(() => "skipped" as const);
    if (r === "approved") out.approved++; else if (r === "rejected") out.rejected++; else if (r === "held") out.held++;
  }
  return out;
}
