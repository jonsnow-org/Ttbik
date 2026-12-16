"use client";
import { useEffect, useState } from "react";

// 🤖 Monitoring view only (owner 2026-12-17): every approval the bots used to ask the owner for is now decided automatically;
// this page shows what was decided and why. Nothing here waits for the owner.
type Row = { id: number; at: string; bot: string; kind: string; ref: string; verdict: string; reasons: string[]; meta: Record<string, unknown> | null };
type Stat = { bot: string; verdict: string; n: number };

const BOT_AR: Record<string, string> = { match: "التعارف والزواج", ads: "الإعلانات", jobs: "فرص العمل", media: "الوسائط", orders: "الطلبات المدفوعة" };
const VERDICT_AR: Record<string, string> = { approve: "✅ قبول", reject: "⛔ رفض", retry: "⏳ إعادة فحص آلية", error: "⚠️ عطل مؤقت" };
const KIND_AR: Record<string, string> = {
  profile: "ملف شخصي", profile_photo: "صورة ملف", profile_voice: "تعريف صوتي", verify_badge: "شارة التوثيق",
  withdrawal: "سحب", bot_purchase: "شراء بوت", job_posting: "وظيفة", store_listing: "منتج", store_wanted: "طلب شراء",
  feed_post: "منشور", report: "بلاغ", usdt_order: "طلب USDT",
};

export default function AutoDecisionsPage() {
  const [rows, setRows] = useState<Row[]>([]);
  const [stats, setStats] = useState<Stat[]>([]);
  const [bot, setBot] = useState("");
  const [verdict, setVerdict] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    const qs = new URLSearchParams({ limit: "200", ...(bot ? { bot } : {}), ...(verdict ? { verdict } : {}) });
    fetch(`/api/admin/auto-decisions?${qs}`, { cache: "no-store" })
      .then((r) => r.json())
      .then((d) => { setRows(d.rows || []); setStats(d.stats || []); setErr(d.ok ? "" : d.error || "تعذّر التحميل"); })
      .catch((e) => setErr(String(e)));
  }, [bot, verdict]);
  const bots = Array.from(new Set(stats.map((s) => s.bot)));
  return (
    <main dir="rtl" className="mx-auto max-w-5xl p-4 text-sm">
      <h1 className="text-xl font-bold">🤖 القرارات الآلية</h1>
      <p className="mt-1 text-slate-600">كل موافقات البوتات تُتخذ آلياً الآن. هذه الصفحة للمتابعة فقط، ولا شيء ينتظر قرارك.</p>
      <section className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {bots.map((b) => (
          <div key={b} className="rounded-xl border p-3">
            <div className="font-semibold">{BOT_AR[b] || b}</div>
            {stats.filter((s) => s.bot === b).map((s) => <div key={s.verdict} className="text-slate-700">{VERDICT_AR[s.verdict] || s.verdict}: {s.n}</div>)}
          </div>
        ))}
      </section>
      <div className="mt-4 flex gap-2">
        <select value={bot} onChange={(e) => setBot(e.target.value)} className="rounded border px-2 py-1">
          <option value="">كل البوتات</option>
          {Object.entries(BOT_AR).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select value={verdict} onChange={(e) => setVerdict(e.target.value)} className="rounded border px-2 py-1">
          <option value="">كل القرارات</option>
          {Object.entries(VERDICT_AR).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {err && <p className="mt-3 text-red-600">{err}</p>}
      <table className="mt-3 w-full border-collapse">
        <thead><tr className="border-b text-right"><th className="p-1">الوقت</th><th className="p-1">البوت</th><th className="p-1">النوع</th><th className="p-1">القرار</th><th className="p-1">السبب</th><th className="p-1">المرجع</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="border-b align-top">
              <td className="p-1 whitespace-nowrap">{new Date(r.at).toLocaleString("ar", { timeZone: "Europe/Istanbul" })}</td>
              <td className="p-1">{BOT_AR[r.bot] || r.bot}</td>
              <td className="p-1">{KIND_AR[r.kind] || r.kind}</td>
              <td className="p-1 whitespace-nowrap">{VERDICT_AR[r.verdict] || r.verdict}</td>
              <td className="p-1">{r.reasons.join("، ") || "—"}</td>
              <td className="p-1 font-mono text-xs">{r.ref.slice(-10)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
