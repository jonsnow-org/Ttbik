"use client";
import { useEffect, useState } from "react";
import { pickPromo, type NetPromo } from "@/lib/houseNetwork";

// One promo of Sham AI's internal network (lib/houseNetwork.ts). Inside a Telegram Mini App a t.me link opens in Telegram itself and a
// site link in the browser; on the site it is an ordinary link. Labelled «من شبكة شام آي» so it never reads as someone's post.
const TONES: Record<NetPromo["tone"], string> = {
  amber: "from-amber-50 via-white to-orange-50 ring-amber-200",
  violet: "from-violet-50 via-white to-fuchsia-50 ring-violet-200",
  rose: "from-rose-50 via-white to-pink-50 ring-rose-200",
  sky: "from-sky-50 via-white to-indigo-50 ring-sky-200",
  emerald: "from-emerald-50 via-white to-teal-50 ring-emerald-200",
  slate: "from-slate-50 via-white to-slate-100 ring-slate-200",
};

type Tg = { WebApp?: { openTelegramLink?: (u: string) => void; openLink?: (u: string) => void; initData?: string } };

export function openNetworkLink(url: string) {
  const tg = (window as unknown as { Telegram?: Tg }).Telegram?.WebApp;
  const inTelegram = !!tg?.initData;
  try {
    if (inTelegram && /^https:\/\/t\.me\//i.test(url) && tg?.openTelegramLink) return tg.openTelegramLink(url);
    if (inTelegram && tg?.openLink) return tg.openLink(url);
  } catch { /* fall through to a normal tab */ }
  window.open(url, "_blank", "noopener,noreferrer");
}

export default function NetworkPromoCard({ promo, variant = "card", label = "من شبكة شام آي" }: { promo: NetPromo | null; variant?: "card" | "reel" | "slim"; label?: string }) {
  if (!promo) return null;
  const go = () => openNetworkLink(promo.url);
  if (variant === "reel") {
    return (
      <div data-testid="network-promo-reel" className="flex h-full w-full flex-col items-center justify-center gap-4 bg-gradient-to-b from-slate-900 via-indigo-950 to-black px-8 text-center text-white">
        <span className="rounded-full bg-white/10 px-3 py-1 text-[11px] font-bold text-white/70">{label}</span>
        <span className="text-6xl">{promo.icon}</span>
        <span className="text-xl font-black">{promo.title}</span>
        <span className="max-w-xs text-sm leading-7 text-white/75">{promo.sub}</span>
        <button type="button" onClick={go} className="mt-2 rounded-2xl bg-gradient-to-l from-sky-500 to-violet-500 px-6 py-3 text-sm font-black text-white shadow-lg">{promo.cta}</button>
        <span className="text-[11px] text-white/40">اسحب للأعلى لمتابعة المقاطع</span>
      </div>
    );
  }
  if (variant === "slim") {
    return (
      <button type="button" data-testid="network-promo-slim" onClick={go} className={`flex w-full items-center gap-3 rounded-2xl bg-gradient-to-l p-3 text-right ring-1 ${TONES[promo.tone]}`}>
        <span className="text-2xl">{promo.icon}</span>
        <span className="min-w-0 flex-1">
          <span className="block text-[10px] font-bold text-slate-400">{label}</span>
          <span className="block truncate text-sm font-black text-slate-800">{promo.title}</span>
        </span>
        <span className="shrink-0 rounded-full bg-slate-900 px-3 py-1 text-[11px] font-bold text-white">{promo.cta}</span>
      </button>
    );
  }
  return (
    <div data-testid="network-promo-card" className={`overflow-hidden rounded-3xl bg-gradient-to-br shadow-sm ring-1 ${TONES[promo.tone]}`}>
      <button type="button" onClick={go} className="flex w-full items-center gap-3 p-3.5 text-right">
        <span className="grid h-14 w-14 shrink-0 place-items-center rounded-2xl bg-white text-3xl shadow-sm ring-1 ring-slate-100">{promo.icon}</span>
        <span className="min-w-0 flex-1">
          <span className="block text-[10px] font-bold text-slate-400">{label}</span>
          <span className="mt-0.5 block text-sm font-black text-slate-800">{promo.title}</span>
          <span className="mt-0.5 block text-xs leading-5 text-slate-600 line-clamp-2">{promo.sub}</span>
        </span>
      </button>
      <div className="px-3.5 pb-3.5"><button type="button" onClick={go} className="w-full rounded-2xl bg-slate-900 py-2 text-xs font-black text-white">{promo.cta}</button></div>
    </div>
  );
}

/** A short "from the Sham AI network" list for a Mini App's home screen: `count` projects other than `self`, `prefer` first, changing every hour. */
export function NetworkStrip({ self, prefer, count = 2, title = "من شبكة شام آي" }: { self: string | string[]; prefer?: string[]; count?: number; title?: string }) {
  const [seed, setSeed] = useState<number | null>(null);
  useEffect(() => { setSeed(Math.floor(Date.now() / 3_600_000) * 2); }, []);
  if (seed === null) return null;
  const seen = new Set<string>();
  const items: NetPromo[] = [];
  for (let i = 0; items.length < count && i < count * 4; i++) {
    const p = pickPromo({ self, prefer, seed: seed + i });
    if (p && !seen.has(p.id)) { seen.add(p.id); items.push(p); }
  }
  if (!items.length) return null;
  return (
    <section data-testid="network-strip" className="mt-5">
      <h2 className="mb-2 px-1 text-[13px] font-bold" style={{ color: "var(--app-section-header, #64748b)" }}>{title}</h2>
      <div className="space-y-2">{items.map((p) => <NetworkPromoCard key={p.id} variant="slim" promo={p} />)}</div>
    </section>
  );
}
