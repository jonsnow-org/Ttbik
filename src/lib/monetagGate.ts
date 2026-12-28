// Monetag is the site's only ad network (owner decision 2026-12-18). Every Monetag zone the code uses is in this file.
// Monetag zones are tied to the site they were made for, so each address loads its own site's zones. No push-notification or
// popunder zones (owner directive 2026-09-24). Never on pages where money, wallets or private matters are handled, or for the owner.
export const GATE_HOST = "ttbik-gate.jonsnowx1r.workers.dev";
export const VERCEL_HOST = "ttbik.vercel.app";

/** Zones made 2026-12-18 in the Monetag dashboard. In-Page Push: a small card inside the page. Vignette: a full-screen card between pages. */
export const SITE_ZONES: Record<string, { inPagePush: string; vignette: string }> = {
  [VERCEL_HOST]: { inPagePush: "12517122", vignette: "12517123" },   // Monetag site 3474962
  [GATE_HOST]: { inPagePush: "12517124", vignette: "12517129" },     // Monetag site 3538138
};
// Telegram Mini Apps (Monetag "Telegram Mini Apps" section, app 3498708): one zone serves the launch, between-section and rewarded ads.
export const MINI_APP_REWARDED_ZONE = (process.env.NEXT_PUBLIC_MONETAG_ZONE_ID || "11847797").trim();
const NEVER_ON = ["/coder-app", "/nova", "/admin", "/admin-tools",   // owner 2026-12-19: no ads in Sham Pro's app or any model screen
  "/match-app", "/pay", "/order", "/service", "/fadaa", "/verify", "/api", "/zenobia", "/s/", "/t/", "/c/", "/remit", "/shop", "/store", "/coffee", "/sponsor", "/advertise"];

/** The site zones to load for this address and path, or null. */
export function siteZones(hostname: string, pathname: string): { inPagePush: string; vignette: string } | null {
  const zones = SITE_ZONES[hostname];
  if (!zones) return null;
  // English pages live under /en: /en/advertise is the same payment page as /advertise, so the exclusions apply after /en
  const path = pathname === "/en" ? "/" : pathname.startsWith("/en/") ? pathname.slice(3) : pathname;
  if (NEVER_ON.some((p) => path === p || path.startsWith(p.endsWith("/") ? p : p + "/"))) return null;
  return zones;
}
/** Kept for callers that only need the In-Page Push zone. */
export function inPagePushZone(hostname: string, pathname: string): string | null {
  return siteZones(hostname, pathname)?.inPagePush ?? null;
}

/** True on a Mini App screen that may carry an ad: never a chat, payment, order, wallet, exchange, store checkout or admin screen. */
export function isMiniAppHome(pathname: string, search: string): boolean {
  const path = pathname.replace(/\/+$/, "");
  const app = /^\/(mini-app|fadaa)$/.test(path)   // never /coder-app: Sham Pro and the models carry no ads (owner 2026-12-19)
    || /^\/(match-app|bot-app)\/[^/]+$/.test(path);
  return app && !/(pay|order|chat|wallet|withdraw|deposit|remit|exchange|buy|sell|cart|checkout|admin|create)/i.test(search);
}

/**
 * True in an automated browser: our own page checks (pages-smoke, render-check, promo recording all drive Playwright, which sets
 * navigator.webdriver), headless Chrome and crawlers. Found 2026-12-19: about 985 tag loads a day on ttbik.vercel.app came from
 * pages-smoke runs (one country, one OS) and served 2 ads; Monetag can read such loads as invalid traffic, so no ad code loads there.
 */
export function isAutomatedBrowser(nav: { webdriver?: boolean; userAgent?: string } | undefined): boolean {
  if (!nav) return true;
  if (nav.webdriver) return true;
  return /HeadlessChrome|sham-pages-smoke|Lighthouse|PageSpeed|bot|crawler|spider|slurp|facebookexternalhit|preview/i.test(nav.userAgent || "");
}
