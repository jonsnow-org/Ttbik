import type { Metadata } from "next";
import AdSlot from "@/components/AdSlot";
import Link from "next/link";
import { fetchMarkets } from "@/lib/markets";
import { SITE_URL } from "@/lib/siteUrl";

const PATH = "/markets";
export const revalidate = 300;

export const metadata: Metadata = {
  title: "سعر الذهب اليوم والدولار والعملات الرقمية",
  description:
    "شريط حي لسعر أونصة الذهب وغرام 24، وبتكوين وإيثيريوم وسولانا، والدولار مقابل الليرة التركية والسورية والريال السعودي والدرهم والجنيه. مرجع مجاني وليس سعر صرافة.",
  keywords: [
    "سعر الذهب اليوم",
    "دولار ليرة تركية",
    "دولار ليرة سورية",
    "سعر البتكوين",
    "ريال سعودي",
    "درهم إماراتي",
    "شام AI",
  ],
  alternates: { canonical: `${SITE_URL}${PATH}` },
  openGraph: {
    images: [{ url: "/og/cover.jpg", width: 1200, height: 630 }],
    title: "أسعار الذهب والدولار والعملات الرقمية | شام AI",
    description: "مرجع يومي مجاني للذهب والعملات الرقمية والدولار مقابل عملات الشرق الأوسط.",
    url: `${SITE_URL}${PATH}`,
    locale: "ar_AR",
    type: "website",
  },
};

function cell(n: number | null, digits = 2) {
  if (n == null) return "غير متاح";
  return n.toLocaleString("en-US", { maximumFractionDigits: digits });
}

function formatUpdatedAt(iso: string) {
  try {
    return new Date(iso).toLocaleString("ar", {
      dateStyle: "medium",
      timeStyle: "short",
    });
  } catch {
    return iso;
  }
}

const MARKET_ACTIONS = [
  { href: "/free-tools/crypto-converter", title: "محوّل العملات الرقمية", desc: "تحويل فوري بين TON وBTC وETH وUSDT والدولار والريال.", cta: "احسب الآن" },
  { href: "/remit", title: "خدمة التحويل والتبديل", desc: "تصفّح مكاتب التبديل ووسائل التحويل المتاحة عند التفعيل.", cta: "انتقل إلى /remit" },
  { href: "/remit/join", title: "أضف مكتب الصرافة أو التحويل", desc: "اظهر أمام زوار الأسعار يومياً واجذب عملاء مباشرين.", cta: "قدّم طلبك" },
  { href: "/channels", title: "بورصة القنوات بضمان", desc: "روّج لقناتك أو مشروعك المالي بضمان كامل (عمولة 15%).", cta: "تصفّح القنوات" },
];

export default async function MarketsPage() {
  const data = await fetchMarkets();
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "WebPage",
    name: "أسعار الذهب والدولار والعملات الرقمية",
    url: `${SITE_URL}${PATH}`,
    dateModified: data.updatedAt,
    description: "مرجع سوقي مجاني، ليس سعر صرافة محلي.",
  };
  return (
    <main className="mx-auto max-w-6xl px-4 py-8">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
      <p className="text-xs font-bold text-amber-700">شام AI · مرجع سوقي</p>
      <h1 className="mt-1 text-2xl font-extrabold text-slate-900">سعر الذهب اليوم والدولار مقابل عملات الشرق الأوسط</h1>
      <p className="mt-2 max-w-3xl text-sm leading-7 text-slate-600">
        الشريط أعلى الموقع يتحدث كل خمس دقائق. الأرقام هنا نفسها: ذهب، ثلاث عملات رقمية، والدولار مقابل 14 عملة.
        ليست سعر بيع في محل، وليست توصية.
      </p>
      <p className="mt-2 text-xs text-slate-500">آخر تحديث: {formatUpdatedAt(data.updatedAt)} · {data.note}</p>

      <section className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {[
          ["أونصة الذهب", cell(data.goldUsd, 0) + " $"],
          ["غرام 24", cell(data.goldGram24) + " $"],
          ["غرام 21", cell(data.goldGram21) + " $"],
          ["غرام 21 بالليرة السورية", cell(data.goldGram21Syp, 0) + " ل.س"],
          ["غرام 21 بالليرة التركية", cell(data.goldGram21Try, 0) + " ₺"],
          ["دولار / ليرة سورية", cell(data.sypPerUsd, 2)],
          ["دولار / ليرة تركية", cell(data.tryPerUsd, 2)],
          ["بتكوين", cell(data.btc, 0) + " $"],
          ["إيثيريوم", cell(data.eth, 0) + " $"],
          ["سولانا", cell(data.sol) + " $"],
        ].map(([label, value]) => (
          <article key={label} className="rounded-2xl border border-slate-200 bg-white p-4">
            <h2 className="text-xs font-bold text-slate-500">{label}</h2>
            <p className="mt-1 text-xl font-extrabold text-slate-900">{value}</p>
          </article>
        ))}
      </section>

      <section className="mt-8 rounded-2xl border border-amber-200 bg-amber-50/60 p-5" aria-label="أدوات وخدمات الأسعار">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-base font-extrabold text-slate-900">احجز رعاية صفحة الأسعار اليومية</h2>
            <p className="mt-1 text-xs text-slate-600">
              ظهور حصري أمام متابعي الذهب والدولار والعملات الرقمية. الدفع عبر NOWPayments أو نجوم تليجرام أو USDT (TRC20).
            </p>
          </div>
          <Link href="/advertise" className="shrink-0 rounded-xl bg-amber-500 px-4 py-2 text-center text-xs font-bold text-white hover:bg-amber-600">
            احجز إعلانك الآن
          </Link>
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {MARKET_ACTIONS.map((a) => (
            <Link key={a.href} href={a.href} className="flex flex-col rounded-xl border border-slate-200 bg-white p-3.5 transition hover:border-amber-400">
              <p className="text-sm font-extrabold text-slate-900">{a.title}</p>
              <p className="mt-1 flex-1 text-xs leading-5 text-slate-600">{a.desc}</p>
              <span className="mt-2 text-xs font-bold text-amber-700">{a.cta} ←</span>
            </Link>
          ))}
        </div>
      </section>

      <section className="mt-8">
        <h2 className="text-lg font-extrabold">دولار واحد مقابل</h2>
        <div className="mt-3 grid grid-cols-2 gap-3 lg:grid-cols-4">
          {data.fx.map((row) => (
            <article key={row.code} className="rounded-2xl border border-slate-200 bg-white p-4">
              <h3 className="text-sm font-extrabold text-slate-900">{row.name}</h3>
              <p className="mt-1 text-xl font-extrabold text-slate-900" dir="ltr">{cell(row.rate, row.rate && row.rate > 100 ? 1 : 4)}</p>
              <p className="mt-1 text-[11px] text-slate-500">{row.code} · {row.source}</p>
            </article>
          ))}
        </div>
      </section>

      <p className="mt-6 text-sm text-slate-600">
        نشرة البنك المركزي السوري للذهب المحلي تبقى في قسم الأحداث عند صدورها. هذه الصفحة سعر عالمي فقط.
        {" "}
        <Link href="/news" className="font-bold text-brand-700">الأخبار</Link>
        {" · "}
        <Link href="/events" className="font-bold text-brand-700">الأحداث</Link>
        {" · "}
        <Link href="/prices" className="font-bold text-brand-700">صرف اليورو المرجعي</Link>
      </p>
      <div className="mt-6"><AdSlot position="in-content" label="أسفل الأسواق" /></div>
    </main>
  );
}
