"use client";

import { useEffect, useState } from "react";

import { SPONSOR_TOOLS as TOOLS } from "@/lib/sponsorTools";

// Payment order (owner 2026-11-10): USDT TRC20 straight to the owner's wallet first (no KYC, no holds), then the NOWPayments invoice, then Telegram Stars.
// The USDT path is the same one the banner form uses (/api/ads/pay method "usdt": a unique amount matched on-chain by /api/cron/auto-money).
export default function SponsorForm({ initial, en = false }: { initial: string; en?: boolean }) {
  const ar = !en;
  const [placement, setPlacement] = useState(TOOLS.some((t) => t.id === initial) ? initial : "qr-generator");
  const [name, setName] = useState("");
  const [line, setLine] = useState("");
  const [url, setUrl] = useState("");
  const [days, setDays] = useState(30);
  const [code, setCode] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [usdt, setUsdt] = useState<{ amount: string; address: string; expiresInMin: number; manual?: boolean } | null>(null);
  const [paid, setPaid] = useState(false);
  const price = days === 7 ? 15 : days === 15 ? 25 : 40;

  async function save() {
    if (busy) return;
    setBusy(true); setMsg("");
    try {
      const res = await fetch("/api/ads/create", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ kind: "sponsor", placement, altText: name, bannerUrl: line, targetUrl: url, days }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) setMsg(data.error || (ar ? "تعذر الحفظ" : "Could not save"));
      else setCode(data.code);
    } catch { setMsg(ar ? "خطأ في الشبكة" : "Network error"); }
    setBusy(false);
  }

  async function pay(method: "usdt" | "nowpayments" | "stars") {
    setMsg("");
    const res = await fetch("/api/ads/pay", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code, method }) });
    const data = await res.json().catch(() => ({}));
    if (data.invoiceUrl) window.location.href = data.invoiceUrl;
    else if (data.auto && data.amount) setUsdt({ amount: String(data.amount), address: String(data.usdt), expiresInMin: Number(data.expiresInMin) || 0 });
    else if (data.manual && data.usdt) setUsdt({ amount: String(data.amount), address: String(data.usdt), expiresInMin: 0, manual: true });
    else setMsg(data.error || (ar ? "تعذر الدفع" : "Payment failed"));
  }

  async function checkUsdt() {
    const res = await fetch("/api/ads/pay", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code, method: "usdt-check" }) });
    const data = await res.json().catch(() => ({}));
    if (data.paid) { setPaid(true); setUsdt(null); setMsg(ar ? "✅ وصل الدفع. الرعاية قيد المراجعة ثم تظهر." : "✅ Payment received. Your sponsor line is in review."); }
    return Boolean(data.paid);
  }

  // manual transfer (no unique amount available): send the code for review, as the banner form does
  async function sent() {
    const res = await fetch("/api/ads/confirm", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code }) });
    const data = await res.json().catch(() => ({}));
    setMsg(ar ? data.status || data.error || "أُرسل" : res.ok ? "Sent for review. It goes live once the payment is confirmed." : "Code not found.");
  }

  useEffect(() => {
    if (!usdt || usdt.manual || paid) return;
    const id = setInterval(() => { void checkUsdt(); }, 30000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [usdt, paid]);

  return (
    <div className="mx-auto max-w-xl space-y-3" dir={ar ? "rtl" : "ltr"}>
      <div className="flex flex-wrap gap-2">{TOOLS.map((t) => <button key={t.id} type="button" onClick={() => setPlacement(t.id)} className={`rounded-full px-3 py-1 text-sm font-bold ${placement === t.id ? "bg-slate-900 text-white" : "bg-slate-100"}`}>{ar ? t.label : t.en}</button>)}</div>
      <input className="w-full rounded-xl border px-3 py-2" placeholder={ar ? "اسم الراعي" : "Sponsor name"} value={name} onChange={(e) => setName(e.target.value)} />
      <input className="w-full rounded-xl border px-3 py-2" placeholder={ar ? "سطر الرعاية" : "Sponsor line (one short sentence)"} value={line} onChange={(e) => setLine(e.target.value)} />
      <input dir="ltr" className="w-full rounded-xl border px-3 py-2 text-left" placeholder="https://" value={url} onChange={(e) => setUrl(e.target.value)} />
      <div className="flex gap-2">
        {[[7, 15], [15, 25], [30, 40]].map(([d, p]) => <button key={d} type="button" onClick={() => setDays(d)} className={`rounded-full px-3 py-1 text-sm font-bold ${days === d ? "bg-slate-900 text-white" : "bg-slate-100"}`}>{ar ? `${d} يوم` : `${d} days`} · ${p}</button>)}
      </div>
      {!code && <button type="button" onClick={save} disabled={busy} className="rounded-full bg-amber-600 px-4 py-2 text-sm font-extrabold text-white disabled:opacity-50">{ar ? "توليد الكود" : "Get my order code"}</button>}
      {code && !paid && (
        <div className="rounded-2xl border bg-white p-4">
          <p className="font-extrabold" dir="ltr">{code} · ${price}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" onClick={() => pay("usdt")} className="rounded-full bg-emerald-600 px-4 py-2 text-sm font-bold text-white">{ar ? "💵 ادفع USDT ‏(TRC20) مباشرة" : "💵 Pay USDT (TRC20) directly"}</button>
            <button type="button" onClick={() => pay("nowpayments")} className="rounded-full bg-slate-900 px-4 py-2 text-sm font-bold text-white">{ar ? "💎 عملات رقمية أخرى" : "💎 Other crypto"}</button>
            <button type="button" onClick={() => pay("stars")} className="rounded-full bg-amber-500 px-4 py-2 text-sm font-bold text-white">{ar ? "⭐ نجوم تيليجرام" : "⭐ Telegram Stars"}</button>
          </div>
          {usdt && (
            <div className="mt-3 rounded-xl bg-emerald-50 p-3 text-sm leading-7">
              <p>{ar ? "أرسل هذا المبلغ بالضبط (USDT على شبكة TRC20):" : "Send exactly this amount (USDT, TRC20 network):"} <b dir="ltr">{usdt.amount} USDT</b></p>
              <p className="break-all font-mono text-xs" dir="ltr">{usdt.address}</p>
              <button type="button" onClick={() => { void navigator.clipboard?.writeText(usdt.address); }} className="mt-1 rounded-full border px-3 py-1 text-xs font-bold">{ar ? "نسخ العنوان" : "Copy address"}</button>
              {usdt.manual ? (
                <button type="button" onClick={() => void sent()} className="ms-2 mt-1 rounded-full border px-3 py-1 text-xs font-bold">{ar ? "أرسلتُ المبلغ" : "I sent it"}</button>
              ) : (
                <>
                  <p className="text-xs text-slate-600">{ar ? `المبلغ المميِّز يربط الدفع بطلبك تلقائياً، صالح ${usdt.expiresInMin} دقيقة. نتحقق كل 30 ثانية.` : `The exact amount links the payment to your order; valid ${usdt.expiresInMin} min. Checked every 30 s.`}</p>
                  <button type="button" onClick={() => void checkUsdt().then((ok) => { if (!ok) setMsg(ar ? "لم يصل بعد. انتظر تأكيد الشبكة." : "Not received yet. Waiting for the network."); })} className="mt-1 rounded-full border px-3 py-1 text-xs font-bold">{ar ? "تحققت من الإرسال" : "I sent it"}</button>
                </>
              )}
            </div>
          )}
        </div>
      )}
      {msg && <p className="text-sm">{msg}</p>}
    </div>
  );
}
