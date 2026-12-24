import type { Metadata } from "next";
import Link from "next/link";
import AdSlot from "@/components/AdSlot";
import ShareRow from "@/components/ShareRow";
import ExploreMore from "@/components/ExploreMore";
import RamadanStreakCta from "@/components/RamadanStreakCta";
import { PRAYER_CITIES } from "@/lib/prayerCities";
import { daysUntil, nextRamadan } from "@/lib/ramadan";
import { SITE_URL } from "@/lib/siteUrl";

export const revalidate = 21600;

const SITE = SITE_URL;
const PATH = "/ramadan";
const { hijriYear } = nextRamadan();

export const metadata: Metadata = {
  title: `إمساكية رمضان ${hijriYear} لكل المدن العربية: السحور والإفطار`,
  description: `إمساكية رمضان ${hijriYear}: موعد الإمساك والفجر والإفطار وعدد ساعات الصيام يوماً بيوم لأكثر من 45 مدينة عربية، مع سلسلة صيام يومية وختمة جماعية على تيليجرام.`,
  keywords: ["إمساكية رمضان", `رمضان ${hijriYear}`, "موعد الإفطار", "موعد السحور", "ساعات الصيام", "شام AI"],
  alternates: { canonical: `${SITE}${PATH}` },
  openGraph: {
    title: `إمساكية رمضان ${hijriYear} | شام AI`,
    description: "السحور والإفطار وساعات الصيام يوماً بيوم لمدن عربية.",
    url: `${SITE}${PATH}`,
    locale: "ar_AR",
    type: "website",
    images: [{ url: `${SITE}/og/cover.jpg`, width: 1200, height: 630 }],
  },
};

export default function RamadanHubPage() {
  const { days } = nextRamadan();
  const left = days.length ? daysUntil(days[0]) : 0;
  const byCountry = PRAYER_CITIES.reduce<Record<string, typeof PRAYER_CITIES>>((acc, c) => {
    (acc[c.countryAr] ||= []).push(c);
    return acc;
  }, {});
  const first = days[0] ? new Intl.DateTimeFormat("ar-EG", { timeZone: "UTC", weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(days[0]) : "";
  return (
    <>
      <main className="mx-auto max-w-2xl px-4 py-8" dir="rtl" lang="ar">
        <nav className="mb-5 text-sm text-slate-500" aria-label="مسار التنقل">
          <Link href="/" className="hover:text-slate-800">الرئيسة</Link> / <span className="font-semibold text-slate-800">إمساكية رمضان</span>
        </nav>
        <h1 className="mb-2 text-2xl font-extrabold text-slate-900">إمساكية رمضان {hijriYear}</h1>
        <p className="mb-4 text-sm leading-7 text-slate-700">
          {left > 0 ? <>بقي <b>{left}</b> يوماً على رمضان. </> : <>رمضان مبارك. </>}
          أول أيامه بحسب تقويم أم القرى {first}، وقد يتقدم أو يتأخر يوماً في بلدك حسب رؤية الهلال. اختر مدينتك لترى الإمساك والفجر والإفطار وعدد ساعات الصيام لكل يوم.
        </p>
        <RamadanStreakCta />
        {Object.entries(byCountry).map(([country, cities]) => (
          <section key={country} className="mb-6">
            <h2 className="mb-2 text-sm font-extrabold text-slate-800">{country}</h2>
            <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {cities.map((c) => (
                <li key={c.slug}>
                  <Link href={`/ramadan/${c.slug}`} className="block rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-bold text-indigo-800 hover:border-indigo-300">
                    إمساكية {c.nameAr}
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
        <AdSlot position="in-content" label="أسفل دليل إمساكية رمضان" />
      </main>
      <ShareRow />
      <ExploreMore from="prayer" />
    </>
  );
}
