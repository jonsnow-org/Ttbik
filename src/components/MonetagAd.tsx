"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Script from "next/script";
import { MINI_APP_REWARDED_ZONE, isMiniAppHome, isAutomatedBrowser } from "@/lib/monetagGate";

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
  // decided in the browser: automated browsers (our own checks, headless Chrome, crawlers) never load the SDK
  const [ok, setOk] = useState(false);
  useEffect(() => { setOk(!isAutomatedBrowser(navigator)); }, []);
  if (!ZONE_ID || !ok) return null;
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
/** Loads the Monetag SDK in a Mini App. It shows NOTHING when the app opens (owner 2026-12-19: the full-screen ad belongs on the app's
 *  inner pages, not on its opening screen): the full-screen ads come only from useSectionAd, on the move into an inner section.
 *  Never in Sham Pro's app or any model's screen (isMiniAppHome leaves /coder-app out). */
export function MonetagLaunchAd() {
  const [on, setOn] = useState(false);
  useEffect(() => { setOn(Boolean(ZONE_ID) && !isAutomatedBrowser(navigator) && isMiniAppHome(window.location.pathname, window.location.search)); }, []);
  return on ? <MonetagSdkLoader /> : null;
}

/**
 * A Monetag interstitial between a Mini App's sections: on the 2nd move into one of the allowed sections and every 3rd after it, at most once a
 * minute. Never call it with a chat, payment, wallet or admin section in `allowed`.
 */
export function useSectionAd(section: string, allowed: readonly string[]) {
  const moves = useRef(-1);
  useEffect(() => {
    moves.current += 1;
    // the 2nd move into an inner section, then every 3rd (2, 5, 8 …): the app's opening screen never shows one
    if (!ZONE_ID || moves.current < 2 || !allowed.includes(section) || (moves.current - 2) % 3 !== 0) return;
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

const CONTENT_GAP_MS = 75_000;
const OPEN_GRACE_MS = 30_000;
/**
 * Monetag's In-App Interstitial between pieces of content (owner 2026-12-28: scrolling the media bot's videos showed no ad at all,
 * because the only trigger was a move between sections). Call the returned function each time the visitor finishes looking at one
 * item (a video, a profile, a post): after `every` items it shows one full-screen ad, at most once every 75 s (shared with
 * useSectionAd), never in the first 30 s after the app opened and never when `allowed` is false (chats, payments, admin, overlays).
 * Monetag counts and pays the impression when the ad is shown; nothing is asked of the visitor.
 */
export function useContentAd(every = 5) {
  const since = useRef(0);
  const opened = useRef(0);
  useEffect(() => { opened.current = Date.now(); }, []);
  return useCallback((allowed = true) => {
    if (!ZONE_ID || !allowed) return;
    since.current += 1;
    if (since.current < every) return;
    if (!opened.current || Date.now() - opened.current < OPEN_GRACE_MS) return;
    let last = 0;
    try { last = Number(sessionStorage.getItem(LAST_KEY) || "0"); } catch { /* ignore */ }
    if (Date.now() - last < CONTENT_GAP_MS) return;
    const fn = (window as unknown as Record<string, unknown>)[`show_${ZONE_ID}`];
    if (typeof fn !== "function") return;
    since.current = 0;
    try { sessionStorage.setItem(LAST_KEY, String(Date.now())); } catch { /* ignore */ }
    Promise.resolve((fn as () => Promise<unknown>)()).catch(() => {});
  }, [every]);
}
