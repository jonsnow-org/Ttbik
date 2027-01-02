// 🗺 The one register of the site's public pages, Arabic beside English (owner, 2027-01-02: «organise it so no Arabic or English page
// gets lost»). It feeds «دليل الموقع» (/map) and the English site map (/en/map). A new page must be added here, or to HIDDEN_PAGES with
// the reason: src/lib/__tests__/pageDirectory.test.ts fails otherwise.
import { FREE_TOOLS } from "@/lib/freeTools";

export type PageEntry = { ar?: { href: string; label: string }; en?: { href: string; label: string } };
export type PageGroup = { id: string; ar: string; en: string; pages: PageEntry[] };

const both = (ar: string, arLabel: string, en: string, enLabel: string): PageEntry => ({ ar: { href: ar, label: arLabel }, en: { href: en, label: enLabel } });
const ar = (href: string, label: string): PageEntry => ({ ar: { href, label } });
const en = (href: string, label: string): PageEntry => ({ en: { href, label } });

// English tool pages: slug → [name, the Arabic tool it matches (when the slugs differ)]
const EN_TOOLS: Record<string, [string, string?]> = {
  "ai-writer": ["AI writer", "writing-assistant"], "bmi-calculator": ["BMI calculator"], "business-name-generator": ["Business name generator"],
  "crypto-converter": ["Crypto converter"], "cv-generator": ["CV generator"], "date-difference": ["Date difference"],
  "ecommerce-profit-calculator": ["E-commerce profit calculator", "store-net-profit"], "fancy-text": ["Fancy text", "name-decorator"],
  "hijri-converter": ["Hijri date converter"], "image-optimizer": ["Image optimizer"], "invoice-generator": ["Invoice generator"],
  "json-formatter": ["JSON formatter", "json-workbench"], "life-counter": ["Life counter"], "number-to-words": ["Number to words"],
  "percentage-calculator": ["Percentage calculator"], "pregnancy-calculator": ["Pregnancy calculator"], "profit-margin": ["Profit margin"],
  "qr-generator": ["QR code generator"], "split-bill": ["Split a bill", "shared-costs"], "talking-photo": ["Talking photo"],
  "text-summarizer": ["Text summarizer", "text-analyzer"], "url-shortener": ["URL shortener"], "vat-calculator": ["VAT calculator"],
  "whatsapp-link": ["WhatsApp link"], "zakat-calculator": ["Zakat calculator"],
};

function toolPages(): PageEntry[] {
  const arabic = FREE_TOOLS.filter((t) => t.href.startsWith("/free-tools/"));
  const paired = new Set<string>();
  const rows: PageEntry[] = arabic.map((t) => {
    const slug = t.href.slice("/free-tools/".length);
    const match = Object.entries(EN_TOOLS).find(([s, [, arSlug]]) => (arSlug ?? s) === slug);
    if (match) paired.add(match[0]);
    return { ar: { href: t.href, label: t.title }, ...(match ? { en: { href: `/en/free-tools/${match[0]}`, label: match[1][0] } } : {}) };
  });
  for (const [slug, [label]] of Object.entries(EN_TOOLS)) if (!paired.has(slug)) rows.push(en(`/en/free-tools/${slug}`, label));
  return rows;
}

export const PAGE_GROUPS: PageGroup[] = [
  {
    id: "main", ar: "الرئيسية", en: "Start here",
    pages: [
      both("/", "الصفحة الرئيسية", "/en", "Home"),
      both("/tools", "استوديو الأدوات المجانية", "/en/free-tools", "Free tools"),
      both("/ai-tools", "دليل أدوات الذكاء الاصطناعي", "/en/ai-tools", "AI tools directory"),
      ar("/how-it-works", "كيف يعمل الموقع"),
    ],
  },
  { id: "tools", ar: "الأدوات المجانية", en: "Free tools", pages: toolPages() },
  {
    id: "daily", ar: "يومياً", en: "Daily",
    pages: [
      ar("/prayer-times", "مواقيت الصلاة"), ar("/ramadan", "إمساكية رمضان"), ar("/prayer-widget", "أداة المواقيت لموقعك"),
      both("/markets", "الذهب والدولار والعملات", "/en/markets", "Markets"), ar("/prices", "أسعار الصرف"),
      ar("/digest", "ملخص اليوم"), ar("/word-of-day", "كلمة اليوم"), ar("/guess-word", "خمّن الكلمة"), ar("/bashar", "بَشَر: يجيبك إنسان"),
    ],
  },
  {
    id: "read", ar: "الأخبار والمقالات", en: "News and guides",
    pages: [
      both("/news", "الأخبار", "/en/news", "News"), both("/articles", "المقالات", "/en/articles", "Guides"),
      both("/events", "الأحداث", "/en/events", "Dates"), both("/events/upcoming", "الأحداث القادمة", "/en/events/upcoming", "Upcoming dates"),
    ],
  },
  {
    id: "services", ar: "البوتات والخدمات", en: "Bots and services",
    pages: [
      ar("/bots", "بوتات تيليجرام"), ar("/bots/health-check", "فاحص صحة البوت"), ar("/bots/earnings-calculator", "حاسبة أرباح القناة أو البوت"),
      ar("/create", "صانع التطبيقات والمساعد"), ar("/remit", "حوالات USDT"), ar("/remit/join", "أدرج مكتب التحويل"),
      ar("/channels", "بورصة القنوات"), ar("/channel-audit", "فحص قناة"), ar("/khatma", "الختمة الجماعية"), ar("/contests", "مسابقات الجروبات"),
      ar("/shop", "متاجر البائعين"), ar("/business-services", "خدمات الأعمال"), ar("/watch-and-earn", "شاهد واربح"), ar("/fadaa", "فضاء"),
    ],
  },
  {
    id: "ads", ar: "للمعلنين والداعمين", en: "Advertise and support",
    pages: [
      both("/advertise", "أعلن على الموقع", "/en/advertise", "Advertise"), both("/advertise/banner", "احجز بنراً", "/en/advertise/banner", "Book a banner"),
      ar("/sponsor", "رعاية الأدوات"), ar("/coffee", "قهوة للموقع"),
    ],
  },
  {
    id: "about", ar: "عن الموقع", en: "About",
    pages: [
      ar("/brand", "الشعار والهوية"), ar("/editorial-policy", "سياسة التحرير"),
      both("/privacy", "سياسة الخصوصية", "/privacy", "Privacy"), both("/terms", "الشروط", "/terms", "Terms"),
    ],
  },
];

/** Pages deliberately left out of the map: reached from a private link, a bot or a payment flow. */
export const HIDDEN_PAGES: Record<string, string> = {
  "/map": "the map itself", "/en/map": "the map itself", "/free-tools": "redirects to /tools",
  "/advertise/report": "an advertiser's private report link",
  "/articles/mawaeed-qitaf-zaytoun-2026": "one article, listed on /articles",
  "/coder-app": "the Sham model Mini App, opened from its bot", "/mini-app": "Mini App opened from a bot",
  "/nova/connections": "linked from the Sham bot", "/nova/dashboard": "linked from the Sham bot",
  "/order/lookup": "order status by code", "/verify/link": "account verification link", "/youtube/link": "owner's YouTube linking step",
  "/pay": "payment flow", "/pay/confession": "payment flow", "/pay/jobs": "payment flow", "/pay/marriage": "payment flow", "/pay/nova": "payment flow",
  "/free-tools/business-name-generator/result": "a tool's result page", "/free-tools/text-analyzer/result": "a tool's result page",
  "/free-tools/whatsapp-link/result": "a tool's result page", "/free-tools/writing-assistant/result": "a tool's result page",
};
