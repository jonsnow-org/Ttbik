/**
 * Shared browser-safe taxonomy for the new B2B specialties.
 * Keep this module free of Prisma, database clients and server-only imports
 * so the Jobs Mini App and server-side tender matcher use the same labels.
 */
export const BUSINESS_REMOTE_CATEGORIES = [
  "إدارة متاجر واتساب وإنستغرام",
  "تنظيف بيانات وأتمتة أعمال",
  "بحث موردين في تركيا",
  "تنسيق شحنات الاستيراد",
  "ترجمة العقود والمستندات التجارية عربي–تركي",
  "تدريب مهارات تطبيقية",
] as const;

export type BusinessRemoteCategory = (typeof BUSINESS_REMOTE_CATEGORIES)[number];

export function isBusinessRemoteCategory(value: string | null | undefined): value is BusinessRemoteCategory {
  return BUSINESS_REMOTE_CATEGORIES.some((category) => category === String(value || "").trim());
}
