import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { SITE_URL } from "@/lib/siteUrl";
import { syriaCity } from "@/lib/local/syriaCities";
import { openBloodRequests } from "@/lib/local/bloodBoard";
import { CityLinks, LocalSections } from "@/components/local/LocalNav";
import BloodBoard from "../BloodBoard";

export const dynamic = "force-dynamic";
type P = { params: Promise<{ city: string }> };

export async function generateMetadata({ params }: P): Promise<Metadata> {
  const c = syriaCity((await params).city);
  if (!c) return { title: "مدينة غير موجودة", robots: { index: false } };
  return {
    title: `تبرع بالدم في ${c.nameAr}: طلبات مفتوحة الآن`,
    description: `طلبات التبرع بالدم المفتوحة الآن في ${c.nameAr} حسب الفصيلة والمشفى. سجّل متبرعاً ليصلك إشعار حين يحتاج أحد قريب منك فصيلتك.`,
    alternates: { canonical: `${SITE_URL}/blood/${c.slug}` },
  };
}

export default async function BloodCity({ params }: P) {
  const c = syriaCity((await params).city);
  if (!c) notFound();
  const { items, donors, bot } = await openBloodRequests().catch(() => ({ items: [], donors: 0, bot: "" }));
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <p className="text-xs text-slate-500"><Link href="/blood" className="hover:underline">نبض</Link> / {c.nameAr}</p>
      <h1 className="mt-1 text-2xl font-extrabold text-slate-900">🩸 تبرع بالدم في {c.nameAr}</h1>
      <BloodBoard items={items.filter((i) => i.city?.slug === c.slug)} bot={bot} donors={donors} cityName={c.nameAr} />
      <CityLinks base="/blood" current={c.slug} />
      <LocalSections city={c.slug} />
    </main>
  );
}
