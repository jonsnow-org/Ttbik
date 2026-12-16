// 🧰 Free tools that sell a sponsor line ("برعاية …") through the promo section (/sponsor). One list for the order route,
// the order form and the slot itself. Ordered by real traffic (page_views, Oct–Nov 2026): QR and zakat lead.
export const SPONSOR_TOOLS = [
  { id: "qr-generator", label: "مولّد QR", en: "QR generator" },
  { id: "zakat-calculator", label: "حاسبة الزكاة", en: "Zakat calculator" },
  { id: "image-optimizer", label: "ضغط الصور", en: "Image compressor" },
  { id: "vat-calculator", label: "حاسبة الضريبة", en: "VAT calculator" },
  { id: "percentage-calculator", label: "النسبة المئوية", en: "Percentage calculator" },
  { id: "whatsapp-link", label: "رابط واتساب", en: "WhatsApp link" },
  { id: "invoice-generator", label: "منشئ الفواتير", en: "Invoice generator" },
  { id: "cv-generator", label: "منشئ السيرة الذاتية", en: "CV generator" },
  { id: "hijri-converter", label: "التحويل الهجري", en: "Hijri converter" },
  { id: "url-shortener", label: "اختصار الروابط", en: "URL shortener" },
  { id: "bmi-calculator", label: "حاسبة الوزن", en: "BMI calculator" },
  { id: "guess-word", label: "تحدي الكلمة", en: "Word challenge" },
] as const;
export const SPONSOR_TOOL_IDS: ReadonlySet<string> = new Set(SPONSOR_TOOLS.map((t) => t.id));
/** Pages that already place <ToolSponsor> themselves (the free-tools layout adds it everywhere else). */
export const OWN_SPONSOR_SLOT: ReadonlySet<string> = new Set(["qr-generator", "bmi-calculator", "guess-word"]);
