import Link from "next/link";
import { SYRIA_CITIES } from "@/lib/local/syriaCities";

/** City links for a local section (/hayyi, /souq, /blood, /markets/syria), the current one highlighted. */
export function CityLinks({ base, current }: { base: string; current?: string }) {
  return (
    <nav aria-label="المدن" className="mt-4 flex flex-wrap gap-2">
      {SYRIA_CITIES.map((c) => (
        <Link key={c.slug} href={`${base}/${c.slug}`} className={`rounded-full px-3 py-1 text-xs font-bold ring-1 ${c.slug === current ? "bg-slate-900 text-white ring-slate-900" : "bg-white text-slate-700 ring-slate-200 hover:ring-slate-400"}`}>
          {c.nameAr}
        </Link>
      ))}
    </nav>
  );
}

/** The four local sections, linked to each other for the same city. */
export function LocalSections({ city }: { city?: string }) {
  const q = city ? `/${city}` : "";
  const items = [
    { href: `/hayyi${q}`, label: "🏘 حيّي: الكهرباء والماء والإنترنت" },
    { href: `/souq${q}`, label: "🛒 سوق المدينة: وظائف وحرفيون ومنتجات" },
    { href: `/markets/syria${q}`, label: "💵 سعر الدولار من بلاغات الناس" },
    { href: `/blood${q}`, label: "🩸 نبض: طلبات تبرع بالدم" },
  ];
  return (
    <section aria-label="خدمات المدينة" className="mt-8 grid gap-2 sm:grid-cols-2">
      {items.map((i) => (
        <Link key={i.href} href={i.href} className="rounded-2xl bg-white p-3 text-sm font-bold text-slate-800 ring-1 ring-slate-200 hover:ring-slate-400">{i.label}</Link>
      ))}
    </section>
  );
}

/** Local advertising call: shops and services reach residents of one city (the site's existing banner and sponsor packages). */
export function LocalAdCta({ cityName }: { cityName?: string }) {
  return (
    <section className="mt-6 rounded-2xl border border-amber-200 bg-amber-50 p-4">
      <p className="font-extrabold text-slate-900">📣 أعلن لسكان {cityName || "مدينتك"}</p>
      <p className="mt-1 text-sm text-slate-700">محل طاقة شمسية، صيدلية، مكتب حوالات، مدرسة؟ ضع إعلانك أمام من يزور هذه الصفحات كل يوم، وادفع بالنجوم أو العملات الرقمية.</p>
      <div className="mt-2 flex flex-wrap gap-2 text-sm font-bold">
        <a href="/advertise" className="rounded-xl bg-amber-500 px-3 py-2 text-white">باقات الإعلان</a>
        <a href="/sponsor" className="rounded-xl border border-amber-300 bg-white px-3 py-2 text-slate-800">رعاية صفحة</a>
      </div>
    </section>
  );
}
