/**
 * Deterministic text moderation shared by the bots that used to wait for the owner (job posts, store listings, ads, media posts).
 * Pure: no I/O, unit-tested in src/lib/__tests__/autoApprove.test.ts. A verdict is either ok, or a list of reasons written so the
 * member can fix the post and send it again. The rules are the public ones in src/lib/contentRules.ts plus field/format checks.
 */
import { ADULT, SCAM, ILLEGAL, MONEY_ASK } from "@/lib/contentRules";

export type FieldSpec = {
  label: string;
  value: string | null | undefined;
  required?: boolean;
  min?: number;
  max?: number;
  /** links/handles/phones are allowed in this field (e.g. a contact field) */
  allowContact?: boolean;
};
export type TextVerdict = { ok: boolean; reasons: string[] };
export type TextRuleOptions = { adult?: boolean; moneyAsk?: boolean; maxLinks?: number };

const URL_RE = /(?:https?:\/\/|www\.)[^\s]+|\bt\.me\/[^\s]+/gi;
const PHONE_RE = /(?:\+?\d[\d\s().-]{8,}\d)/;
const HANDLE_RE = /(?:^|\s)@[A-Za-z0-9_]{4,}/;
const SHORTENER_RE = /\b(?:bit\.ly|tinyurl\.com|goo\.gl|cutt\.ly|is\.gd|rb\.gy|shorturl\.at|ow\.ly|tiny\.cc)\//i;
/** typical job/task scams: an upfront fee, "earn $500 a day from home", crypto doubling, deposit-to-start */
export const JOB_SCAM = /(رسوم\s+(?:تسجيل|اشتراك|تأمين)\s+(?:مقدم|مسبق)|ادفع\s+(?:أولا|أولاً|مقدما|مقدماً)|اربح\s+\d+\s*\$?\s*(?:يوميا|يومياً|في\s+اليوم)|ربح\s+يومي\s+مضمون|registration\s+fee|pay\s+(?:a\s+)?(?:fee|deposit)\s+to\s+start|earn\s+\$?\d+\s*(?:\/|per|a)\s*day\s+from\s+home|deposit\s+(?:to|and)\s+(?:start|earn))/i;

/** "aaaaaaa", "!!!!!!!!" or the same word ten times: flood/spam, not content */
function floods(s: string): boolean {
  if (/(.)\1{9,}/u.test(s)) return true;
  const words = s.toLowerCase().split(/\s+/).filter((w) => w.length > 1);
  if (words.length >= 12) {
    const counts = new Map<string, number>();
    for (const w of words) counts.set(w, (counts.get(w) || 0) + 1);
    const top = Math.max(...counts.values());
    if (top / words.length > 0.5) return true;
  }
  return false;
}

export function moderateFields(fields: FieldSpec[], opts: TextRuleOptions = {}): TextVerdict {
  const reasons: string[] = [];
  const { adult = true, moneyAsk = true, maxLinks = 2 } = opts;
  for (const f of fields) {
    const v = String(f.value ?? "").trim();
    if (!v) {
      if (f.required) reasons.push(`الحقل «${f.label}» مطلوب`);
      continue;
    }
    if (f.min && v.length < f.min) reasons.push(`«${f.label}» قصير جداً (${f.min} أحرف على الأقل)`);
    if (f.max && v.length > f.max) reasons.push(`«${f.label}» أطول من المسموح (${f.max} حرفاً كحد أقصى)`);
    if (!f.allowContact && (PHONE_RE.test(v) || HANDLE_RE.test(v))) reasons.push(`وسيلة تواصل داخل «${f.label}» (ضعها في حقل التواصل فقط)`);
    if (floods(v)) reasons.push(`«${f.label}» يحتوي تكراراً مزعجاً`);
  }
  const all = fields.map((f) => String(f.value ?? "")).join("\n");
  const links = all.match(URL_RE) || [];
  if (links.length > maxLinks) reasons.push(`روابط كثيرة (${links.length}). الحد ${maxLinks}`);
  if (SHORTENER_RE.test(all)) reasons.push("رابط مختصر يخفي الوجهة: ضع الرابط الكامل");
  if (adult && ADULT.test(all)) reasons.push("محتوى غير لائق");
  if (SCAM.test(all) || JOB_SCAM.test(all)) reasons.push("نمط احتيال محتمل (رسوم مقدمة أو أرباح مضمونة أو طلب مفاتيح محفظة)");
  if (moneyAsk && MONEY_ASK.test(all)) reasons.push("طلب تحويل مال أو وعد بربح مضمون");
  if (ILLEGAL.test(all)) reasons.push("محتوى غير قانوني");
  return { ok: reasons.length === 0, reasons: Array.from(new Set(reasons)) };
}

/** A stable fingerprint for duplicate detection: case, digits-as-text, punctuation and spacing do not matter. */
export function dupKey(...parts: (string | null | undefined)[]): string {
  const s = parts.map((p) => String(p ?? "")).join(" ")
    .toLowerCase()
    .replace(/[\u064B-\u0652\u0640]/g, "")       // Arabic diacritics and tatweel
    .replace(/[أإآ]/g, "ا").replace(/ى/g, "ي").replace(/ة/g, "ه")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return (h >>> 0).toString(16).padStart(8, "0") + ":" + s.length;
}

/** Ads (watch-and-earn tasks): the target must be a real, public http(s) link or a Telegram/@handle for the platform types. */
export function moderateAdTarget(type: string, target: string): TextVerdict {
  const t = String(target || "").trim();
  const reasons: string[] = [];
  if (!t) return { ok: false, reasons: ["الرابط مطلوب"] };
  if (t.length > 500) reasons.push("الرابط أطول من المسموح");
  if (type === "TELEGRAM") {
    if (!/^(?:@[A-Za-z0-9_]{5,32}|https?:\/\/t\.me\/[A-Za-z0-9_+\/-]{3,})$/i.test(t)) reasons.push("معرّف أو رابط تلجرام غير صالح (مثال: @channel أو https://t.me/channel)");
  } else {
    let u: URL | null = null;
    try { u = new URL(t); } catch { u = null; }
    if (!u || !/^https?:$/.test(u.protocol)) reasons.push("الرابط يجب أن يبدأ بـ https://");
    else {
      if (/^(?:localhost|127\.|10\.|192\.168\.|0\.0\.0\.0)/i.test(u.hostname)) reasons.push("رابط داخلي غير مسموح");
      if (/\.(apk|exe|msi|scr|bat|dmg)$/i.test(u.pathname)) reasons.push("رابط تنزيل مباشر لملف تنفيذي");
      if (SHORTENER_RE.test(t)) reasons.push("رابط مختصر يخفي الوجهة: ضع الرابط الكامل");
    }
  }
  const decoded = (() => { try { return decodeURIComponent(t); } catch { return t; } })();
  if (SCAM.test(decoded)) reasons.push("نمط احتيال محتمل");
  if (ILLEGAL.test(decoded)) reasons.push("محتوى غير قانوني");
  return { ok: reasons.length === 0, reasons };
}
