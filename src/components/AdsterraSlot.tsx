"use client";

import { useEffect, useState } from "react";
import AdsterraBanner from "./AdsterraBanner";

// Adsterra ad-unit keys (verify domain registration matches active domain:
// registered 2026-09-04 for ttbik.vercel.app — re-verify for ttbik-gate.jonsnowx1r.workers.dev).
const KEY_320x50 = "560a1eb1632771185b888243a7d36a07";
const KEY_300x250 = "3ee970813986977775e962f26938d143";
const KEY_728x90 = "4f06d38f318a4c96638f8e2289f8ca0c";

type Position = "header-banner" | "in-content" | "footer-banner";
type Lang = "ar" | "en";

// House ads rendered as instant fallback when an ad blocker or empty Adsterra
// slot would otherwise leave a blank "Advertisement · إعلان" box.
// All targets settle via NOWPayments, Telegram Stars, or external crypto wallets
// (no bank account required).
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

export default function AdsterraSlot({
  position,
  lang = "ar",
}: {
  position: Position;
  lang?: Lang;
}) {
  if (position === "in-content") {
    return (
      <div className="my-4">
        <AdLabel lang={lang} />
        <div className="relative flex min-h-[250px] items-center justify-center overflow-hidden rounded-xl bg-slate-50/70">
          <HouseAdCard lang={lang} compact={false} />
          <div className="relative z-10">
            <AdsterraBanner adKey={KEY_300x250} width={300} height={250} />
          </div>
        </div>
      </div>
    );
  }

  return <ResponsiveBannerSlot lang={lang} />;
}

function ResponsiveBannerSlot({ lang }: { lang: Lang }) {
  // undefined = SSR/first paint: keep height reserved to avoid CLS and show
  // lightweight house ad immediately so users never see an empty box.
  const [wide, setWide] = useState<boolean | undefined>(undefined);

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 640px)");
    const apply = () => setWide(mq.matches);
    apply();
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
  }, []);

  return (
    <div>
      <AdLabel lang={lang} />
      <div className="relative flex min-h-[50px] items-center justify-center overflow-hidden rounded-lg bg-slate-50/80 sm:min-h-[90px]">
        <HouseAdCard lang={lang} compact />
        <div className="relative z-10">
          {wide === true ? (
            <AdsterraBanner adKey={KEY_728x90} width={728} height={90} />
          ) : wide === false ? (
            <AdsterraBanner adKey={KEY_320x50} width={320} height={50} />
          ) : null}
        </div>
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
