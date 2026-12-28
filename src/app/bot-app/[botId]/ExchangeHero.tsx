"use client";
// 🏪 The channels & groups exchange at the top of both bots' Mini App home screens (owner 2026-12-25: it sat last, under
// «خدمات المنصة», and looked hidden). One card, three direct doors: buy a channel or group, sell yours, buy an ad.
import React from "react";
import { useApp } from "./ui";

export default function ExchangeHero() {
  const { push } = useApp();
  const go = (tab: string, sub?: string) => push({ name: "exchange", params: sub ? { tab, sub } : { tab } });
  const door = (icon: string, label: string, onClick: () => void) => (
    <button type="button" onClick={onClick} className="flex-1 rounded-xl bg-white/15 px-2 py-2.5 text-center text-[12.5px] font-extrabold leading-4 backdrop-blur active:bg-white/25">
      <span className="block text-lg">{icon}</span>{label}
    </button>
  );
  return (
    <div className="mb-3 overflow-hidden rounded-3xl p-4" style={{ background: "linear-gradient(135deg,#7c3aed,#4c1d95)", color: "#fff" }}>
      <button type="button" onClick={() => go("assets")} className="block w-full text-start">
        <span className="block text-[17px] font-black">🏪 بيع وشراء القنوات والجروبات</span>
        <span className="mt-0.5 block text-[12px] leading-5 opacity-85">اشترِ قناة أو جروباً جاهزاً، أو بِع قناتك أو إعلاناتها. المبلغ محفوظ حتى التحقق من نقل الملكية أو نشر الإعلان.</span>
      </button>
      <div className="mt-3 flex gap-2">
        {door("🛍", "اشترِ قناة أو جروب", () => go("assets", "browse"))}
        {door("💰", "اعرض قناتك للبيع", () => go("assets", "sell"))}
        {door("📣", "إعلان في قناة", () => go("buy"))}
      </div>
    </div>
  );
}
