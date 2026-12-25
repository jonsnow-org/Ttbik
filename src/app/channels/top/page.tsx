import type { Metadata } from "next";
import Link from "next/link";
import { SITE_URL } from "@/lib/siteUrl";
import { GRADE_LABEL } from "@/lib/channels/auditRules";
import { TOPICS, channelDirectory } from "@/lib/channels/directory";
import AuditForm from "@/components/channels/AuditForm";

export const revalidate = 900;
export const metadata: Metadata = {
  title: "ترتيب قنوات تيليجرام العربية حسب المشاهدات الحقيقية",
  description: "دليل وترتيب قنوات تيليجرام العربية حسب المشاهدات الحقيقية لكل منشور ونسبة الوصول، مع القنوات الموثّقة ☑️ وروابط الإعلان فيها بضمان الدفع.",
  alternates: { canonical: `${SITE_URL}/channels/top` },
};

const fmt = (n: number | null) => (n == null ? "—" : n.toLocaleString("ar-EG"));

export default async function ChannelsTop({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const [rows, sp] = await Promise.all([channelDirectory().catch(() => []), searchParams]);
  const topic = typeof sp.t === "string" ? sp.t : "";
  const shown = (topic ? rows.filter((r) => r.topic === topic) : rows).slice(0, 100);
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-2xl font-extrabold">🏆 ترتيب قنوات تيليجرام العربية</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">
        مرتبة حسب ما يشاهده كل منشور فعلاً، لا حسب عدد المشتركين. الأرقام من الصفحة العامة لكل قناة في آخر 30 يوماً، والقنوات ذات المشاهدات المشبوهة لا تدخل الترتيب.
        القنوات ☑️ أثبت أصحابها ملكيتها في بورصة القنوات.
      </p>
      <section className="mt-5 rounded-2xl border bg-white p-4">
        <p className="mb-2 text-sm font-bold">➕ أضف قناة إلى الترتيب: افحصها مجاناً</p>
        <AuditForm />
      </section>
      <nav aria-label="المواضيع" className="mt-5 flex flex-wrap gap-2 text-xs font-bold">
        <Link href="/channels/top" className={`rounded-full px-3 py-1 ring-1 ${!topic ? "bg-slate-900 text-white ring-slate-900" : "bg-white ring-slate-200"}`}>الكل</Link>
        {TOPICS.map((t) => (
          <Link key={t.id} href={`/channels/top?t=${t.id}`} className={`rounded-full px-3 py-1 ring-1 ${topic === t.id ? "bg-slate-900 text-white ring-slate-900" : "bg-white ring-slate-200"}`}>{t.label}</Link>
        ))}
      </nav>
      {shown.length === 0 ? (
        <p className="mt-6 rounded-2xl bg-slate-50 p-4 text-sm text-slate-600 ring-1 ring-slate-200">لا قنوات في هذا القسم بعد. افحص قناتك لتظهر هنا.</p>
      ) : (
        <ol className="mt-5 space-y-2">
          {shown.map((r, i) => (
            <li key={r.username} className="flex items-start gap-3 rounded-2xl bg-white p-3 ring-1 ring-slate-200">
              <span className="w-7 shrink-0 text-center text-lg font-extrabold text-slate-400">{i + 1}</span>
              <div className="min-w-0 flex-1">
                <p className="truncate font-extrabold">{r.verified ? "☑️ " : ""}{r.title} <a dir="ltr" className="text-sm font-normal text-sky-700" href={`https://t.me/${r.username}`} target="_blank" rel="noopener noreferrer">@{r.username}</a></p>
                <p className="text-xs text-slate-500">مشاهدات المنشور {fmt(r.medianViews)} · مشتركون {fmt(r.subscribers)} · وصول {r.reachPct ?? "—"}% ({GRADE_LABEL[r.grade]})</p>
                <div className="mt-1 flex gap-3 text-xs font-bold">
                  <Link href={`/channel-audit/${r.username}`} className="text-slate-700 hover:underline">التقرير</Link>
                  {r.listed && <Link href={`/channels?channel=${r.username}`} className="text-amber-700 hover:underline">أعلن فيها بضمان</Link>}
                </div>
              </div>
            </li>
          ))}
        </ol>
      )}
      <section className="mt-8 rounded-2xl border border-amber-200 bg-amber-50 p-4">
        <p className="font-extrabold">صاحب قناة؟</p>
        <p className="mt-1 text-sm text-slate-700">اعرض قناتك في بورصة القنوات مجاناً لتصلك طلبات إعلان مدفوعة مسبقاً، ووثّقها ☑️ لتتقدم في الترتيب. ضع بطاقة أرقامك في وصف قناتك ليثق بها المعلنون.</p>
        <div className="mt-2 flex flex-wrap gap-2 text-sm font-bold">
          <Link href="/channels#join" className="rounded-xl bg-amber-500 px-3 py-2 text-white">اعرض قناتك</Link>
          <Link href="/channel-audit" className="rounded-xl border bg-white px-3 py-2">افحص قناة</Link>
        </div>
      </section>
    </main>
  );
}
