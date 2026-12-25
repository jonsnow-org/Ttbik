/**
 * Syrian cities shared by the local pages (2026-12-25): «حيّي», the market lira price from user reports, «سوق المدينة» and the
 * public blood board. One list so every page uses the same slugs. Aliases match the free-text governorate/city that users type
 * in the jobs & store bot and the medical bot.
 */
export type SyriaCity = { slug: string; nameAr: string; nameEn: string; lat: number; lng: number; aliases: string[] };

export const SYRIA_CITIES: SyriaCity[] = [
  { slug: "damascus", nameAr: "دمشق", nameEn: "Damascus", lat: 33.5138, lng: 36.2765, aliases: ["دمشق", "الشام", "damascus"] },
  { slug: "rif-dimashq", nameAr: "ريف دمشق", nameEn: "Rif Dimashq", lat: 33.52, lng: 36.45, aliases: ["ريف دمشق", "جرمانا", "صحنايا", "دوما", "داريا", "التل", "قدسيا", "الكسوة", "rif dimashq"] },
  { slug: "aleppo", nameAr: "حلب", nameEn: "Aleppo", lat: 36.2021, lng: 37.1343, aliases: ["حلب", "aleppo"] },
  { slug: "homs", nameAr: "حمص", nameEn: "Homs", lat: 34.7324, lng: 36.7137, aliases: ["حمص", "homs"] },
  { slug: "hama", nameAr: "حماة", nameEn: "Hama", lat: 35.1318, lng: 36.7578, aliases: ["حماه", "حماة", "hama"] },
  { slug: "latakia", nameAr: "اللاذقية", nameEn: "Latakia", lat: 35.5317, lng: 35.7901, aliases: ["اللاذقيه", "اللاذقية", "لاذقية", "جبلة", "latakia"] },
  { slug: "tartus", nameAr: "طرطوس", nameEn: "Tartus", lat: 34.889, lng: 35.8866, aliases: ["طرطوس", "بانياس", "tartus"] },
  { slug: "idlib", nameAr: "إدلب", nameEn: "Idlib", lat: 35.9306, lng: 36.6339, aliases: ["ادلب", "إدلب", "سرمدا", "الدانا", "idlib"] },
  { slug: "daraa", nameAr: "درعا", nameEn: "Daraa", lat: 32.6189, lng: 36.1021, aliases: ["درعا", "daraa"] },
  { slug: "suwayda", nameAr: "السويداء", nameEn: "As-Suwayda", lat: 32.7089, lng: 36.5695, aliases: ["السويداء", "سويداء", "suwayda"] },
  { slug: "quneitra", nameAr: "القنيطرة", nameEn: "Quneitra", lat: 33.1258, lng: 35.8246, aliases: ["القنيطره", "القنيطرة", "quneitra"] },
  { slug: "deir-ez-zor", nameAr: "دير الزور", nameEn: "Deir ez-Zor", lat: 35.3359, lng: 40.1408, aliases: ["دير الزور", "ديرالزور", "الميادين", "البوكمال", "deir ez-zor", "deir ezzor"] },
  { slug: "raqqa", nameAr: "الرقة", nameEn: "Raqqa", lat: 35.9594, lng: 39.0078, aliases: ["الرقه", "الرقة", "raqqa"] },
  { slug: "hasakah", nameAr: "الحسكة", nameEn: "Al-Hasakah", lat: 36.5024, lng: 40.7477, aliases: ["الحسكه", "الحسكة", "hasakah"] },
  { slug: "qamishli", nameAr: "القامشلي", nameEn: "Qamishli", lat: 37.0522, lng: 41.2316, aliases: ["القامشلي", "qamishli"] },
];

const BY_SLUG = new Map(SYRIA_CITIES.map((c) => [c.slug, c]));
export const syriaCity = (slug: string): SyriaCity | null => BY_SLUG.get(String(slug || "").toLowerCase()) || null;

/** Arabic spelling folded so «حماه» and «حماة», «إدلب» and «ادلب» compare equal. */
export function foldArabic(s: string): string {
  return String(s || "")
    .toLowerCase()
    .replace(/[\u064B-\u065F\u0670\u0640]/g, "")
    .replace(/[أإآٱ]/g, "ا")
    .replace(/ة/g, "ه")
    .replace(/ى/g, "ي")
    .replace(/\s+/g, " ")
    .trim();
}

/** The city a free-text place ("دمشق - المزة", "ريف دمشق، جرمانا") belongs to, most specific alias first. */
export function cityOfText(...texts: (string | null | undefined)[]): SyriaCity | null {
  const t = foldArabic(texts.filter(Boolean).join(" "));
  if (!t) return null;
  let best: { c: SyriaCity; len: number } | null = null;
  for (const c of SYRIA_CITIES) {
    for (const a of c.aliases) {
      const fa = foldArabic(a);
      if (fa && t.includes(fa) && (!best || fa.length > best.len)) best = { c, len: fa.length };
    }
  }
  return best?.c || null;
}

/** Nearest city to a point, when it is within maxKm. */
export function nearestCity(lat: number, lng: number, maxKm = 60): SyriaCity | null {
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return null;
  let best: { c: SyriaCity; d: number } | null = null;
  for (const c of SYRIA_CITIES) {
    const dLat = ((c.lat - lat) * Math.PI) / 180;
    const dLng = ((c.lng - lng) * Math.PI) / 180;
    const a = Math.sin(dLat / 2) ** 2 + Math.cos((lat * Math.PI) / 180) * Math.cos((c.lat * Math.PI) / 180) * Math.sin(dLng / 2) ** 2;
    const d = 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    if (!best || d < best.d) best = { c, d };
  }
  return best && best.d <= maxKm ? best.c : null;
}

/** Text matchers for a city, for Prisma `contains` filters on free-text governorate/city columns. */
export const cityTerms = (c: SyriaCity): string[] => [...new Set(c.aliases.filter((a) => /[\u0600-\u06FF]/.test(a)))];
