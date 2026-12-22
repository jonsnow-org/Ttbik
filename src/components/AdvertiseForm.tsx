"use client";

import { useEffect, useMemo, useState } from "react";
import { shrinkImage } from "@/lib/clientPrep";

const PLANS = [
  { days: 7, price: 15, label: "7 أيام" },
  { days: 15, price: 25, label: "15 يوماً" },
  { days: 30, price: 40, label: "30 يوماً" },
];

export default function AdvertiseForm({ locale }: { locale: "ar" | "en" }) {
  const ar = locale === "ar";
  const [kind, setKind] = useState<"image" | "video" | "code">("image");
  const [days, setDays] = useState(7);
  const [bannerUrl, setBannerUrl] = useState("");
  const [targetUrl, setTargetUrl] = useState("");
  const [altText, setAltText] = useState("");
  const [code, setCode] = useState("");
  const [report, setReport] = useState("");
  const [confirm, setConfirm] = useState("");
  const [method, setMethod] = useState<"nowpayments" | "usdt" | "stars">("usdt");
  const [msg, setMsg] = useState("");
  const [usdt, setUsdt] = useState<{ amount: string; address: string; expiresInMin: number; asset: string; network: string } | null>(null);
  const [chain, setChain] = useState<"USDT_TRC20" | "TON" | "DOGE" | "TRX">("USDT_TRC20");
  const [paid, setPaid] = useState(false);
  const [about, setAbout] = useState("");
  const [options, setOptions] = useState<{ title: string; text: string }[]>([]);
  const [suggesting, setSuggesting] = useState(false);
  const price = useMemo(() => PLANS.find((p) => p.days === days)?.price || 0, [days]);

  async function upload(picked: File) {
    setMsg("");
    // the server refuses pictures over 2 MB (a phone photo is usually bigger): shrink it in the user's own browser first, and only when it is too big
    const file = picked.type.startsWith("image/") && picked.size > 1.8 * 1024 * 1024 ? await shrinkImage(picked, { max: 1600, quality: 0.85 }) : picked;
    const body = new FormData();
    body.set("file", file);
    const res = await fetch("/api/ads/upload", { method: "POST", body });
    const data = await res.json();
    if (!res.ok) return setMsg(data.error || (ar ? "تعذر الرفع" : "Upload failed"));
    setBannerUrl(data.url);
    setKind(data.kind);
    setMsg(ar ? "تم رفع الملف." : "File uploaded.");
  }

  async function save() {
    setMsg("");
    const res = await fetch("/api/ads/create", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bannerUrl, targetUrl, altText, days, kind }),
    });
    const data = await res.json();
    if (!res.ok) return setMsg(data.error || (ar ? "تعذر الحفظ" : "Could not save"));
    setCode(data.code);
    setConfirm(data.code);
  }

  async function suggest() {
    setMsg(""); setSuggesting(true); setOptions([]);
    try {
      const res = await fetch("/api/ads/suggest", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ about }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) setMsg(data.error || (ar ? "تعذر الاقتراح الآن" : "Could not suggest now"));
      else setOptions(Array.isArray(data.options) ? data.options : []);
    } catch { setMsg(ar ? "تعذر الاقتراح الآن" : "Could not suggest now"); }
    setSuggesting(false);
  }

  async function pay() {
    setMsg("");
    const res = await fetch("/api/ads/pay", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ code, method, chain }),
    });
    const data = await res.json();
    if (data.invoiceUrl) window.location.href = data.invoiceUrl;
    else if (data.auto && data.amount) setUsdt({ amount: String(data.amount), address: String(data.usdt), expiresInMin: Number(data.expiresInMin) || 0, asset: String(data.asset || "USDT"), network: String(data.network || "TRC20") });
    else setMsg(data.note ? `${data.note} ${data.amount}$ ${ar ? "عبر" : "via"} ${data.network}: ${data.usdt}` : data.error || (ar ? "تعذر الدفع" : "Payment failed"));
  }

  async function checkUsdt() {
    const res = await fetch("/api/ads/pay", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code, method: "usdt-check" }) });
    const data = await res.json().catch(() => ({}));
    if (data.paid) { setPaid(true); setUsdt(null); setMsg(ar ? "✅ وصل الدفع. الإعلان قيد المراجعة ثم يُفعَّل." : "✅ Payment received. Your ad is in review."); }
    return Boolean(data.paid);
  }

  useEffect(() => {
    if (!usdt || paid) return;
    const id = setInterval(() => { void checkUsdt(); }, 30000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [usdt, paid]);

  async function sendCode() {
    setMsg("");
    const res = await fetch("/api/ads/confirm", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ code: confirm }),
    });
    const data = await res.json();
    setMsg(data.status || data.error || (ar ? "أُرسل" : "Sent"));
    if (data.reportUrl) setReport(data.reportUrl);
  }

  return (
    <div id="order" className="mx-auto max-w-xl space-y-4">
      <div className="flex flex-wrap gap-2">
        {([["image", ar ? "صورة" : "Image"], ["video", ar ? "فيديو قصير" : "Short video"], ["code", ar ? "نص وكود" : "Text"]] as const).map(([id, label]) => (
          <button key={id} type="button" onClick={() => setKind(id)} className={`rounded-full px-3 py-1 text-sm font-bold ${kind === id ? "bg-slate-900 text-white" : "bg-slate-100"}`}>{label}</button>
        ))}
      </div>
      {kind === "code" ? (
        <label className="block text-sm font-bold">{ar ? "نص البنر" : "Banner text"}
          <textarea className="mt-1 w-full rounded-xl border px-3 py-2" value={bannerUrl} onChange={(e) => setBannerUrl(e.target.value)} maxLength={240} />
        </label>
      ) : (
        <label className="block text-sm font-bold">{ar ? "ارفع الملف" : "Upload file"}
          <input className="mt-1 block w-full text-sm" type="file" accept={kind === "video" ? "video/mp4,video/webm" : "image/*"} onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
        </label>
      )}
      {bannerUrl && kind !== "code" && <p className="break-all text-xs text-slate-500" dir="ltr">{bannerUrl}</p>}
      <label className="block text-sm font-bold">{ar ? "الرابط المستهدف" : "Target URL"}
        <input dir="ltr" className="mt-1 w-full rounded-xl border px-3 py-2 text-left" value={targetUrl} onChange={(e) => setTargetUrl(e.target.value)} placeholder="https://" />
      </label>
      <div className="rounded-xl border border-dashed p-3 space-y-2">
        <label className="block text-sm font-bold">{ar ? "✨ اكتب لي نص الإعلان (اختياري)" : "✨ Write my ad copy (optional)"}
          <input className="mt-1 w-full rounded-xl border px-3 py-2 font-normal" value={about} maxLength={300} onChange={(e) => setAbout(e.target.value)}
            placeholder={ar ? "مثال: متجر قهوة مختصة في إسطنبول يوصّل للمنازل" : "e.g. a specialty coffee shop that delivers to homes"} />
        </label>
        <button type="button" disabled={suggesting || about.trim().length < 6} onClick={() => void suggest()} className="rounded-full bg-slate-900 px-4 py-1 text-sm font-bold text-white disabled:opacity-50">
          {suggesting ? (ar ? "جارٍ الكتابة…" : "Writing…") : (ar ? "اقترح ٣ صيغ" : "Suggest 3 options")}
        </button>
        {options.map((o, i) => (
          <button key={i} type="button" onClick={() => { setAltText(o.title); if (kind === "code") setBannerUrl(o.text); }}
            className="block w-full rounded-xl bg-slate-50 p-2 text-start text-sm hover:bg-slate-100">
            <b>{o.title}</b>{o.text !== o.title && <span className="block text-xs text-slate-600">{o.text}</span>}
            <span className="block text-[11px] text-slate-400">{ar ? "اضغط للاستخدام" : "tap to use"}</span>
          </button>
        ))}
      </div>
      <label className="block text-sm font-bold">{ar ? "عنوان الإعلان" : "Title"}
        <input className="mt-1 w-full rounded-xl border px-3 py-2" value={altText} onChange={(e) => setAltText(e.target.value)} />
      </label>
      <div className="flex flex-wrap gap-2">
        {PLANS.map((p) => (
          <button key={p.days} type="button" onClick={() => setDays(p.days)} className={`rounded-full px-3 py-1 text-sm font-bold ${days === p.days ? "bg-slate-900 text-white" : "bg-slate-100"}`}>{ar ? p.label : `${p.days} days`} · ${p.price}</button>
        ))}
      </div>
      {(altText || bannerUrl) && (
        <div className="overflow-hidden rounded-xl bg-[#c6a15b] px-4 py-3 text-center text-sm font-extrabold text-[#12110e]">
          {kind === "image" && bannerUrl.startsWith("http") ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={bannerUrl} alt="" className="mx-auto mb-2 max-h-24 rounded-lg" />
          ) : null}
          <p>{altText || (kind === "code" ? bannerUrl : (ar ? "معاينة البنر" : "Banner preview"))}</p>
          {targetUrl ? <p className="mt-1 text-xs font-bold" dir="ltr">{targetUrl}</p> : null}
          <p className="mt-1 text-[11px] font-bold opacity-80">{ar ? `${days} يوماً` : `${days} days`} · ${price}</p>
        </div>
      )}
      <p className="text-sm">{ar ? "المجموع" : "Total"}: ${price}</p>
      <button type="button" onClick={save} className="rounded-full bg-amber-600 px-4 py-2 text-sm font-extrabold text-white">{ar ? "حفظ وتوليد الكود" : "Save"}</button>
      {code && (
        <div className="rounded-2xl border bg-white p-4">
          <p className="font-extrabold">{code}</p>
          <div className="mt-3 flex gap-2">
            <button type="button" onClick={() => setMethod("usdt")} className={`rounded-full px-3 py-1 text-sm font-bold ${method === "usdt" ? "bg-slate-900 text-white" : "bg-slate-100"}`}>USDT</button>
            <button type="button" onClick={() => setMethod("nowpayments")} className={`rounded-full px-3 py-1 text-sm font-bold ${method === "nowpayments" ? "bg-slate-900 text-white" : "bg-slate-100"}`}>{ar ? "عملات رقمية" : "Crypto"}</button>
            <button type="button" onClick={() => setMethod("stars")} className={`rounded-full px-3 py-1 text-sm font-bold ${method === "stars" ? "bg-slate-900 text-white" : "bg-slate-100"}`}>{ar ? `⭐ نجوم تيليجرام (${Math.ceil(price * 100)})` : `⭐ Telegram Stars (${Math.ceil(price * 100)})`}</button>
          </div>
          {method === "usdt" && (
            <div className="mt-2 flex flex-wrap gap-2" aria-label={ar ? "العملة" : "Coin"}>
              {([["USDT_TRC20", "USDT (TRC20)"], ["TON", "TON"], ["DOGE", "DOGE"], ["TRX", "TRX"]] as const).map(([c, label]) => (
                <button key={c} type="button" onClick={() => { setChain(c); setUsdt(null); }} className={`rounded-full px-3 py-1 text-xs font-bold ${chain === c ? "bg-emerald-700 text-white" : "bg-slate-100"}`}>{label}</button>
              ))}
            </div>
          )}
          <button type="button" onClick={pay} className="mt-3 rounded-full bg-slate-900 px-4 py-2 text-sm font-bold text-white">{ar ? "متابعة الدفع" : "Continue"}</button>
          {usdt && (
            <div className="mt-3 rounded-xl bg-emerald-50 p-3 text-sm leading-7">
              <p>{ar ? `أرسل هذا المبلغ بالضبط (${usdt.asset} على شبكة ${usdt.network}):` : `Send exactly this amount (${usdt.asset}, ${usdt.network} network):`} <b dir="ltr">{usdt.amount} {usdt.asset}</b></p>
              <p className="break-all font-mono text-xs" dir="ltr">{usdt.address}</p>
              <p className="text-xs text-slate-600">{ar ? `المبلغ المميِّز يربط الدفع بطلبك تلقائياً، صالح ${usdt.expiresInMin} دقيقة. نتحقق كل 30 ثانية.` : `The exact amount links the payment to your order; valid ${usdt.expiresInMin} min. Checked every 30 s.`}</p>
              <button type="button" onClick={() => void checkUsdt().then((ok) => { if (!ok) setMsg(ar ? "لم يصل بعد. انتظر تأكيد الشبكة." : "Not received yet."); })} className="mt-2 rounded-full border px-3 py-1 text-xs font-bold">{ar ? "تحققت من الإرسال" : "I sent it"}</button>
            </div>
          )}
        </div>
      )}
      <label className="block text-sm font-bold">{ar ? "بعد الدفع: أدخل الكود" : "After payment: code"}
        <input className="mt-1 w-full rounded-xl border px-3 py-2" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
      </label>
      <button type="button" onClick={sendCode} className="rounded-full border px-4 py-2 text-sm font-bold">{ar ? "إرسال للموافقة" : "Submit"}</button>
      {msg && <p className="text-sm text-slate-600">{msg}</p>}
      {report && <a href={report} className="block text-sm font-bold text-amber-700 underline">{ar ? "📊 تقرير المشاهدات والنقرات (احفظ الرابط)" : "📊 Views & clicks report (save this link)"}</a>}
    </div>
  );
}
