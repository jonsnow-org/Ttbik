"use client";

import { useEffect, useRef } from "react";
import Script from "next/script";
import { MINI_APP_REWARDED_ZONE, isMiniAppHome } from "@/lib/monetagGate";

/**
 * Monetag rewarded ad for the Telegram Mini Apps (zone in lib/monetagGate.ts). Inert until the zone is set.
 *
 * Rewarded/interstitial format (Monetag's documented SDK pattern):
 *   <script src="https://libtl.com/sdk.js" data-zone="<ZONE_ID>" data-sdk="show_<ZONE_ID>">
 * then calling window.show_<ZONE_ID>() shows it and resolves when done.
 * Set NEXT_PUBLIC_MONETAG_ZONE_ID once that code is available.
 */
const ZONE_ID = MINI_APP_REWARDED_ZONE;

/** Mount once near the root of the mini-app — loads Monetag's SDK script. */
export function MonetagSdkLoader() {
  if (!ZONE_ID) return null;
  return (
    <Script
      id="monetag-sdk"
      src="https://libtl.com/sdk.js"
      data-zone={ZONE_ID}
      data-sdk={`show_${ZONE_ID}`}
      strategy="afterInteractive"
    />
  );
}

/**
 * Shows a rewarded/interstitial ad on demand (e.g. from a "شاهد إعلان" button).
 * Resolves true if it played, false if unavailable/skipped/not configured yet
 * — callers should treat false as "no reward", never throw the user an error.
 */
export async function showRewardedAd(): Promise<boolean> {
  if (!ZONE_ID) return false;
  const fn = (window as unknown as Record<string, unknown>)[`show_${ZONE_ID}`];
  if (typeof fn !== "function") return false;
  try {
    await (fn as () => Promise<unknown>)();
    return true;
  } catch {
    return false;
  }
}

const LOADS_KEY = "sham_monetag_loads";
const LAST_KEY = "sham_monetag_last";
/**
 * Monetag interstitials in every Telegram Mini App (owner 2026-12-18: ads in all Mini Apps, never inside private chats or over money
 * steps). Shows on the first screen of the session, then on every 3rd screen load (apps whose sections are separate pages, such as
 * /bot-app/<id>?s=earn), at most once a minute. Waits up to 10 s for the SDK; shows nothing if it never comes.
 */
export function MonetagLaunchAd() {
  useEffect(() => {
    if (!ZONE_ID || !isMiniAppHome(window.location.pathname, window.location.search)) return;
    let loads = 1;
    let last = 0;
    try {
      loads = Number(sessionStorage.getItem(LOADS_KEY) || "0") + 1;
      last = Number(sessionStorage.getItem(LAST_KEY) || "0");
      sessionStorage.setItem(LOADS_KEY, String(loads));
    } catch { /* storage blocked: treat as the first screen */ }
    if (!(loads === 1 || loads % 3 === 0) || Date.now() - last < 60_000) return;
    let tries = 0;
    const timer = setInterval(() => {
      const fn = (window as unknown as Record<string, unknown>)[`show_${ZONE_ID}`];
      if (typeof fn === "function") {
        clearInterval(timer);
        try { sessionStorage.setItem(LAST_KEY, String(Date.now())); } catch { /* ignore */ }
        Promise.resolve((fn as () => Promise<unknown>)()).catch(() => {});
      } else if (++tries > 20) clearInterval(timer);
    }, 500);
    return () => clearInterval(timer);
  }, []);
  return <MonetagSdkLoader />;
}

/**
 * A Monetag interstitial between a Mini App's sections: on every 3rd move into one of the allowed sections, at most once a
 * minute. Never call it with a chat, payment, wallet or admin section in `allowed`.
 */
export function useSectionAd(section: string, allowed: readonly string[]) {
  const moves = useRef(-1);
  useEffect(() => {
    moves.current += 1;
    if (!ZONE_ID || moves.current === 0 || !allowed.includes(section) || moves.current % 3 !== 0) return;
    let last = 0;
    try { last = Number(sessionStorage.getItem(LAST_KEY) || "0"); } catch { /* ignore */ }
    if (Date.now() - last < 60_000) return;
    const fn = (window as unknown as Record<string, unknown>)[`show_${ZONE_ID}`];
    if (typeof fn !== "function") return;
    try { sessionStorage.setItem(LAST_KEY, String(Date.now())); } catch { /* ignore */ }
    Promise.resolve((fn as () => Promise<unknown>)()).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [section]);
}
