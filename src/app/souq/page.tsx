import type { Metadata } from "next";
import Link from "next/link";
import { SITE_URL } from "@/lib/siteUrl";
import { SYRIA_CITIES } from "@/lib/local/syriaCities";
import { cityCounts, remotePros, storeBot } from "@/lib/local/cityMarket";
import { LocalAdCta, LocalSections } from "@/components/local/LocalNav";

export const revalidate = 600;
export const metadata: Metadata = {
  title: "سوق المدينة: وظائف وحرفيون ومستقلون ومنتجات في كل مدينة سورية",
  description: "وظائف شاغرة، حرفيون ومهنيون، مستقلون يعملون عن بُعد، ومنتجات بدفع مضمون في كل مدينة سورية. التواصل والطلب عبر بوت فرص العمل والمتجر.",
  alternates: { canonical: `${SITE_URL}/souq` },
};

export default async function SouqIndex() {
  const [counts, remote] = await Promise.all([cityCounts(SYRIA_CITIES).catch(() => ({} as Record<string, { jobs: number; pros: number }>)), remotePros(12).catch(() => [])]);
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-2xl font-extrabold text-slate-900">🛒 سوق المدينة</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">
        وظائف وحرفيون ومنتجات من أعضاء بوت فرص العمل والمتجر، مرتبة حسب المدينة. اطلب سباكاً أو مصمماً مرة واحدة، فيرسل لك كل مهني مناسب عرضه السري، وتختار الأنسب.
      </p>
      <div className="mt-4 flex flex-wrap gap-2 text-sm font-bold">
        <a href={storeBot("tenders")} className="rounded-xl bg-emerald-600 px-4 py-2 text-white">🏷 اطلب عروضاً</a>
        <a href={storeBot("work")} className="rounded-xl border px-4 py-2 text-slate-800">💼 سجّل مهنتك أو انشر وظيفة</a>
        <a href={storeBot("shops")} className="rounded-xl border px-4 py-2 text-slate-800">🛍 المتاجر</a>
      </div>
      <ul className="mt-6 grid gap-3 sm:grid-cols-3">
        {SYRIA_CITIES.map((c) => {
          const n = counts[c.slug];
          return (
            <li key={c.slug}>
              <Link href={`/souq/${c.slug}`} className="block rounded-2xl bg-white p-4 shadow-sm ring-1 ring-slate-200 hover:shadow-md">
                <span className="font-extrabold text-slate-900">سوق {c.nameAr}</span>
                <span className="mt-1 block text-xs text-slate-500">{n ? `${n.jobs} وظيفة · ${n.pros} مهني` : "—"}</span>
              </Link>
            </li>
          );
        })}
      </ul>
      <section className="mt-8" aria-label="مستقلون عن بعد">
        <h2 className="text-lg font-extrabold">🌍 مستقلون يعملون عن بُعد</h2>
        <p className="mt-1 text-sm text-slate-600">تصميم، برمجة، ترجمة، كتابة، مونتاج وتسويق. طلبك في هذه الأعمال يصل للمستقلين من كل المدن والدول.</p>
        {remote.length === 0 ? (
          <p className="mt-2 text-sm text-slate-600">مستقل؟ <a className="font-bold text-emerald-700" href={storeBot("work")}>اختر مهنتك 🌍 في البوت</a> لتصلك الطلبات من كل مكان.</p>
        ) : (
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {remote.map((p, i) => <li key={i} className="rounded-2xl bg-white p-3 text-sm ring-1 ring-slate-200"><span className="font-bold">{p.category}</span> · {p.name}{p.place ? ` · ${p.place}` : ""}{p.description ? <span className="mt-1 block text-xs text-slate-500">{p.description}</span> : null}</li>)}
          </ul>
        )}
      </section>
      <LocalAdCta />
      <LocalSections />
    </main>
  );
}
