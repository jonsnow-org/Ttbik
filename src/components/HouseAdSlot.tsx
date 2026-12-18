"use client";

import { useEffect, useState } from "react";

// The site's own banner slots (owner decision 2026-12-18: Monetag is the only ad network; Adsterra removed). These slots show the
// site's own offers: booking a banner, sponsoring, the channel marketplace. Network ads come only from Monetag (MonetagInPagePush).
type Position = "header-banner" | "in-content" | "footer-banner";
type Lang = "ar" | "en";

const HOUSE_ADS: Record<Lang, { href: string; title: string; cta: string }[]> = {
  ar: [
    { href: "/advertise", title: "أعلن هنا أمام آلاف الزوار — الدفع بنجوم تليجرام أو USDT/NOWPayments", cta: "احجز الآن" },
    { href: "/khatma#sponsor", title: "راعِ ختمة جماعية لمدة 10 أيام ($30)", cta: "التفاصيل" },
    { href: "/contests#sponsor", title: "راعِ مسابقات الجروبات أسبوعياً ($15 + الجائزة)", cta: "ابدأ الرعاية" },
    { href: "/channels", title: "بورصة قنوات تليجرام بضمان (عمولة 15% فقط)", cta: "تصفّح القنوات" },
  ],
  en: [
    { href: "/en/advertise", title: "Advertise here — pay with Telegram Stars, USDT, or NOWPayments", cta: "Book a slot" },
    { href: "/khatma#sponsor", title: "Sponsor a 10-day group Khatma ($30)", cta: "Details" },
    { href: "/contests#sponsor", title: "Sponsor weekly group contests ($15 + prize)", cta: "Sponsor" },
    { href: "/channels", title: "Telegram Channel Marketplace with Escrow (15% fee)", cta: "Browse" },
  ],
};

export default function HouseAdSlot({ position, lang = "ar" }: { position: Position; lang?: Lang }) {
  const big = position === "in-content";
  return (
    <div className={big ? "my-4" : undefined}>
      <AdLabel lang={lang} />
      <div className={`relative flex items-center justify-center overflow-hidden rounded-xl bg-slate-50/80 ${big ? "min-h-[120px]" : "min-h-[50px]"}`}>
        <HouseAdCard lang={lang} compact={!big} />
      </div>
    </div>
  );
}

function HouseAdCard({ lang, compact }: { lang: Lang; compact: boolean }) {
  const [idx, setIdx] = useState(0);
  const pool = HOUSE_ADS[lang];

  useEffect(() => {
    setIdx(Math.floor(Math.random() * pool.length));
  }, [pool.length]);

  const item = pool[idx];
  return (
    <a
      href={item.href}
      dir={lang === "ar" ? "rtl" : "ltr"}
      className={`absolute inset-0 flex items-center justify-center gap-3 px-4 text-center text-slate-700 transition hover:bg-slate-100/90 ${
        compact ? "flex-row text-xs" : "flex-col text-sm"
      }`}
    >
      <span className="font-semibold line-clamp-2">{item.title}</span>
      <span className="shrink-0 rounded-full bg-slate-900 px-3 py-1 text-[11px] font-bold text-white">
        {item.cta}
      </span>
    </a>
  );
}

function AdLabel({ lang }: { lang: Lang }) {
  const label = lang === "en" ? "Advertisement" : "إعلان";
  return (
    <p className="mb-1 text-center text-[10px] leading-none text-slate-400">
      {label}
    </p>
  );
}
