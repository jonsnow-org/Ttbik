// Monetag In-Page Push (a small banner-like card inside the page; no new windows, no notification permission) for the gate's own site.
// Zone 12062586 belongs to ttbik-gate.jonsnowx1r.workers.dev and 11710148 to ttbik.vercel.app, so each is loaded only on its own address. Never on pages where money, wallets or private
// matters are handled, or in the owner's tools (owner directive 2026-09-24: nothing intrusive).
import { GATE_HOST } from "@/lib/adsterraKeys";

export const INPAGE_PUSH_ZONE = "12062586";
// 2026-12-18: Vercel serves the site again and its address (ttbik.vercel.app) is the one search engines know, but the tag loaded on the gate only, so search
// visitors never saw an ad (30 days to 2026-12-17: 209 loads, 1 impression, all on the gate). Monetag tags are tied to the site they were made for; the
// Vercel address has its own verified site (3474962) with an In-Page Push zone of the same type (11710148).
export const VERCEL_HOST = "ttbik.vercel.app";
export const VERCEL_INPAGE_PUSH_ZONE = "11710148";
const ZONE_BY_HOST: Record<string, string> = { [GATE_HOST]: INPAGE_PUSH_ZONE, [VERCEL_HOST]: VERCEL_INPAGE_PUSH_ZONE };
const NEVER_ON = ["/admin", "/match-app", "/pay", "/order", "/service", "/fadaa", "/verify", "/api", "/zenobia", "/s/", "/t/", "/c/"];

/** The zone to load for this address and path, or null. */
export function inPagePushZone(hostname: string, pathname: string): string | null {
  const zone = ZONE_BY_HOST[hostname];
  if (!zone) return null;
  if (NEVER_ON.some((p) => pathname === p || pathname.startsWith(p.endsWith("/") ? p : p + "/"))) return null;
  return zone;
}
