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

const BUSINESS_SERVICE_INTAKE_HINTS: Record<BusinessRemoteCategory, string> = {
  "إدارة متاجر واتساب وإنستغرام": "اذكر المنصات، متوسط الرسائل والطلبات يومياً، ساعات الرد، ومهام النشر والمتابعة المطلوبة.",
  "تنظيف بيانات وأتمتة أعمال": "اذكر نوع الملفات وحجمها التقريبي، النتيجة المطلوبة، والأنظمة التي تريد ربطها. لا ترفق كلمات مرور أو بيانات عملاء حساسة.",
  "بحث موردين في تركيا": "حدد نوع المنتج ومواصفاته والكمية المطلوبة والميزانية وبلد/مدينة التسليم.",
  "تنسيق شحنات الاستيراد": "اذكر بلد ومدينة المنشأ والوجهة، نوع البضاعة، الوزن أو الحجم، والموعد المتوقع.",
  "ترجمة العقود والمستندات التجارية عربي–تركي": "حدد لغة المستند ونوعه وعدد الصفحات والموعد، واذكر إن كنت تحتاج ترجمة محلفة أو تصديقاً رسمياً.",
  "تدريب مهارات تطبيقية": "اذكر المهارة ومستوى المتدربين وعددهم والمدة والنتيجة أو المشروع العملي المطلوب.",
};

export function businessServiceIntakeHint(category: string | null | undefined): string | null {
  const key = String(category || "").trim();
  return isBusinessRemoteCategory(key) ? BUSINESS_SERVICE_INTAKE_HINTS[key] : null;
}
