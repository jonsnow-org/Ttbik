import { computePrayerTimes } from "./prayerCalc";
import type { PrayerCity } from "./prayerCities";

// Ramadan timetable (إمساكية) for the site's prayer cities. The days of Ramadan come from the Umm al-Qura calendar in Intl;
// the real start in each country follows its own moon sighting, so the pages say the first day may move by one.
const HIJRI = new Intl.DateTimeFormat("en-u-ca-islamic-umalqura", { timeZone: "UTC", year: "numeric", month: "numeric", day: "numeric" });
const DAY_MS = 86_400_000;
/** Minutes of إمساك before Fajr, as most printed timetables show it. */
export const IMSAK_MIN = 10;

function hijriParts(d: Date) {
  const p = Object.fromEntries(HIJRI.formatToParts(d).map((x) => [x.type, x.value]));
  return { year: Number(p.year), month: Number(p.month), day: Number(p.day) };
}

/** The Ramadan that is running now or comes next: its Hijri year and each day as a UTC-noon date, in order. */
export function nextRamadan(now = new Date()): { hijriYear: number; days: Date[] } {
  const start = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), 12);
  const days: Date[] = [];
  let hijriYear = 0;
  for (let i = -31; i < 400; i++) {
    const d = new Date(start + i * DAY_MS);
    const h = hijriParts(d);
    if (h.month === 9) {
      if (!days.length) {
        // a Ramadan that ended before today is the past one; keep looking for the next
        hijriYear = h.year;
      }
      days.push(d);
    } else if (days.length) {
      if (days[days.length - 1].getTime() >= start) break;
      days.length = 0;
    }
  }
  return { hijriYear, days };
}

export type RamadanDay = { n: number; date: Date; imsak: string; fajr: string; maghrib: string; fastMinutes: number };

const clock = (d: Date, tz: string) =>
  new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hour12: false }).format(d);

/** One row per day of Ramadan for this city: إمساك, الفجر, المغرب (الإفطار) and the length of the fast in minutes. */
export function ramadanTimetable(city: PrayerCity, days: Date[]): RamadanDay[] {
  return days.map((date, i) => {
    const t = computePrayerTimes(city, date).times;
    const imsak = new Date(t.fajr.date.getTime() - IMSAK_MIN * 60_000);
    return {
      n: i + 1,
      date,
      imsak: clock(imsak, city.tz),
      fajr: clock(t.fajr.date, city.tz),
      maghrib: clock(t.maghrib.date, city.tz),
      fastMinutes: Math.round((t.maghrib.date.getTime() - imsak.getTime()) / 60_000),
    };
  });
}

export const hoursLabel = (min: number) => `${Math.floor(min / 60)} س ${String(min % 60).padStart(2, "0")} د`;

export const dateLabel = (d: Date, tz: string) =>
  new Intl.DateTimeFormat("ar-EG", { timeZone: tz, weekday: "short", day: "numeric", month: "short" }).format(d);

/** Whole days from now until the first day of Ramadan (0 once it has begun). */
export function daysUntil(first: Date, now = new Date()): number {
  return Math.max(0, Math.ceil((first.getTime() - 12 * 3_600_000 - now.getTime()) / DAY_MS));
}

