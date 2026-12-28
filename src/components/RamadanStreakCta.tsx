import Link from "next/link";
import { khatmaBotUsername } from "@/lib/khatma/khatma";

// The Ramadan pages lead to the daily-chains bot (STREAK_BOT): its fasting, prayer and reading chains and its group khatma
// are what a Ramadan visitor comes back for every day.
export default async function RamadanStreakCta({ city }: { city?: string }) {
  const u = await khatmaBotUsername().catch(() => "");
  return (
    <aside className="mb-6 rounded-2xl border border-emerald-200 bg-emerald-50 p-4">
      <h2 className="mb-1 text-base font-extrabold text-emerald-900">🔥 لا تكسر سلسلتك في رمضان</h2>
      <p className="mb-3 text-sm leading-7 text-emerald-900">
        سجّل صيامك وصلاتك وقراءتك كل يوم{city ? ` في ${city}` : ""} في بوت السلاسل اليومية، وتابع أيامك المتتالية حتى العيد. ومعه ختمة جماعية لمجموعتك أو عائلتك.
      </p>
      <div className="flex flex-wrap gap-2">
        {u ? (
          <>
            <a className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-bold text-white" href={`https://t.me/${u}?start=ramadan`}>🌙 ابدأ سلسلة رمضان</a>
            <a className="rounded-xl border border-emerald-300 bg-white px-4 py-2 text-sm font-bold text-emerald-900" href={`https://t.me/${u}?startgroup=khatma`}>📖 ختمة جماعية لمجموعتك</a>
          </>
        ) : null}
        <Link className="rounded-xl border border-emerald-300 bg-white px-4 py-2 text-sm font-bold text-emerald-900" href="/khatma">عن الختمة الجماعية</Link>
      </div>
      <div className="mt-4 border-t border-emerald-200 pt-3">
        <h3 className="text-sm font-extrabold text-emerald-900">🏆 مسابقة رمضان لمجموعتك</h3>
        <p className="mt-1 text-sm leading-7 text-emerald-900">جولات أسئلة يومية في جروبك بعد الإفطار، ولوحة صدارة أسبوعية بين كل الجروبات، وجوائز من الرعاة.</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {u ? <a className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-bold text-white" href={`https://t.me/${u}?startgroup=contest`}>➕ أضف المسابقة لجروبك</a> : null}
          <Link className="rounded-xl border border-emerald-300 bg-white px-4 py-2 text-sm font-bold text-emerald-900" href="/contests">لوحة الصدارة</Link>
        </div>
      </div>
      <p className="mt-4 rounded-xl bg-white/70 p-3 text-xs leading-6 text-emerald-900 ring-1 ring-emerald-200">
        📣 شركة أو متجر؟ ارعَ ختمات رمضان أو مسابقاته: اسمك في كل رسالة ختم وكل جولة أسئلة طوال الشهر.{" "}
        <Link className="font-bold underline" href="/khatma#sponsor">رعاية الختمات</Link> · <Link className="font-bold underline" href="/contests#sponsor">رعاية المسابقات</Link>
      </p>
    </aside>
  );
}
