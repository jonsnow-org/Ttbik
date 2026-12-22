"use client";

import { useCallback, useEffect, useState } from "react";
import AdminChannelDeals from "@/components/channels/AdminChannelDeals";
import AdminKhatma from "@/components/khatma/AdminKhatma";

type Row = {
  code: string; kind: string; placement: string; title: string; targetUrl: string; bannerUrl: string; price: number; days: number;
  paymentStatus: string; adStatus: string; createdAt: string; endsAt: string | null; waitingHours: number | null; late: boolean;
  views: number; clicks: number; ctr: number; reportUrl: string;
};
type Commissions = {
  days: number; tasks: number; consistent: boolean; totals: Record<string, number>;
  supervisors: { botId: string; ownerId: string; active: boolean; ready: number; pending: number; earned30d: number; tasks30d: number }[];
};
type MoneySummary = {
  days: number;
  byVia: { via: string; count: number; usd: number; unproven: number; whereItSits: string }[];
  unprovenRefs: { product: string; ref: string; usd: number }[];
  paidWithoutRecord: { code: string; usd: number }[];
};
type Data = {
  slaHours: number;
  automaticReview: boolean;
  stats: { queue: number; late: number; active: number; awaitingPayment: number; paidUsd: number };
  ads: Row[];
};
const SPLIT_LABEL: Record<string, string> = {
  AD_PAYMENT: "صرف المعلنين", TASK_REWARD: "مكافآت المشاهدين (50%)", CREATOR_EARNING_PENDING: "عمولة المشرفين (20%)",
  REFERRAL_COMMISSION: "عمولة الإحالة (5%)", REFERRAL_B2B_COMMISSION: "إحالة بوتات", PLATFORM_PROFIT: "ربح المنصة",
  OWNER_WITHDRAWAL: "سحوبات المشرفين", AD_REFUND: "استرداد للمعلنين",
};
const PAYMENT_LABEL: Record<string, string> = {
  usdt_chain: "USDT · تحويل مباشر على الشبكة",
  nowpayments: "NOWPayments",
  stars: "نجوم تيليجرام",
  admin_manual: "تأكيد إداري دون إثبات",
};
const PAYMENT_STATUS: Record<string, string> = { PAID: "مدفوع", PENDING: "بانتظار الدفع", PENDING_PAYMENT: "بانتظار الدفع", REFUND_REVIEW: "بانتظار مراجعة الاسترداد" };
const AD_STATUS: Record<string, string> = {
  PENDING_APPROVAL: "بانتظار الفحص", ACTIVE: "نشط", PENDING_PAYMENT: "بانتظار الدفع",
  EXPIRED: "منتهٍ", REJECTED: "مرفوض", PAUSED: "متوقف",
};
const TABS = [["PENDING_APPROVAL", "🕒 بانتظار الفحص"], ["ACTIVE", "✅ نشط"], ["PENDING_PAYMENT", "💳 بانتظار الدفع"], ["ALL", "الكل"]] as const;

export default function PromoModeration() {
  const [d, setD] = useState<Data | null>(null);
  const [tab, setTab] = useState<string>("PENDING_APPROVAL");
  const [msg, setMsg] = useState("");
  const [c, setC] = useState<Commissions | null>(null);
  const [money, setMoney] = useState<MoneySummary | null>(null);
  const [moneyError, setMoneyError] = useState("");
  const [loadingMoney, setLoadingMoney] = useState(true);

  const load = useCallback(() => {
    fetch("/api/admin/ads", { cache: "no-store" })
      .then(async (r) => {
        const data = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(data.error || "تعذّر تحميل الإعلانات");
        setD(data);
      })
      .catch((e) => setMsg(String(e?.message || "تعذّر تحميل الإعلانات")));
    fetch("/api/admin/promo-commissions", { cache: "no-store" })
      .then((r) => r.json()).then(setC).catch(() => null);
    fetch("/api/admin/money?days=365", { cache: "no-store" })
      .then(async (r) => {
        const data = await r.json().catch(() => ({}));
        if (!r.ok || data.error) throw new Error(data.error || "تعذّر تحميل دفتر التحصيل");
        setMoney(data);
        setMoneyError("");
      })
      .catch((e) => setMoneyError(String(e?.message || "تعذّر تحميل دفتر التحصيل")))
      .finally(() => setLoadingMoney(false));
  }, []);

  useEffect(() => {
    load();
    const interval = setInterval(load, 20000);
    return () => clearInterval(interval);
  }, [load]);

  async function act(code: string, action: string) {
    const labels: Record<string, string> = {
      confirm_paid: "توثيق الدفع بهاش معاملة (يُتحقق منه على السلسلة)",
      owner_free: "تفعيل مجاني (إعلانك أنت، لا يُحسب إيرادًا)",
      activate: "التفعيل اليدوي الاستثنائي",
      reject: "رفض الإعلان",
    };
    if (!window.confirm(`${labels[action] || action} · ${code}؟`)) return;
    let proof = "";
    if (action === "confirm_paid") {
      proof = (window.prompt("ألصق هاش معاملة USDT (TRC20) التي وصلت إلى محفظتك") || "").trim();
      if (!proof) { setMsg("لا يُوثَّق دفع بلا هاش معاملة."); return; }
    }
    try {
      const r = await fetch("/api/admin/ads", {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code, action, proof }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || j.error) throw new Error(j.error || "تعذّر تنفيذ الإجراء");
      setMsg(j.review === "approved" ? "تم الفحص والتفعيل آلياً." : j.review === "held" ? "الدفع موثق؛ الإعلان قيد إعادة الفحص الآلي." : "تم تنفيذ الإجراء.");
      load();
    } catch (e) {
      setMsg(String(e instanceof Error ? e.message : "تعذّر تنفيذ الإجراء"));
    }
  }

  const rows = (d?.ads || []).filter((r) => tab === "ALL" || r.adStatus === tab);
  const missingAmount = (money?.paidWithoutRecord || []).reduce((sum, r) => sum + Number(r.usd || 0), 0);
  const unprovenBannerRefs = (money?.unprovenRefs || []).filter((r) => r.product === "banner");
  return (
    <main dir="rtl" className="mx-auto min-h-screen max-w-6xl space-y-5 px-3 py-5 sm:p-6">
      <header className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <h1 className="text-xl font-extrabold sm:text-2xl">📣 الترويج والإعلانات</h1>
        <p className="mt-1 text-sm text-slate-600">مراقبة طابور البنرات، قرار الفحص الآلي، سجلات التحصيل والعمولات.</p>
        {d && (
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <span className={d.automaticReview ? "rounded-full bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-800" : "rounded-full bg-amber-50 px-3 py-1 text-xs font-bold text-amber-800"}>
              {d.automaticReview ? "الفحص الآلي مفعّل" : "الفحص الآلي متوقف · الطابور اليدوي"}
            </span>
            <span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-700">إعادة الفحص تلقائياً عند تعذر الوصول</span>
          </div>
        )}
        <p className="mt-3 text-xs leading-6 text-slate-500">
          لا تُرفض عبارات الجذب أو الإيحاء في عنوان البنر وحدها. الرفض يعتمد على قواعد الرابط والاحتيال والمحتوى غير القانوني؛ ورفض إعلان مدفوع يضعه في مراجعة الاسترداد ولا ينفّذ تحويل استرداد تلقائياً.
        </p>
      </header>

      {d && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-5">
          {[
            ["بانتظار الفحص", d.stats.queue],
            [`متأخر أكثر من ${d.slaHours}س`, d.stats.late],
            ["نشط", d.stats.active],
            ["بانتظار الدفع", d.stats.awaitingPayment],
            ["قيمة الطلبات المدفوعة", `$${Number(d.stats.paidUsd).toFixed(2)}`],
          ].map(([k, v]) => (
            <div key={String(k)} className={`rounded-xl border p-3 ${String(k).startsWith("متأخر") && Number(v) > 0 ? "border-red-200 bg-red-50" : "border-slate-200 bg-white"}`}>
              <p className="text-xs text-slate-500">{k}</p><p className="mt-1 text-xl font-bold tabular-nums">{v}</p>
            </div>
          ))}
        </div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-extrabold">💰 دفتر تحصيل أموال الموقع</h2>
            <p className="mt-1 text-xs text-slate-500">آخر 365 يوماً · سجل إثباتات الدفع ومكان التسوية، وليس رصيد المحفظة الحي.</p>
          </div>
          {money && <span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">{money.byVia.reduce((n, x) => n + x.count, 0)} إيصالاً مسجلاً</span>}
        </div>

        {moneyError && <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{moneyError}</p>}
        {loadingMoney && !money ? (
          <p className="mt-3 text-sm text-slate-500">جارٍ تحميل سجل التحصيل...</p>
        ) : money && (
          <>
            <div className="mt-4 grid gap-3 md:grid-cols-2">
              {money.byVia.map((x) => (
                <div key={x.via} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="font-bold text-slate-900">{PAYMENT_LABEL[x.via] || x.via}</h3>
                    <span className="text-lg font-extrabold tabular-nums">${Number(x.usd).toFixed(2)}</span>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">{x.count} إيصال · {x.unproven} دون مرجع إثبات</p>
                  <p className="mt-2 text-sm leading-6 text-slate-700">{x.whereItSits}</p>
                </div>
              ))}
              {money.byVia.length === 0 && <p className="text-sm text-slate-500">لا توجد إيصالات مسجلة في هذه الفترة.</p>}
            </div>

            <div className="mt-4 grid gap-3 md:grid-cols-2">
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3">
                <h3 className="font-bold text-amber-950">إعلانات مدفوعة بلا سجل تحصيل مطابق</h3>
                <p className="mt-1 text-2xl font-extrabold tabular-nums text-amber-950">{money.paidWithoutRecord.length} · ${missingAmount.toFixed(2)}</p>
                {money.paidWithoutRecord.length > 0 && (
                  <div className="mt-2 space-y-1 text-xs text-amber-900">
                    {money.paidWithoutRecord.map((x) => <p key={x.code} className="font-mono">{x.code} · ${Number(x.usd).toFixed(2)}</p>)}
                  </div>
                )}
              </div>
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3">
                <h3 className="font-bold text-amber-950">إيصالات إعلانات دون إثبات دفع</h3>
                <p className="mt-1 text-2xl font-extrabold tabular-nums text-amber-950">{unprovenBannerRefs.length}</p>
                {unprovenBannerRefs.length > 0 && (
                  <div className="mt-2 space-y-1 text-xs text-amber-900">
                    {unprovenBannerRefs.map((x) => <p key={x.ref} className="font-mono">{x.ref} · ${Number(x.usd).toFixed(2)}</p>)}
                  </div>
                )}
              </div>
            </div>
            <p className="mt-3 text-xs leading-6 text-slate-500">
              المقصود بـ«دون إثبات» أن قاعدة البيانات لا تحتوي مرجع معاملة/بوابة دفع؛ لا يثبت ذلك وحده أن المال لم يصل. افحص إيصال المزود أو معاملة الشبكة قبل أي تسوية يدوية.
            </p>
          </>
        )}
      </section>

      {c && (
        <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <h2 className="font-bold">🤝 عمولات شبكة «شاهد واربح» (آخر {c.days} يوماً · {c.tasks} مهمة){c.consistent ? "" : " ⚠️ المدفوع في الفترة يتجاوز صرف المعلنين فيها (قد تكون حملات أقدم، راجع الدفتر)"}</h2>
          <div className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
            {Object.entries(c.totals).map(([k, v]) => <div key={k} className="rounded-lg bg-slate-100 p-2"><p className="text-xs text-slate-500">{SPLIT_LABEL[k] || k}</p><p className="font-bold tabular-nums">${Number(v).toFixed(6)}</p></div>)}
          </div>
          {c.supervisors.length > 0 && (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full min-w-[520px] text-sm">
                <thead><tr className="text-slate-500"><th className="text-right">المشرف (بوت)</th><th>مهام</th><th>عمولة الفترة</th><th>جاهزة</th><th>محجوزة 48س</th></tr></thead>
                <tbody>{c.supervisors.map((x) => <tr key={x.botId} className="border-t"><td className="py-2">{x.ownerId}{x.active ? "" : " (متوقف)"}</td><td className="text-center">{x.tasks30d}</td><td className="text-center">${x.earned30d.toFixed(6)}</td><td className="text-center">${x.ready.toFixed(6)}</td><td className="text-center">${x.pending.toFixed(6)}</td></tr>)}</tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <AdminChannelDeals />
      <AdminKhatma />

      <div className="flex flex-wrap gap-2">
        {TABS.map(([id, label]) => <button key={id} onClick={() => setTab(id)} className={`rounded-full px-3 py-2 text-sm ${tab === id ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}>{label}</button>)}
      </div>
      {msg && <p role="status" className="text-sm text-slate-700">{msg}</p>}

      <div className="space-y-3">
        {rows.map((r) => (
          <article key={r.code} className={`rounded-2xl border bg-white p-3 text-sm shadow-sm sm:p-4 ${r.late ? "border-red-300" : "border-slate-200"}`}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <p className="font-bold">{r.code} · {r.title || "إعلان"} <span className="text-slate-500">({r.kind}/{r.placement})</span></p>
              <p className="font-semibold tabular-nums">${Number(r.price).toFixed(2)} · {r.days} يوم</p>
            </div>
            <div className="mt-2 flex flex-wrap gap-2 text-xs">
              <span className="rounded-full bg-slate-100 px-2 py-1">{PAYMENT_STATUS[r.paymentStatus] || r.paymentStatus}</span>
              <span className="rounded-full bg-slate-100 px-2 py-1">{AD_STATUS[r.adStatus] || r.adStatus}</span>
              {r.waitingHours !== null && <span className="rounded-full bg-amber-50 px-2 py-1 text-amber-800">ينتظر {r.waitingHours} ساعة</span>}
            </div>
            <p className="mt-2 break-all text-xs text-slate-500" dir="ltr">{r.targetUrl}{r.bannerUrl && r.bannerUrl.startsWith("https") ? ` · ${r.bannerUrl}` : ""}</p>
            {(r.adStatus === "ACTIVE" || r.adStatus === "EXPIRED") && <p className="mt-2 text-xs">👁 {r.views} · 🖱 {r.clicks} · {r.ctr}%{r.endsAt ? ` · ينتهي ${r.endsAt.slice(0, 10)}` : ""}</p>}
            <div className="mt-3 flex flex-wrap gap-2">
              {r.paymentStatus !== "PAID" && <button onClick={() => act(r.code, "confirm_paid")} className="rounded-full bg-amber-100 px-3 py-2 text-xs font-semibold text-amber-900">توثيق دفع يدوي بعد التحقق</button>}
              {r.paymentStatus === "PAID" && r.adStatus !== "ACTIVE" && <button onClick={() => act(r.code, "activate")} className="rounded-full bg-emerald-100 px-3 py-2 text-xs font-semibold text-emerald-900">تفعيل يدوي استثنائي</button>}
              {r.adStatus !== "ACTIVE" && r.paymentStatus !== "PAID" && <button onClick={() => act(r.code, "owner_free")} className="rounded-full bg-sky-100 px-3 py-2 text-xs font-semibold text-sky-900">تفعيل مجاني (إعلاني)</button>}
              {r.adStatus !== "REJECTED" && <button onClick={() => act(r.code, "reject")} className="rounded-full bg-red-50 px-3 py-2 text-xs font-semibold text-red-800">رفض الإعلان</button>}
              {r.reportUrl && <button onClick={() => navigator.clipboard.writeText(r.reportUrl).then(() => setMsg("نُسخ رابط تقرير المعلن")).catch(() => setMsg("تعذّر نسخ الرابط"))} className="rounded-full bg-slate-100 px-3 py-2 text-xs">نسخ تقرير المعلن</button>}
            </div>
          </article>
        ))}
        {d && rows.length === 0 && <p className="rounded-xl bg-white p-6 text-center text-sm text-slate-500">لا توجد إعلانات في هذا التصنيف.</p>}
      </div>
    </main>
  );
}
