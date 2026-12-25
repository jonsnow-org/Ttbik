import Link from "next/link";
import type { SypCity } from "@/lib/local/crowd";
import { agoAr } from "@/lib/local/crowdRules";
import { SYRIA_CITIES } from "@/lib/local/syriaCities";
import { SypReportForm } from "@/components/local/ReportForms";

const fmt = (n: number | null) => (n == null ? "—" : n.toLocaleString("ar-EG", { maximumFractionDigits: 2 }));

/** Market lira board: one card per city with the median of recent user reports, the official rate beside it for reference. */
export default function SypBoard({ board, official, focus }: { board: SypCity[]; official: number | null; focus?: string }) {
  const rows = focus ? [...board.filter((b) => b.slug === focus), ...board.filter((b) => b.slug !== focus)] : board;
  const withData = rows.filter((r) => r.reports > 0);
  const without = rows.filter((r) => r.reports === 0);
  return (
    <>
      <section className="mt-5 rounded-2xl border bg-white p-4">
        <p className="mb-2 text-sm font-bold">💬 بلّغ عن سعر الدولار الذي سمعته اليوم في مدينتك (بالليرة الجديدة)</p>
        <SypReportForm cities={SYRIA_CITIES.map((c) => ({ slug: c.slug, nameAr: c.nameAr }))} initialCity={focus} />
        <p className="mt-2 text-[11px] text-slate-500">لا نطلب اسماً ولا رقماً. يُحسب لكل مدينة الوسيط (لا المتوسط) فلا يغيّره بلاغ واحد شاذ.</p>
      </section>
      {official != null && <p className="mt-4 text-sm text-slate-600">السعر الرسمي المرجعي اليوم: <span className="font-bold">{fmt(official)}</span> ليرة جديدة للدولار. <Link href="/markets" className="text-emerald-700 hover:underline">كل الأسعار ←</Link></p>}
      <section className="mt-4 grid gap-3 sm:grid-cols-2" aria-label="أسعار المدن">
        {withData.map((r) => (
          <div key={r.slug} className={`rounded-2xl bg-white p-4 ring-1 ${r.slug === focus ? "ring-emerald-400" : "ring-slate-200"}`}>
            <Link href={`/markets/syria/${r.slug}`} className="font-extrabold text-slate-900 hover:underline">{r.nameAr}</Link>
            <p className="mt-1 text-sm">شراء: <span className="font-extrabold">{fmt(r.buy)}</span>{r.sell != null ? <> · مبيع: <span className="font-extrabold">{fmt(r.sell)}</span></> : null}</p>
            <p className="text-xs text-slate-500">من {r.reports} بلاغ في آخر {r.window === "24h" ? "24 ساعة" : "3 أيام"}{r.lastAt ? ` · آخرها ${agoAr(r.lastAt)}` : ""}</p>
          </div>
        ))}
      </section>
      {without.length > 0 && (
        <p className="mt-4 text-xs text-slate-500">بلا بلاغات بعد: {without.map((r, i) => <span key={r.slug}>{i ? "، " : ""}<Link href={`/markets/syria/${r.slug}`} className="hover:underline">{r.nameAr}</Link></span>)}</p>
      )}
      <p className="mt-4 rounded-2xl bg-amber-50 p-3 text-xs leading-6 text-amber-900 ring-1 ring-amber-200">
        هذه أسعار يبلّغ عنها زوار الموقع، وليست سعر صرافة رسمياً ولا توصية بالبيع أو الشراء. تحقّق دائماً من الصراف قبل أي تحويل.
      </p>
    </>
  );
}
