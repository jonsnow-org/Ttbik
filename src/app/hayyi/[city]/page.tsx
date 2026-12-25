import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { SITE_URL } from "@/lib/siteUrl";
import { syriaCity } from "@/lib/local/syriaCities";
import { cityServices } from "@/lib/local/crowd";
import { SERVICE_KINDS, SERVICE_LABEL, agoAr } from "@/lib/local/crowdRules";
import { cityMarket, storeBot } from "@/lib/local/cityMarket";
import { ServiceReportForm } from "@/components/local/ReportForms";
import { CityLinks, LocalAdCta, LocalSections } from "@/components/local/LocalNav";

export const dynamic = "force-dynamic";
type P = { params: Promise<{ city: string }> };

export async function generateMetadata({ params }: P): Promise<Metadata> {
  const c = syriaCity((await params).city);
  if (!c) return { title: "مدينة غير موجودة", robots: { index: false } };
  return {
    title: `هل الكهرباء موجودة الآن في ${c.nameAr}؟ حالة الكهرباء والماء والإنترنت حسب الحي`,
    description: `بلاغات سكان ${c.nameAr} عن الكهرباء والماء والإنترنت في أحيائهم الآن، مع وقت آخر بلاغ لكل حي، ومحلات وخدمات المدينة.`,
    alternates: { canonical: `${SITE_URL}/hayyi/${c.slug}` },
  };
}

export default async function HayyiCity({ params }: P) {
  const c = syriaCity((await params).city);
  if (!c) notFound();
  const [areas, market] = await Promise.all([
    cityServices(c.slug).catch(() => []),
    cityMarket(c).catch(() => ({ products: [], jobs: [], pros: [] })),
  ]);
  const pros = market.pros.filter((p) => !p.remote).slice(0, 6);
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <p className="text-xs text-slate-500"><Link href="/hayyi" className="hover:underline">حيّي</Link> / {c.nameAr}</p>
      <h1 className="mt-1 text-2xl font-extrabold text-slate-900">🏘 أحياء {c.nameAr} الآن</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">ما يبلّغ عنه السكان عن الكهرباء والماء والإنترنت في آخر 12 ساعة. هذه بلاغات من الزوار وليست بيانات رسمية.</p>

      <section className="mt-5 rounded-2xl border bg-white p-4">
        <p className="mb-2 text-sm font-bold">📍 بلّغ عن حيّك الآن</p>
        <ServiceReportForm city={c.slug} areas={areas.map((a) => a.area).slice(0, 40)} />
      </section>

      <section className="mt-6" aria-label="حالة الأحياء">
        <h2 className="text-lg font-extrabold">حالة الأحياء</h2>
        {areas.length === 0 ? (
          <p className="mt-2 rounded-2xl bg-slate-50 p-4 text-sm text-slate-600 ring-1 ring-slate-200">لا بلاغات في آخر 12 ساعة. أرسل أول بلاغ عن حيّك، وشارك الصفحة مع جيرانك.</p>
        ) : (
          <ul className="mt-3 space-y-2">
            {areas.map((a) => (
              <li key={a.area} className="rounded-2xl bg-white p-3 ring-1 ring-slate-200">
                <p className="font-extrabold text-slate-900">{a.area}</p>
                <div className="mt-1 flex flex-wrap gap-2 text-xs">
                  {SERVICE_KINDS.map((k) => {
                    const s = a.services[k];
                    if (!s) return null;
                    return (
                      <span key={k} className={`rounded-full px-2.5 py-1 font-bold ${s.state === "on" ? "bg-emerald-50 text-emerald-800" : "bg-rose-50 text-rose-800"}`}>
                        {SERVICE_LABEL[k]}: {s.state === "on" ? "تعمل" : "مقطوعة"} · {agoAr(s.at)}{s.reports > 1 ? ` · ${s.reports} بلاغات` : ""}
                      </span>
                    );
                  })}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <LocalAdCta cityName={c.nameAr} />

      <section className="mt-6" aria-label="حرفيون في المدينة">
        <h2 className="text-lg font-extrabold">🔧 حرفيون وخدمات في {c.nameAr}</h2>
        {pros.length === 0 ? (
          <p className="mt-2 text-sm text-slate-600">لا حرفيين مسجلين هنا بعد. <a className="font-bold text-emerald-700" href={storeBot("work")}>سجّل مهنتك في البوت</a> ليصلك كل طلب في مدينتك.</p>
        ) : (
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {pros.map((p, i) => (
              <li key={i} className="rounded-2xl bg-white p-3 text-sm ring-1 ring-slate-200"><span className="font-bold">{p.category}</span> · {p.name}{p.place ? ` · ${p.place}` : ""}</li>
            ))}
          </ul>
        )}
        <div className="mt-3 flex flex-wrap gap-2 text-sm font-bold">
          <a href={storeBot("tenders")} className="rounded-xl bg-emerald-600 px-3 py-2 text-white">اطلب عروضاً من حرفيي مدينتك</a>
          <Link href={`/souq/${c.slug}`} className="rounded-xl border px-3 py-2 text-slate-800">سوق {c.nameAr} كاملاً</Link>
        </div>
      </section>

      <CityLinks base="/hayyi" current={c.slug} />
      <LocalSections city={c.slug} />
    </main>
  );
}
