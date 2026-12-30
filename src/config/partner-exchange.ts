export type PartnerExchangeWidget =
  | {
      id: string;
      network: string;
      kind: "image-link";
      href: string;
      imgSrc: string;
      alt: string;
      width: number;
      height: number;
      lang?: "ar" | "en" | "all";
      enabled: boolean;
    }
  | {
      id: string;
      network: string;
      kind: "iframe";
      src: string;
      title: string;
      width: number;
      height: number;
      lang?: "ar" | "en" | "all";
      enabled: boolean;
    }
  | {
      id: string;
      network: string;
      kind: "xaddad";
      lang?: "ar" | "en" | "all";
      enabled: boolean;
    };

/**
 * Isolated configuration for free partner banner-exchange networks rendered
 * strictly in the site footer (completely separate from PaidBanner and AdSlot).
 * When no widget is enabled, PartnerExchangeSlot renders nothing (zero visual clutter).
 * Set the xaddad entry's `enabled` to false to switch that network off in one boolean.
 */
export const PARTNER_EXCHANGE_WIDGETS: PartnerExchangeWidget[] = [
  { id: "xaddad", network: "xaddad", kind: "xaddad", lang: "all", enabled: true },
];

export function getActivePartnerExchanges(
  lang: "ar" | "en",
  widgets: readonly PartnerExchangeWidget[] = PARTNER_EXCHANGE_WIDGETS
): PartnerExchangeWidget[] {
  return widgets.filter(
    (w) => w.enabled && (!w.lang || w.lang === "all" || w.lang === lang)
  );
}

/** Public read-only feed of منصة عدّاد partner sites. */
export const XADDAD_SITES_URL =
  "https://tabadel-xaddad-default-rtdb.firebaseio.com/sites.json";

/** Our own hosts, never shown inside our own exchange slot. */
export const XADDAD_OWN_HOSTS: readonly string[] = [
  "ttbik-gate.jonsnowx1r.workers.dev",
  "ttbik.vercel.app",
];

export type XaddadAd = {
  name: string;
  href: string;
  banner: string | null;
};

/**
 * Accept only absolute http(s) URLs. Anything else (javascript:, data:,
 * blob:, relative paths, non-strings) is rejected.
 */
export function safeHttpUrl(value: unknown): URL | null {
  if (typeof value !== "string") return null;
  const raw = value.trim();
  if (!raw || raw.length > 2048) return null;
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
  if (!parsed.hostname || parsed.username || parsed.password) return null;
  return parsed;
}

/** Append ref=xaddad without breaking an existing query string. */
export function withXaddadRef(url: URL): string {
  const copy = new URL(url.toString());
  copy.searchParams.set("ref", "xaddad");
  return copy.toString();
}

function isOwnHost(hostname: string, ownHosts: readonly string[]): boolean {
  const host = hostname.toLowerCase().replace(/\.$/, "");
  return ownHosts.some((own) => host === own.toLowerCase());
}

/**
 * Turn the remote feed into safe ads: active only, http(s) destination only,
 * our own hosts excluded, banner kept only when it is itself an http(s) URL
 * and not a placeholder. Names are plain text and rendered as React text nodes.
 */
export function selectXaddadAds(
  payload: unknown,
  ownHosts: readonly string[] = XADDAD_OWN_HOSTS
): XaddadAd[] {
  const rows: unknown[] = Array.isArray(payload)
    ? payload
    : payload && typeof payload === "object"
      ? Object.values(payload as Record<string, unknown>)
      : [];
  const out: XaddadAd[] = [];
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const ad = row as Record<string, unknown>;
    if (ad.status !== "active") continue;
    const url = safeHttpUrl(ad.url);
    if (!url) continue;
    if (isOwnHost(url.hostname, ownHosts)) continue;
    const bannerRaw = typeof ad.banner === "string" ? ad.banner : "";
    const bannerUrl = safeHttpUrl(ad.banner);
    const banner =
      bannerUrl && !bannerRaw.toLowerCase().includes("placeholder")
        ? bannerUrl.toString()
        : null;
    const name =
      typeof ad.name === "string" ? ad.name.replace(/\s+/g, " ").trim().slice(0, 120) : "";
    out.push({ name, href: withXaddadRef(url), banner });
  }
  return out;
}
