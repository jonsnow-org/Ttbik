"use client";

import Script from "next/script";
import { MINI_APP_REWARDED_ZONE } from "@/lib/monetagGate";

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
