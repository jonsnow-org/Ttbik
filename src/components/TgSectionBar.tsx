"use client";

import { useEffect, useState } from "react";

// The top bar of a focused Mini App section (/tg/<page>): a back link to the bot's sections hub and Telegram's own back
// button doing the same. The bot that opened the section (?bot=) is kept for the session, so sub-pages keep the right hub.
export function hubHref(bot: string | null | undefined): string {
  const b = String(bot || "").trim();
  return `/bot-app/${/^[A-Za-z0-9_-]{2,40}$/.test(b) ? b : "site"}`;
}

export default function TgSectionBar({ hubOnly = false }: { hubOnly?: boolean }) {
  const [hub, setHub] = useState("/bot-app/site");
  useEffect(() => {
    let bot: string | null = null;
    try {
      bot = new URLSearchParams(window.location.search).get("bot");
      if (bot) sessionStorage.setItem("tg_bot", bot);
      else bot = sessionStorage.getItem("tg_bot");
    } catch {}
    const href = hubHref(bot);
    setHub(href);
    const go = () => { window.location.href = href; };
    let tries = 0, timer: ReturnType<typeof setTimeout> | null = null, bound: any = null;
    const setup = () => {
      const back = (window as any).Telegram?.WebApp?.BackButton;
      if (!back) { if (tries++ < 30) timer = setTimeout(setup, 150); return; } // the Telegram script loads async
      try { if (hubOnly) back.hide(); else { back.show(); back.onClick(go); bound = back; } } catch {}
    };
    setup();
    return () => { if (timer) clearTimeout(timer); try { bound?.offClick(go); } catch {} };
  }, [hubOnly]);
  if (hubOnly) return null;
  return (
    <div className="sticky top-0 z-30 flex items-center gap-2 border-b border-slate-200 bg-white/95 px-3 py-2 backdrop-blur" dir="rtl">
      <a href={hub} className="rounded-full bg-slate-100 px-3 py-1 text-xs font-extrabold text-slate-700">→ الأقسام</a>
      <span className="text-xs font-bold text-slate-400">خدمات وأرباح المنصة</span>
    </div>
  );
}
