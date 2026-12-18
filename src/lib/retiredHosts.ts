// Addresses of servers that no longer exist. A request to one of them does not fail: the packets are dropped, so every caller waited for its
// whole timeout (4 s for Athar's mirror on every page, 15 s + 90 s for Nova's sandbox, up to 100 s for Qalam) before trying the next host.
// The Oracle VM behind 89.168.89.15 was deleted on 2026-12-13; a relaunched VM gets a NEW public IP, so this address never comes back.
// RETIRED_HOSTS (comma list of host names) adds more without a deploy. Pure module: no imports, safe in every runtime.
const BUILT_IN: RegExp[] = [/(^|\.)89-168-89-15\.sslip\.io$/i, /^89\.168\.89\.15$/];

export function isRetiredUrl(url: string | undefined | null, env: Record<string, string | undefined> = process.env): boolean {
  let host = "";
  try { host = new URL(String(url || "").trim()).hostname.toLowerCase(); } catch { return false; }
  if (!host) return false;
  if (BUILT_IN.some((re) => re.test(host))) return true;
  return String(env.RETIRED_HOSTS || "").split(",").map((x) => x.trim().toLowerCase()).filter(Boolean).some((h) => host === h || host.endsWith("." + h));
}

/** The first of the given addresses that is set and not retired, or the fallback. */
export function firstLive(candidates: Array<string | undefined | null>, fallback: string, env: Record<string, string | undefined> = process.env): string {
  for (const c of candidates) {
    const v = String(c || "").trim();
    if (v && !isRetiredUrl(v, env)) return v;
  }
  return fallback;
}
