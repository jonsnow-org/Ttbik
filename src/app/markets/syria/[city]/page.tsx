import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { SITE_URL } from "@/lib/siteUrl";
import { syriaCity } from "@/lib/local/syriaCities";
import { sypBoard } from "@/lib/local/crowd";
import { officialSyp } from "@/lib/local/official";
import { CityLinks, LocalAdCta, LocalSections } from "@/components/local/LocalNav";
import SypBoard from "../SypBoard";

export const dynamic = "force-dynamic";
type P = { params: Promise<{ city: string }> };

export async function generateMetadata({ params }: P): Promise<Metadata> {
  const c = syriaCity((await params).city);
  if (!c) return { title: "مدينة غير موجودة", robots: { index: false } };
  return {
    title: `سعر الدولار في ${c.nameAr} اليوم: من بلاغات الناس`,
    description: `سعر صرف الدولار مقابل الليرة السورية الجديدة في ${c.nameAr} اليوم كما يبلّغ عنه السكان، مع السعر الرسمي المرجعي.`,
    alternates: { canonical: `${SITE_URL}/markets/syria/${c.slug}` },
  };
}

export default async function SypCityPage({ params }: P) {
  const c = syriaCity((await params).city);
  if (!c) notFound();
  const [board, official] = await Promise.all([sypBoard().catch(() => []), officialSyp()]);
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <p className="text-xs text-slate-500"><Link href="/markets/syria" className="hover:underline">سعر الدولار في سوريا</Link> / {c.nameAr}</p>
      <h1 className="mt-1 text-2xl font-extrabold text-slate-900">💵 سعر الدولار في {c.nameAr} اليوم</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">سعر السوق كما يبلّغ عنه سكان {c.nameAr}، بالليرة الجديدة.</p>
      <SypBoard board={board} official={official} focus={c.slug} />
      <LocalAdCta cityName={c.nameAr} />
      <CityLinks base="/markets/syria" current={c.slug} />
      <LocalSections city={c.slug} />
    </main>
  );
}
