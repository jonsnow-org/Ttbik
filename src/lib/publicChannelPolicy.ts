/** Shared public-channel policy. Keep these checks deterministic and fail closed. */
export const EXCLUDED_PUBLIC_BOT_SLUGS = new Set(["ads-and-earn", "medical"]);

const ARABIC_SCRIPT = /[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]/u;
const ARABIC_EARNINGS_PROMISE = /(?:اربح|اكسب)\s+(?:المال|أموال|اموال|دخل|مبلغ)|(?:اربح|اكسب)\s+(?:من|عن طريق|بسبب)\s+(?:(?:مشاهدة|المشاهدة)\s+)?(?:الإعلانات|الاعلانات|النقرات|الضغطات|الفيديوهات|المقاطع)|(?:توزيع|يوزّع|يوزع|توزّع|توزع)\s+(?:الأرباح|الارباح|أرباح|ارباح|ربح)|(?:أرباح|ارباح|عوائد?|دخل)\s*(?:مضمونة|مضمون|ثابتة|ثابت|يومية|يومي|أسبوعية|اسبوعية|أسبوعي|اسبوعي|شهرية|شهري)|(?:ضاعف|مضاعفة)\s+(?:أموالك|اموالك|مالك|المبلغ|المال|الأموال|الاموال|رأس المال|راس المال|الأرباح|الارباح)/iu;
const ENGLISH_EARNINGS_PROMISE = /\b(?:guaranteed|guarantee)\s+(?:profit|profits|earnings?|income|returns?|yield)\b|\b(?:make|earn)\s+(?:easy\s+)?money\b|\bpassive\s+income\b|\b(?:daily|weekly|monthly)\s+(?:profit|profits|returns?|income)\b|\b(?:profits?|earnings?)\s+(?:are|will\s+be|is)\s+(?:paid|distributed|credited|guaranteed)\b|\b(?:distribute|distributes|pay|pays)\s+(?:the\s+)?(?:viewing\s+)?(?:profits?|earnings?)\b|\b(?:earn|earnings?)\s+(?:from|by|through)\s+(?:watching|viewing|videos?|ads?|clicks?|referrals?)\b|\bget\s+paid\s+to\s+(?:watch|view|click)\b|\bpaid\s+per\s+(?:view|click|watch)\b|\bprofit[\s-]shar(?:e|es|ing)\b|\bdouble\s+(?:your\s+)?(?:money|investment|profits?)\b/i;

const EXCLUDED_PRODUCT_TEXT = /(?:ads[-_\s]?and[-_\s]?earn|بوت الإعلانات والمهام|بوت الإعلان والمهام|البوت الطبي|medical bot)/iu;

export function hasArabicScript(text: unknown): boolean {
  return ARABIC_SCRIPT.test(String(text ?? ""));
}

export function isEnglishOnlyPublicText(...parts: unknown[]): boolean {
  return parts.every((part) => !hasArabicScript(part));
}

/**
 * The general channel is Arabic only (the owner, 2026-12-25: «احذفه من الكل», after the English opening lines such as
 * "Science in 60 seconds"). Any English-only line ahead of the first Arabic line (an old kicker, a stored template's header,
 * "Sham AI ✦") is dropped; the rest of the post is kept as written. The coins channel is untouched: it stays English only.
 */
export function ensureArabicOpening(text: string): string {
  const lines = String(text ?? "").trim().split(/\r?\n/);
  let k = 0;
  while (k < lines.length) {
    const visible = lines[k].replace(/<[^>]*>/g, "").trim();
    if (!visible) { k += 1; continue; }
    // a bold line is a post's headline (a product name such as "Palmyra Launch" may be all Latin): it stays
    const headline = /^\s*<b>/i.test(lines[k]);
    if (!headline && !ARABIC_SCRIPT.test(visible) && /[A-Za-z]/.test(visible) && !/https?:\/\//i.test(visible)) { k += 1; continue; }
    break;
  }
  return k < lines.length ? lines.slice(k).join("\n").trim() : String(text ?? "").trim();
}

/** Detect positive claims, not neutral mentions or explicit risk disclaimers. */
export function hasEarningsClaim(text: string): boolean {
  const value = String(text ?? "");
  return ARABIC_EARNINGS_PROMISE.test(value) || ENGLISH_EARNINGS_PROMISE.test(value);
}

export function isExcludedPublicPromoProductText(text: string): boolean {
  return EXCLUDED_PRODUCT_TEXT.test(String(text ?? ""));
}
