"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";

type City = { slug: string; nameAr: string };
const inputCls = "min-w-0 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm";

async function send(body: Record<string, unknown>): Promise<{ ok: boolean; error?: string }> {
  const r = await fetch("/api/local/report", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
  if (!r) return { ok: false, error: "تعذّر الاتصال. حاول مرة أخرى." };
  return r.json().catch(() => ({ ok: false, error: "تعذّر الحفظ." }));
}

/** «بلّغ عن سعر الدولار في مدينتك»: buy (required) and sell (optional), in new lira. */
export function SypReportForm({ cities, initialCity }: { cities: City[]; initialCity?: string }) {
  const router = useRouter();
  const [city, setCity] = useState(initialCity || cities[0]?.slug || "");
  const [buy, setBuy] = useState("");
  const [sell, setSell] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="grid gap-2 sm:grid-cols-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        const r = await send({ type: "syp", city, buy, sell });
        setBusy(false);
        setMsg(r.ok ? { ok: true, text: "✅ شكراً، أُضيف بلاغك إلى المتوسط." } : { ok: false, text: r.error || "تعذّر الحفظ." });
        if (r.ok) { setBuy(""); setSell(""); router.refresh(); }
      }}
    >
      <select className={inputCls} value={city} onChange={(e) => setCity(e.target.value)} aria-label="المدينة">
        {cities.map((c) => <option key={c.slug} value={c.slug}>{c.nameAr}</option>)}
      </select>
      <input className={inputCls} inputMode="decimal" dir="ltr" placeholder="سعر الشراء" value={buy} onChange={(e) => setBuy(e.target.value)} aria-label="سعر شراء الدولار بالليرة" required />
      <input className={inputCls} inputMode="decimal" dir="ltr" placeholder="سعر المبيع (اختياري)" value={sell} onChange={(e) => setSell(e.target.value)} aria-label="سعر مبيع الدولار بالليرة" />
      <button disabled={busy} className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-bold text-white disabled:opacity-60">{busy ? "..." : "أرسل البلاغ"}</button>
      {msg && <p className={`text-sm sm:col-span-4 ${msg.ok ? "text-emerald-700" : "text-rose-700"}`}>{msg.text}</p>}
    </form>
  );
}

const KINDS = [
  { id: "power", label: "⚡ الكهرباء" },
  { id: "water", label: "💧 الماء" },
  { id: "internet", label: "🌐 الإنترنت" },
];

/** «حيّي»: is a service on or off right now in my neighbourhood. */
export function ServiceReportForm({ city, areas }: { city: string; areas: string[] }) {
  const router = useRouter();
  const [area, setArea] = useState(areas[0] || "");
  const [kind, setKind] = useState("power");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const go = async (state: "on" | "off") => {
    setBusy(true);
    const r = await send({ type: "service", city, area, kind, state });
    setBusy(false);
    setMsg(r.ok ? { ok: true, text: "✅ شكراً، ظهر بلاغك في لوحة الحي." } : { ok: false, text: r.error || "تعذّر الحفظ." });
    if (r.ok) router.refresh();
  };
  return (
    <div className="grid gap-2">
      <input className={inputCls} list="hayyi-areas" placeholder="اسم الحي، مثل: المزة" value={area} onChange={(e) => setArea(e.target.value)} aria-label="الحي" maxLength={30} />
      <datalist id="hayyi-areas">{areas.map((a) => <option key={a} value={a} />)}</datalist>
      <div className="flex flex-wrap gap-2">
        {KINDS.map((k) => (
          <button type="button" key={k.id} onClick={() => setKind(k.id)} className={`rounded-full px-3 py-1.5 text-sm font-bold ring-1 ${kind === k.id ? "bg-slate-900 text-white ring-slate-900" : "bg-white text-slate-700 ring-slate-300"}`}>{k.label}</button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-2">
        <button type="button" disabled={busy || !area.trim()} onClick={() => go("on")} className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-bold text-white disabled:opacity-60">تعمل الآن</button>
        <button type="button" disabled={busy || !area.trim()} onClick={() => go("off")} className="rounded-xl bg-rose-600 px-4 py-2 text-sm font-bold text-white disabled:opacity-60">مقطوعة الآن</button>
      </div>
      {msg && <p className={`text-sm ${msg.ok ? "text-emerald-700" : "text-rose-700"}`}>{msg.text}</p>}
    </div>
  );
}
