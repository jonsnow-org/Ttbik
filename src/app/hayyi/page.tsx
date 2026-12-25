import type { Metadata } from "next";
import Link from "next/link";
import { SITE_URL } from "@/lib/siteUrl";
import { SYRIA_CITIES } from "@/lib/local/syriaCities";
import { servicesActivity } from "@/lib/local/crowd";
import { LocalAdCta, LocalSections } from "@/components/local/LocalNav";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "حيّي: هل الكهرباء والماء والإنترنت تعمل الآن في حيّك؟",
  description: "لوحة حيّة لكل مدينة سورية يبلّغ فيها السكان عن الكهرباء والماء والإنترنت في أحيائهم الآن، مع محلات وخدمات المدينة. مجاناً وبلا تسجيل.",
  alternates: { canonical: `${SITE_URL}/hayyi` },
};

export default async function HayyiIndex() {
  const activity = await servicesActivity().catch(() => ({} as Record<string, number>));
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-2xl font-extrabold text-slate-900">🏘 حيّي</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">
        هل وصلت الكهرباء إلى حيّك؟ هل عاد الماء أو الإنترنت؟ اختر مدينتك وشاهد ما يبلّغ عنه جيرانك الآن، وأضف بلاغك بضغطة واحدة.
        كل ما في اللوحة بلاغات من السكان، وليست جداول رسمية.
      </p>
      <ul className="mt-6 grid gap-3 sm:grid-cols-3">
        {SYRIA_CITIES.map((c) => (
          <li key={c.slug}>
            <Link href={`/hayyi/${c.slug}`} className="block rounded-2xl bg-white p-4 shadow-sm ring-1 ring-slate-200 hover:shadow-md">
              <span className="font-extrabold text-slate-900">{c.nameAr}</span>
              <span className="mt-1 block text-xs text-slate-500">{activity[c.slug] ? `${activity[c.slug]} بلاغ في آخر 12 ساعة` : "كن أول من يبلّغ"}</span>
            </Link>
          </li>
        ))}
      </ul>
      <section className="mt-6 rounded-2xl bg-slate-50 p-4 text-sm leading-7 text-slate-700 ring-1 ring-slate-200">
        <p className="font-bold">كيف تعمل اللوحة؟</p>
        <p>كل زائر يبلّغ عن حيّه: الخدمة تعمل أو مقطوعة الآن. حين تختلف البلاغات خلال ساعة ونصف يُعرض رأي الأغلبية، ويظهر وقت آخر بلاغ بجانب كل خدمة.
          اللوحة للخدمات فقط، ولا تقبل أي معلومات أمنية.</p>
      </section>
      <LocalAdCta />
      <LocalSections />
    </main>
  );
}
