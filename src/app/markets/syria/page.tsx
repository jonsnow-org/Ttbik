import type { Metadata } from "next";
import { SITE_URL } from "@/lib/siteUrl";
import { sypBoard } from "@/lib/local/crowd";
import { officialSyp } from "@/lib/local/official";
import { CityLinks, LocalAdCta, LocalSections } from "@/components/local/LocalNav";
import SypBoard from "./SypBoard";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "سعر الدولار في سوريا اليوم حسب المدينة: من بلاغات الناس",
  description: "سعر صرف الدولار مقابل الليرة السورية الجديدة في دمشق وحلب وحمص وإدلب وباقي المدن، من بلاغات الزوار اليوم، مع السعر الرسمي المرجعي.",
  alternates: { canonical: `${SITE_URL}/markets/syria` },
};

export default async function SypIndex() {
  const [board, official] = await Promise.all([sypBoard().catch(() => []), officialSyp()]);
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-2xl font-extrabold text-slate-900">💵 سعر الدولار في المدن السورية اليوم</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">ما يبلّغ عنه الناس من أسعار السوق في كل مدينة، بالليرة الجديدة، بجانب السعر الرسمي المرجعي.</p>
      <SypBoard board={board} official={official} />
      <LocalAdCta />
      <CityLinks base="/markets/syria" />
      <LocalSections />
    </main>
  );
}
