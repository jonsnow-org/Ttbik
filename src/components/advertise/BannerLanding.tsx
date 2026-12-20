import { AD_PLANS } from "@/lib/siteAds";
import { SITE_URL } from "@/lib/siteUrl";

type Loc = "ar" | "en";
const T = {
  ar: {
    h1: "إعلان بنر على كل صفحات شام AI",
    lead: "بنر (صورة أو فيديو قصير أو كود HTML) يظهر أعلى كل صفحات الموقع: الأدوات المجانية، الأخبار، مواقيت الصلاة، والتطبيقات المصغرة. سعر ثابت، ودفع بعملة رقمية أو نجوم تيليجرام، ويُفعَّل بعد مراجعة آلية خلال دقائق.",
    priceH: "الأسعار",
    perDays: (d: number) => `${d} يوماً`,
    howH: "كيف تحجز بنرك",
    steps: ["اختر المدة وأضف رابط الوجهة وصورة البنر أو الفيديو أو الكود.", "ادفع بـ USDT (TRC20) مباشرة، أو بعملة رقمية أخرى عبر NOWPayments، أو بنجوم تيليجرام.", "تُراجع المعلومات آليًا (رابط صالح، بلا احتيال أو بضائع محظورة) ثم يبدأ العرض فور القبول.", "تحصل على رابط تقرير يعرض المشاهدات والنقرات."],
    faqH: "أسئلة شائعة",
    faq: [
      ["كم يكلّف إعلان البنر؟", `7 أيام بـ15$، و15 يومًا بـ25$، و30 يومًا بـ40$. السعر ثابت ولا رسوم إضافية.`],
      ["أين يظهر البنر؟", "أعلى كل صفحات شام AI. إذا كان لدينا عدة بنرات مدفوعة نشطة فإنها تتشارك الموضع بالتناوب، فيأخذ كل معلن حصة متساوية من المشاهدات."],
      ["ما طرق الدفع؟", "USDT على شبكة TRC20 (مباشرة إلى محفظة الموقع وتُطابَق الدفعة تلقائيًا)، أو عملات رقمية أخرى عبر NOWPayments، أو نجوم تيليجرام."],
      ["متى يبدأ العرض؟", "بعد تأكيد الدفع تُراجع بيانات الإعلان آليًا ويبدأ عادةً خلال دقائق."],
      ["كيف أتابع الأداء؟", "بعد الحجز يصلك رابط تقرير يعرض عدد المشاهدات والنقرات يوميًا. لا نعد بنتائج محددة؛ الأداء يعتمد على إعلانك وجمهوره."],
      ["ما الذي يُرفض؟", "الروابط غير الصالحة أو الداخلية، وتنزيل الملفات التنفيذية المباشر، وأنماط الاحتيال (طلب المفاتيح الخاصة أو عبارات الاسترداد)، والبضائع غير القانونية. عند الرفض يُسجَّل الدفع للمراجعة والاسترداد."],
    ],
    cta: "احجز بنرك الآن",
    all: "كل المنتجات الإعلانية",
    crumbs: ["الرئيسية", "الإعلان على الموقع", "بنر الموقع"],
    svc: "إعلان بنر على كل صفحات شام AI",
  },
  en: {
    h1: "Banner advertising across every Sham AI page",
    lead: "A banner (image, short video or HTML code) at the top of every page: free tools, news, prayer times and the Mini Apps. Fixed price, pay with crypto or Telegram Stars, live after an automatic review that takes minutes.",
    priceH: "Pricing",
    perDays: (d: number) => `${d} days`,
    howH: "How to book your banner",
    steps: ["Pick the duration and add your destination link and the banner image, video or code.", "Pay with USDT (TRC20) directly, another crypto through NOWPayments, or Telegram Stars.", "The details are checked automatically (valid link, no scams or banned goods) and the banner goes live on approval.", "You get a report link with views and clicks."],
    faqH: "FAQ",
    faq: [
      ["How much does a banner cost?", "7 days $15, 15 days $25, 30 days $40. Fixed price, no extra fees."],
      ["Where does it appear?", "At the top of every Sham AI page. When several paid banners are live they share the slot in rotation, so every advertiser gets an equal share of views."],
      ["Which payment methods?", "USDT on TRC20 (straight to the site's wallet, matched automatically), other crypto through NOWPayments, or Telegram Stars."],
      ["When does it start?", "After payment is confirmed the ad is checked automatically and usually starts within minutes."],
      ["How do I track results?", "You get a report link with daily views and clicks. We do not promise specific results; performance depends on your ad and audience."],
      ["What is rejected?", "Invalid or internal links, direct executable downloads, scam patterns (asking for private keys or recovery phrases) and illegal goods. A rejected payment is logged for review and refund."],
    ],
    cta: "Book your banner",
    all: "All advertising products",
    crumbs: ["Home", "Advertise", "Site banner"],
    svc: "Sitewide banner advertising on Sham AI",
  },
} as const;

export default function BannerLanding({ locale }: { locale: Loc }) {
  const t = T[locale];
  const base = locale === "ar" ? `${SITE_URL}/advertise` : `${SITE_URL}/en/advertise`;
  const ld = [
    {
      "@context": "https://schema.org", "@type": "Service", name: t.svc, serviceType: "Online advertising", areaServed: "Worldwide", inLanguage: locale,
      provider: { "@type": "Organization", name: "Sham AI", url: SITE_URL },
      url: `${base}/banner`,
      offers: AD_PLANS.map((p) => ({ "@type": "Offer", name: `${t.svc} (${t.perDays(p.days)})`, price: p.price, priceCurrency: "USD", availability: "https://schema.org/InStock", url: `${base}#order` })),
    },
    { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: t.faq.map(([q, a]) => ({ "@type": "Question", name: q, acceptedAnswer: { "@type": "Answer", text: a } })) },
    {
      "@context": "https://schema.org", "@type": "BreadcrumbList",
      itemListElement: [{ "@type": "ListItem", position: 1, name: t.crumbs[0], item: locale === "ar" ? SITE_URL : `${SITE_URL}/en` }, { "@type": "ListItem", position: 2, name: t.crumbs[1], item: base }, { "@type": "ListItem", position: 3, name: t.crumbs[2], item: `${base}/banner` }],
    },
  ];
  return (
    <main className="mx-auto max-w-3xl px-4 py-8" dir={locale === "ar" ? "rtl" : "ltr"}>
      {ld.map((o, i) => <script key={i} type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(o) }} />)}
      <h1 className="text-2xl font-extrabold">{t.h1}</h1>
      <p className="mt-3 text-sm leading-7 text-slate-700">{t.lead}</p>

      <h2 className="mt-8 text-lg font-extrabold">{t.priceH}</h2>
      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        {AD_PLANS.map((p) => (
          <a key={p.days} href={`${base}#order`} className="rounded-2xl border bg-white p-4 text-center hover:border-amber-400">
            <p className="text-sm text-slate-600">{t.perDays(p.days)}</p>
            <p className="mt-1 text-2xl font-extrabold text-amber-700">${p.price}</p>
          </a>
        ))}
      </div>

      <h2 className="mt-8 text-lg font-extrabold">{t.howH}</h2>
      <ol className="mt-3 list-decimal space-y-2 ps-6 text-sm leading-7 text-slate-700">
        {t.steps.map((s) => <li key={s}>{s}</li>)}
      </ol>

      <h2 className="mt-8 text-lg font-extrabold">{t.faqH}</h2>
      <div className="mt-3 space-y-3">
        {t.faq.map(([q, a]) => (
          <details key={q} className="rounded-xl border bg-white p-3">
            <summary className="cursor-pointer font-bold">{q}</summary>
            <p className="mt-2 text-sm leading-7 text-slate-700">{a}</p>
          </details>
        ))}
      </div>

      <div className="mt-8 flex flex-wrap gap-3">
        <a href={`${base}#order`} className="rounded-xl bg-amber-500 px-5 py-2.5 font-extrabold text-white">{t.cta}</a>
        <a href={base} className="rounded-xl border px-5 py-2.5 font-bold text-slate-700">{t.all}</a>
      </div>
    </main>
  );
}
