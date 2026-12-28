import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import AdSlot from "@/components/AdSlot";
import ShareRow from "@/components/ShareRow";
import ExploreMore from "@/components/ExploreMore";
import RamadanStreakCta from "@/components/RamadanStreakCta";
import { PRAYER_CITIES, getPrayerCity } from "@/lib/prayerCities";
import { IMSAK_MIN, dateLabel, daysUntil, hoursLabel, nextRamadan, ramadanTimetable } from "@/lib/ramadan";
import { SITE_URL } from "@/lib/siteUrl";

export const revalidate = 21600;
const SITE = SITE_URL;
type Params = { city: string };

export function generateStaticParams() {
  return PRAYER_CITIES.map((c) => ({ city: c.slug }));
}

export async function generateMetadata(props: { params: Promise<Params> }): Promise<Metadata> {
  const city = getPrayerCity((await props.params).city);
  if (!city) return { title: "إمساكية رمضان" };
  const { hijriYear } = nextRamadan();
  const title = `إمساكية رمضان ${hijriYear} في ${city.nameAr}: موعد السحور والإفطار`;
  const description = `إمساكية رمضان ${hijriYear} في ${city.nameAr} (${city.countryAr}): الإمساك والفجر والمغرب (الإفطار) وعدد ساعات الصيام لكل يوم، بطريقة ${city.methodLabel}.`;
  return {
    title,
    description,
    alternates: { canonical: `${SITE}/ramadan/${city.slug}` },
    openGraph: { title, description, url: `${SITE}/ramadan/${city.slug}`, locale: "ar_AR", type: "website", images: [{ url: `${SITE}/og/cover.jpg`, width: 1200, height: 630 }] },
  };
}

export default async function RamadanCityPage(props: { params: Promise<Params> }) {
  const city = getPrayerCity((await props.params).city);
  if (!city) notFound();
  const { hijriYear, days } = nextRamadan();
  const rows = ramadanTimetable(city, days);
  const left = days.length ? daysUntil(days[0]) : 0;
  const todayKey = new Intl.DateTimeFormat("en-CA", { timeZone: city.tz }).format(new Date());
  const keyOf = (d: Date) => new Intl.DateTimeFormat("en-CA", { timeZone: "UTC" }).format(d);
  const longest = rows.reduce((a, r) => Math.max(a, r.fastMinutes), 0);
  const shortest = rows.reduce((a, r) => Math.min(a, r.fastMinutes), Infinity);
  const neighbors = PRAYER_CITIES.filter((c) => c.countryAr === city.countryAr && c.slug !== city.slug).slice(0, 6);
  const faq = {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: rows.length
      ? [
          { "@type": "Question", name: `متى يبدأ رمضان ${hijriYear} في ${city.nameAr}؟`, acceptedAnswer: { "@type": "Answer", text: `بحسب تقويم أم القرى يوافق أول رمضان ${dateLabel(rows[0].date, "UTC")}، والموعد الرسمي في ${city.countryAr} يُعلن بعد رؤية الهلال وقد يختلف يوماً.` } },
          { "@type": "Question", name: `كم ساعة الصيام في ${city.nameAr}؟`, acceptedAnswer: { "@type": "Answer", text: `من الإمساك إلى المغرب بين ${hoursLabel(shortest)} و${hoursLabel(longest)} خلال الشهر.` } },
          { "@type": "Question", name: `ما موعد الإفطار في ${city.nameAr} أول يوم من رمضان؟`, acceptedAnswer: { "@type": "Answer", text: `المغرب في ${city.nameAr} أول يوم من رمضان نحو الساعة ${rows[0].maghrib}، والإمساك ${rows[0].imsak}.` } },
        ]
      : [],
  };

  return (
    <>
      {rows.length > 0 && <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(faq) }} />}
      <main className="mx-auto max-w-2xl px-4 py-8" dir="rtl" lang="ar">
        <nav className="mb-5 text-sm text-slate-500" aria-label="مسار التنقل">
          <Link href="/" className="hover:text-slate-800">الرئيسة</Link> / <Link href="/ramadan" className="hover:text-slate-800">إمساكية رمضان</Link> / <span className="font-semibold text-slate-800">{city.nameAr}</span>
        </nav>
        <h1 className="mb-1 text-2xl font-extrabold text-slate-900">إمساكية رمضان {hijriYear} في {city.nameAr}</h1>
        <p className="mb-4 text-sm leading-7 text-slate-700">
          {left > 0 ? <>بقي <b>{left}</b> يوماً على رمضان. </> : null}
          {city.countryAr} · طريقة {city.methodLabel}. الإمساك قبل الفجر بـ{IMSAK_MIN} دقائق، والإفطار مع أذان المغرب. ساعات الصيام هنا بين {hoursLabel(shortest)} و{hoursLabel(longest)}.
        </p>
        <RamadanStreakCta city={city.nameAr} />
        <div className="mb-6 overflow-x-auto rounded-2xl border border-slate-200 bg-white">
          <table className="w-full text-center text-sm">
            <thead className="bg-slate-50 text-xs text-slate-600">
              <tr><th className="px-2 py-2">اليوم</th><th className="px-2 py-2">التاريخ</th><th className="px-2 py-2">الإمساك</th><th className="px-2 py-2">الفجر</th><th className="px-2 py-2">الإفطار</th><th className="px-2 py-2">الصيام</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((r) => (
                <tr key={r.n} className={keyOf(r.date) === todayKey ? "bg-emerald-50 font-bold" : undefined}>
                  <td className="px-2 py-2">{r.n}</td>
                  <td className="px-2 py-2 whitespace-nowrap">{dateLabel(r.date, "UTC")}</td>
                  <td className="px-2 py-2 font-mono">{r.imsak}</td>
                  <td className="px-2 py-2 font-mono">{r.fajr}</td>
                  <td className="px-2 py-2 font-mono font-bold text-emerald-800">{r.maghrib}</td>
                  <td className="px-2 py-2 whitespace-nowrap text-xs">{hoursLabel(r.fastMinutes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mb-6">
          <AdSlot position="in-content" label={`تحت إمساكية ${city.nameAr}`} />
        </div>
        <p className="mb-6 text-sm">
          <Link href={`/prayer-times/${city.slug}`} className="font-bold text-indigo-800 hover:underline">مواقيت الصلاة اليوم في {city.nameAr} ←</Link>
        </p>
        {neighbors.length > 0 && (
          <aside className="mb-6 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <h2 className="mb-2 text-sm font-extrabold">إمساكية مدن أخرى في {city.countryAr}</h2>
            <ul className="flex flex-wrap gap-3 text-sm font-bold text-indigo-800">
              {neighbors.map((n) => <li key={n.slug}><Link href={`/ramadan/${n.slug}`} className="hover:underline">{n.nameAr}</Link></li>)}
            </ul>
          </aside>
        )}
        <p className="mb-6 text-xs leading-6 text-slate-500">
          الحساب فلكي من إحداثيات المدينة، وأول الشهر وفق تقويم أم القرى. اتبع إعلان بلدك لرؤية الهلال وإمساكية مسجدك عند الاختلاف.
        </p>
      </main>
      <ShareRow />
      <ExploreMore from="prayer" />
    </>
  );
}
