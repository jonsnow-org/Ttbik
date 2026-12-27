"use client";

import { toWesternDigits } from "@/lib/numberInput";
import { useMemo, useState } from "react";
import { Card, Result, Seg } from "./EnUi";

const H_MONTHS = ["Muharram", "Safar", "Rabi al-Awwal", "Rabi al-Thani", "Jumada al-Ula", "Jumada al-Akhirah", "Rajab", "Shaban", "Ramadan", "Shawwal", "Dhu al-Qadah", "Dhu al-Hijjah"];
const fmtH = new Intl.DateTimeFormat("en-u-ca-islamic-umalqura", { day: "numeric", month: "numeric", year: "numeric", timeZone: "UTC" });

/** Umm al-Qura parts (year, month 1-12, day) of a UTC date. */
export function hijriParts(d: Date): [number, number, number] {
  const p = fmtH.formatToParts(d);
  const n = (t: string) => Number(p.find((x) => x.type === t)?.value.replace(/\D/g, ""));
  return [n("year"), n("month"), n("day")];
}
/** Gregorian date of a Hijri (Umm al-Qura) date, or null when that day does not exist. */
export function fromHijri(y: number, m: number, d: number): Date | null {
  const approx = Date.UTC(622, 6, 16) + ((y - 1) * 354.36707 + (m - 1) * 29.530589 + (d - 1)) * 86400000;
  for (let off = -40; off <= 40; off++) {
    const t = new Date(approx + off * 86400000);
    const [hy, hm, hd] = hijriParts(t);
    if (hy === y && hm === m && hd === d) return t;
  }
  return null;
}

export default function EnHijri() {
  const today = new Date();
  const [dir, setDir] = useState<"g2h" | "h2g">("g2h");
  const [g, setG] = useState(today.toISOString().slice(0, 10));
  const [t0] = useState(() => hijriParts(new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()))));
  const [hy, setHy] = useState(String(t0[0]));
  const [hm, setHm] = useState(String(t0[1]));
  const [hd, setHd] = useState(String(t0[2]));
  const out = useMemo(() => {
    if (dir === "g2h") {
      const [y, m, d] = g.split("-").map(Number);
      if (!y || !m || !d) return "—";
      const [a, b, c] = hijriParts(new Date(Date.UTC(y, m - 1, d)));
      return `${c} ${H_MONTHS[b - 1]} ${a} AH`;
    }
    const r = fromHijri(Number(hy), Number(hm), Number(hd));
    return r ? r.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }) : "That day does not exist in this month";
  }, [dir, g, hy, hm, hd]);
  const inp = "mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-base font-normal";
  return (
    <Card>
      <Seg value={dir} set={setDir} options={[["g2h", "Gregorian → Hijri"], ["h2g", "Hijri → Gregorian"]]} />
      {dir === "g2h" ? (
        <label className="block text-sm font-bold text-slate-700">Gregorian date<input type="date" value={g} onChange={(e) => setG(e.target.value)} className={inp} /></label>
      ) : (
        <div className="grid grid-cols-3 gap-2">
          <label className="block text-sm font-bold text-slate-700">Day<input value={hd} onChange={(e) => setHd(toWesternDigits(e.target.value))} inputMode="numeric" className={inp} /></label>
          <label className="block text-sm font-bold text-slate-700">Month
            <select value={hm} onChange={(e) => setHm(e.target.value)} className={inp}>{H_MONTHS.map((n, i) => <option key={n} value={i + 1}>{n}</option>)}</select>
          </label>
          <label className="block text-sm font-bold text-slate-700">Year (AH)<input value={hy} onChange={(e) => setHy(toWesternDigits(e.target.value))} inputMode="numeric" className={inp} /></label>
        </div>
      )}
      <Result label={dir === "g2h" ? "Hijri date (Umm al-Qura)" : "Gregorian date"} value={out} />
      <p className="text-xs text-slate-500">Uses the Umm al-Qura calendar. The start of a month announced by moon sighting in your country can differ by one day.</p>
    </Card>
  );
}
