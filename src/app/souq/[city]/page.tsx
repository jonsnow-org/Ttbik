import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { SITE_URL } from "@/lib/siteUrl";
import { syriaCity } from "@/lib/local/syriaCities";
import { cityMarket, storeBot } from "@/lib/local/cityMarket";
import { CityLinks, LocalAdCta, LocalSections } from "@/components/local/LocalNav";

export const revalidate = 600;
type P = { params: Promise<{ city: string }> };

export async function generateMetadata({ params }: P): Promise<Metadata> {
  const c = syriaCity((await params).city);
  if (!c) return { title: "مدينة غير موجودة", robots: { index: false } };
  return {
    title: `سوق ${c.nameAr}: وظائف شاغرة وحرفيون ومنتجات في ${c.nameAr}`,
    description: `وظائف شاغرة في ${c.nameAr}، كهربائي وسباك ونجار وغيرهم من حرفيي ${c.nameAr}، ومنتجات بدفع مضمون. اطلب عروضاً وتواصل عبر البوت.`,
    alternates: { canonical: `${SITE_URL}/souq/${c.slug}` },
  };
}

const money = (n: number) => `$${n.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;

export default async function SouqCity({ params }: P) {
  const c = syriaCity((await params).city);
  if (!c) notFound();
  const m = await cityMarket(c).catch(() => ({ products: [], jobs: [], pros: [] }));
  const local = m.pros.filter((p) => !p.remote);
  const byTrade = new Map<string, typeof local>();
  for (const p of local) byTrade.set(p.category, [...(byTrade.get(p.category) || []), p]);
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <p className="text-xs text-slate-500"><Link href="/souq" className="hover:underline">سوق المدينة</Link> / {c.nameAr}</p>
      <h1 className="mt-1 text-2xl font-extrabold text-slate-900">🛒 سوق {c.nameAr}</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">وظائف وحرفيون ومنتجات في {c.nameAr} من أعضاء بوت فرص العمل والمتجر. التواصل والطلب داخل البوت، ولا تُنشر هنا أرقام الهواتف.</p>
      <div className="mt-4 flex flex-wrap gap-2 text-sm font-bold">
        <a href={storeBot("tenders")} className="rounded-xl bg-emerald-600 px-4 py-2 text-white">🏷 اطلب عروضاً من حرفيي {c.nameAr}</a>
        <a href={storeBot("work")} className="rounded-xl border px-4 py-2 text-slate-800">💼 انشر وظيفة أو سجّل مهنتك</a>
      </div>

      <section className="mt-8" aria-label="وظائف">
        <h2 className="text-lg font-extrabold">💼 وظائف شاغرة في {c.nameAr}</h2>
        {m.jobs.length === 0 ? <p className="mt-2 text-sm text-slate-600">لا وظائف مفتوحة الآن. صاحب عمل؟ انشر وظيفتك مجاناً من البوت.</p> : (
          <ul className="mt-3 space-y-2">
            {m.jobs.map((j) => (
              <li key={j.id} className="rounded-2xl bg-white p-3 ring-1 ring-slate-200">
                <p className="font-bold text-slate-900">{j.title}</p>
                <p className="text-xs text-slate-500">📍 {j.place} · 👥 {j.workers}</p>
                {j.description && <p className="mt-1 text-sm text-slate-600">{j.description}</p>}
                <a href={storeBot("work")} className="mt-2 inline-block text-sm font-bold text-emerald-700">تقدّم عبر البوت ←</a>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="mt-8" aria-label="حرفيون">
        <h2 className="text-lg font-extrabold">🔧 حرفيون ومهنيون في {c.nameAr}</h2>
        {byTrade.size === 0 ? <p className="mt-2 text-sm text-slate-600">لا مهنيين مسجلين بعد. سجّل مهنتك ليصلك كل طلب في مدينتك.</p> : (
          <div className="mt-3 space-y-3">
            {[...byTrade.entries()].map(([trade, list]) => (
              <div key={trade} className="rounded-2xl bg-white p-3 ring-1 ring-slate-200">
                <p className="font-bold text-slate-900">{trade} <span className="text-xs font-normal text-slate-500">({list.length})</span></p>
                <ul className="mt-1 text-sm text-slate-600">{list.slice(0, 8).map((p, i) => <li key={i}>{p.name}{p.place ? ` · ${p.place}` : ""}{p.description ? ` · ${p.description}` : ""}</li>)}</ul>
              </div>
            ))}
          </div>
        )}
      </section>

      <LocalAdCta cityName={c.nameAr} />

      <section className="mt-8" aria-label="منتجات">
        <h2 className="text-lg font-extrabold">🛍 منتجات من بائعي {c.nameAr}</h2>
        {m.products.length === 0 ? <p className="mt-2 text-sm text-slate-600">لا منتجات معروضة الآن. <a className="font-bold text-emerald-700" href={storeBot("shops")}>افتح متجرك في البوت</a>.</p> : (
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {m.products.map((p) => (
              <li key={p.id} className="rounded-2xl bg-white p-3 ring-1 ring-slate-200">
                <p className="font-bold text-slate-900">{p.title}</p>
                <p className="text-sm text-slate-600">{money(p.price)} · دفع مضمون</p>
                <div className="mt-1 flex gap-3 text-sm font-bold">
                  <a href={p.link} className="text-emerald-700">اطلب عبر البوت ←</a>
                  {p.shop && <Link href={`/shop/${p.shop}`} className="text-slate-700">المتجر</Link>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <CityLinks base="/souq" current={c.slug} />
      <LocalSections city={c.slug} />
    </main>
  );
}
