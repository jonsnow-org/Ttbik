import Link from "next/link";
import type { BloodBoardItem } from "@/lib/local/bloodBoard";
import { agoAr } from "@/lib/local/crowdRules";

const TYPES = ["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"];

/** Open blood requests, newest first; the donor answers in the medical bot. */
export default function BloodBoard({ items, bot, donors, cityName }: { items: BloodBoardItem[]; bot: string; donors: number; cityName?: string }) {
  const byType = TYPES.map((t) => ({ t, n: items.filter((i) => i.bloodType.replace(/\s/g, "").toUpperCase() === t).length })).filter((x) => x.n);
  const joinLink = bot ? `https://t.me/${bot}` : "/bots";
  return (
    <>
      <div className="mt-4 flex flex-wrap gap-2 text-sm font-bold">
        <a href={joinLink} className="rounded-xl bg-rose-600 px-4 py-2 text-white">🩸 سجّل متبرعاً</a>
        <a href={joinLink} className="rounded-xl border px-4 py-2 text-slate-800">🆘 اطلب دماً لمريض</a>
      </div>
      <p className="mt-3 text-xs text-slate-500">{donors.toLocaleString("ar-EG")} متبرع مسجل · {items.length} طلب مفتوح{cityName ? ` في ${cityName}` : ""}{byType.length ? ` · ${byType.map((x) => `${x.t}: ${x.n}`).join(" · ")}` : ""}</p>
      {items.length === 0 ? (
        <p className="mt-4 rounded-2xl bg-emerald-50 p-4 text-sm text-emerald-900 ring-1 ring-emerald-200">💚 لا طلبات مفتوحة الآن{cityName ? ` في ${cityName}` : ""}. سجّل متبرعاً ليصلك إشعار حين يحتاج أحد قريب منك فصيلتك.</p>
      ) : (
        <ul className="mt-4 space-y-2">
          {items.map((r) => (
            <li key={r.id} className="rounded-2xl bg-white p-3 ring-1 ring-rose-200">
              <p className="font-extrabold text-rose-800">🩸 {r.bloodType} · {r.units} {r.units > 1 ? "وحدات" : "وحدة"}</p>
              <p className="text-sm text-slate-700">🏥 {r.place}{r.city ? ` · ${r.city.nameAr}` : ""}</p>
              <p className="text-xs text-slate-500">نُشر {agoAr(r.at)} · ينتهي {new Date(r.expiresAt).toLocaleString("ar-EG", { dateStyle: "short", timeStyle: "short", timeZone: "Asia/Damascus" })}</p>
              {r.link && <a href={r.link} className="mt-2 inline-block rounded-xl bg-rose-600 px-3 py-1.5 text-sm font-bold text-white">أستطيع التبرع</a>}
              {r.city && !cityName && <Link href={`/blood/${r.city.slug}`} className="ms-3 text-xs text-slate-500 hover:underline">طلبات {r.city.nameAr}</Link>}
            </li>
          ))}
        </ul>
      )}
      <p className="mt-4 text-xs leading-6 text-slate-500">رقم الهاتف لا يُعرض هنا. حين تضغط «أستطيع التبرع» يفتح بوت «نبض» ويصل ردّك لصاحب الطلب. تبرّع فقط في مشفى أو بنك دم معروف.</p>
    </>
  );
}
