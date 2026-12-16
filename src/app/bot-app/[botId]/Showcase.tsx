"use client";
// Renders the backend's honest filler (src/lib/liveContent/showcase.ts): Sham AI's own real items, real sourced external items, and
// educational examples. Every educational card shows its «محتوى تعليمي» badge and is not clickable (never bought, ordered or applied to).
import React, { useEffect, useState } from "react";
import { Pill, Section, useApp } from "./ui";

export type ShowItem = { id: string; kind: "house" | "external" | "educational"; icon: string; title: string; sub: string; badge: string; url?: string; source?: string; at?: string };

export function ShowcaseList({ title, items, lang = "ar" }: { title?: string; items: ShowItem[] | null | undefined; lang?: "ar" | "en" }) {
  const { open } = useApp();
  if (!items || !items.length) return null;
  return (
    <Section title={title}>
      {items.map((x) => {
        const C: React.ElementType = x.url && x.kind !== "educational" ? "button" : "div";
        return (
          <C key={x.id} type={C === "button" ? "button" : undefined} onClick={C === "button" ? () => open(x.url!) : undefined} data-kind={x.kind}
            className="flex w-full items-start gap-3 border-b px-4 py-3 text-start last:border-b-0 active:opacity-70" style={{ borderColor: "var(--app-sep)", opacity: x.kind === "educational" ? 0.85 : 1 }}>
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl text-lg" style={{ background: "var(--app-chip)" }}>{x.icon}</span>
            <span className="min-w-0 flex-1">
              <span className="mb-0.5 flex flex-wrap items-center gap-1">
                <Pill tone={x.kind === "educational" ? "warn" : x.kind === "house" ? "info" : "neutral"}>{x.kind === "external" ? (lang === "en" ? "from " : "من ") + (x.source || x.badge) : x.badge}</Pill>
              </span>
              <span className="block text-[15px] font-semibold leading-6" style={{ color: "var(--app-text)" }}>{x.title}</span>
              {x.sub && <span className="block text-xs leading-5" style={{ color: "var(--app-hint)" }}>{x.sub}</span>}
            </span>
            {C === "button" && <span className="self-center text-sm" style={{ color: "var(--app-link)" }}>↗</span>}
          </C>
        );
      })}
    </Section>
  );
}

/** «أعلن هنا» call to action: the existing sponsor flow (USDT TRC20 first) and the full packages page. */
export function AdvertiseCta({ links, lang = "ar" }: { links?: { sponsor: string; advertise: string } | null; lang?: "ar" | "en" }) {
  const { open } = useApp();
  if (!links) return null;
  return (
    <div className="mb-4 rounded-2xl p-4" style={{ background: "color-mix(in srgb, var(--app-btn) 10%, var(--app-card))" }}>
      <div className="text-[15px] font-extrabold" style={{ color: "var(--app-text)" }}>📣 {lang === "en" ? "Advertise here" : "أعلن هنا"}</div>
      <p className="mt-1 text-xs leading-5" style={{ color: "var(--app-hint)" }}>{lang === "en" ? "Put your channel, product or link in front of real people. Pay with USDT (TRC20) first, or other options." : "ضع قناتك أو منتجك أو رابطك أمام جمهور حقيقي. الدفع بـ USDT (TRC20) أولاً، أو بخيارات أخرى."}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" onClick={() => open(links.sponsor)} className="rounded-xl px-3 py-2 text-sm font-bold" style={{ background: "var(--app-btn)", color: "var(--app-btn-text)" }}>{lang === "en" ? "Sponsor from $15" : "رعاية من $15"}</button>
        <button type="button" onClick={() => open(links.advertise)} className="rounded-xl px-3 py-2 text-sm font-bold" style={{ background: "var(--app-chip)", color: "var(--app-link)" }}>{lang === "en" ? "All packages" : "كل الباقات"}</button>
      </div>
    </div>
  );
}

/** Loads the jobs/store bot's showcase for one section once the real list turns out quiet (enabled). */
export function useShowcase(section: "jobs" | "store" | "wanted" | "shops", enabled: boolean, q = "") {
  const { api } = useApp();
  const [d, setD] = useState<{ house: ShowItem[]; external: ShowItem[]; educational: ShowItem[] } | null>(null);
  useEffect(() => {
    if (!enabled) { setD(null); return; }
    let live = true;
    void api<{ house: ShowItem[]; external: ShowItem[]; educational: ShowItem[] }>("showcase", { section, q }).then((r) => { if (live && r.ok) setD({ house: r.house || [], external: r.external || [], educational: r.educational || [] }); });
    return () => { live = false; };
  }, [api, section, enabled, q]);
  return d;
}
