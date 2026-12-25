import type { Metadata } from "next";
import { SITE_URL } from "@/lib/siteUrl";
import { openBloodRequests } from "@/lib/local/bloodBoard";
import { CityLinks, LocalSections } from "@/components/local/LocalNav";
import BloodBoard from "./BloodBoard";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "نبض: طلبات التبرع بالدم في سوريا الآن",
  description: "طلبات تبرع بالدم مفتوحة الآن في المدن السورية حسب الفصيلة والمشفى. سجّل متبرعاً ليصلك إشعار حين يحتاج أحد قريب منك فصيلتك.",
  alternates: { canonical: `${SITE_URL}/blood` },
};

export default async function BloodIndex() {
  const { items, donors, bot } = await openBloodRequests().catch(() => ({ items: [], donors: 0, bot: "" }));
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-2xl font-extrabold text-slate-900">🩸 نبض: طلبات التبرع بالدم الآن</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">طلبات حقيقية من بنك دم «نبض» في بوتنا الطبي. شارك الصفحة في مجموعات مدينتك، فقد يكون المتبرع بينهم.</p>
      <BloodBoard items={items} bot={bot} donors={donors} />
      <CityLinks base="/blood" />
      <LocalSections />
    </main>
  );
}
