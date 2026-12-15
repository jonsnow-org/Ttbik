/**
 * Plain, public content rules shared by the automatic reviews (paid banners, dating profiles, remittance listings). No I/O.
 * Owner's order 2026-12-15: nothing waits for a person; a rule decides, the owner can still stop anything afterwards.
 */
export const ADULT = /(\bporn|\bxxx\b|\bsex(?:y|ual)?\b|\bnude|\bnaked|\bnsfw\b|\bhentai\b|\bescort|\b18\s*\+|\bonlyfans\b)|🔞|سكس|نيك|عاري|عارية|اباحي|إباحي|بورن|شرموط|محارم|مثير(?:ة|ات)?\s+(?:جدا|جداً|للغاية)|ما\s+قدر[تن]ش\s+تمسك/i;
export const SCAM = /(seed\s*phrase|recovery\s*phrase|private\s*key|connect\s+(?:your\s+)?wallet\s+to\s+claim|claim\s+(?:your\s+)?(?:airdrop|reward)|double\s+your\s+(?:btc|eth|usdt|crypto)|عبارة\s+الاسترداد|كلمات\s+الاسترجاع|المفتاح\s+الخاص|ضاعف\s+(?:أموالك|اموالك|عملاتك))/i;
export const ILLEGAL = /(\bcvv\b|\bfullz\b|\bcarding\b|stolen\s+(?:cards?|accounts?)|fake\s+(?:passport|id\b)|مخدرات\s+للبيع|حشيش\s+للبيع|بطاقات\s+مسروقة|جواز\s+مزور)/i;
/** Someone asking for money or promising returns: a romance/investment scam signal. */
export const MONEY_ASK = /(western\s*union|moneygram|send\s+(?:me\s+)?money|gift\s*cards?|ارسل(?:ي)?\s+لي\s+(?:مبلغ|فلوس|مال)|حوّ?ل(?:ي)?\s+لي|ربح\s+مضمون|استثمار\s+مضمون|عائد\s+يومي)/i;
/** Contact details typed where they do not belong (phone number, link, @handle). */
export const CONTACT_LEAK = /(?:\+?\d[\d\s().-]{8,}\d)|(?:https?:\/\/|www\.|t\.me\/|wa\.me\/|instagram\.com|facebook\.com)|(?:^|\s)@[A-Za-z0-9_]{4,}/i;
