"use client";
// Shown under every free tool: the two things that turn a one-time visitor into growth and the first revenue.
//   1. Share: one tap to WhatsApp / Telegram / X / copy (most visitors arrive from shared links, not search).
//   2. Support: an optional coffee (NOWPayments donation page /coffee) and a pointer to the paid Telegram bots.
// Every tap is counted (src/lib/trackEvent.ts) so the owner can see which tool converts.
import { useState } from "react";
import { trackEvent } from "@/lib/trackEvent";

export default function ToolSupportBar({ en = false }: { en?: boolean }) {
  const [copied, setCopied] = useState(false);
  const share = (net: "whatsapp" | "telegram" | "facebook" | "x" | "copy") => {
    const url = window.location.href.split("#")[0];
    const title = document.title.split("|")[0].trim() || (en ? "Free tool" : "أداة مجانية");
    const text = en ? `${title}: free, no signup:` : `${title} — أداة مجانية بلا تسجيل:`;
    trackEvent(`share_${net}`);
    if (net === "copy") {
      navigator.clipboard?.writeText(url).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }).catch(() => {});
      return;
    }
    const href =
      net === "whatsapp" ? `https://wa.me/?text=${encodeURIComponent(`${text} ${url}`)}`
      : net === "telegram" ? `https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`
      : net === "facebook" ? `https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(url)}`
      : `https://twitter.com/intent/tweet?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`;
    window.open(href, "_blank", "noopener,noreferrer");
  };
  const btn = "rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-bold text-slate-800 transition hover:border-indigo-300 hover:bg-indigo-50";
  return (
    <section dir={en ? "ltr" : "rtl"} aria-label={en ? "Share and support" : "شارك وادعم"} className="mx-auto max-w-4xl px-4 pt-5">
      <div className="rounded-2xl border border-indigo-100 bg-gradient-to-l from-indigo-50 to-amber-50 p-4">
        <p className="text-sm font-extrabold text-slate-900">{en ? "Useful? Share it with someone who needs it 👇" : "أعجبتك الأداة؟ شاركها مع من يحتاجها 👇"}</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" onClick={() => share("whatsapp")} className={btn}>{en ? "WhatsApp" : "واتساب"}</button>
          <button type="button" onClick={() => share("telegram")} className={btn}>{en ? "Telegram" : "تيليجرام"}</button>
          <button type="button" onClick={() => share("facebook")} className={btn}>{en ? "Facebook" : "فيسبوك"}</button>
          <button type="button" onClick={() => share("x")} className={btn}>X</button>
          <button type="button" onClick={() => share("copy")} className={btn}>{copied ? (en ? "✓ Link copied" : "✓ نُسخ الرابط") : en ? "Copy link" : "نسخ الرابط"}</button>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-indigo-100 pt-3 text-sm text-slate-700">
          <span>{en ? "All our tools are free and stay free." : "كل أدواتنا مجانية وتبقى مجانية."}</span>
          <a href={en ? "/coffee?lang=en" : "/coffee"} onClick={() => trackEvent("support_coffee")} className="rounded-xl bg-amber-500 px-3 py-1.5 font-bold text-white hover:bg-amber-600">{en ? "☕ Buy us a coffee (USDT)" : "☕ ادعمنا بفنجان قهوة"}</a>
          {en ? (
            <a href="/en/advertise" onClick={() => trackEvent("cta_advertise")} className="rounded-xl bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-700">📣 Advertise here</a>
          ) : (
            <a href="/bots" onClick={() => trackEvent("cta_bots")} className="rounded-xl bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-700">🤖 بوتات تيليجرام</a>
          )}
        </div>
      </div>
    </section>
  );
}
