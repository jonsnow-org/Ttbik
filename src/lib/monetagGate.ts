// Monetag is the site's only ad network (owner decision 2026-12-18). Every Monetag zone the code uses is in this file.
// In-Page Push: a small card inside the page (no new windows, no notification permission). Monetag zones are tied to the site
// they were made for, so each address loads its own site's zone. Never on pages where money, wallets or private matters are
// handled, or in the owner's tools (owner directive 2026-09-24: nothing intrusive).
export const GATE_HOST = "ttbik-gate.jonsnowx1r.workers.dev";
export const VERCEL_HOST = "ttbik.vercel.app";
export const INPAGE_PUSH_ZONE = "12062586";          // gate site 3538138
export const VERCEL_INPAGE_PUSH_ZONE = "11710148";   // ttbik.vercel.app site 3474962
// Rewarded interstitial for the Telegram Mini Apps (Monetag SDK, shown only when the user taps "watch an ad").
export const MINI_APP_REWARDED_ZONE = (process.env.NEXT_PUBLIC_MONETAG_ZONE_ID || "").trim();
const ZONE_BY_HOST: Record<string, string> = { [GATE_HOST]: INPAGE_PUSH_ZONE, [VERCEL_HOST]: VERCEL_INPAGE_PUSH_ZONE };
const NEVER_ON = ["/admin", "/match-app", "/pay", "/order", "/service", "/fadaa", "/verify", "/api", "/zenobia", "/s/", "/t/", "/c/"];

/** The zone to load for this address and path, or null. */
export function inPagePushZone(hostname: string, pathname: string): string | null {
  const zone = ZONE_BY_HOST[hostname];
  if (!zone) return null;
  if (NEVER_ON.some((p) => pathname === p || pathname.startsWith(p.endsWith("/") ? p : p + "/"))) return null;
  return zone;
}
