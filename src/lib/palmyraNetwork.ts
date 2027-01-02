// The owner's projects seen from one place: Palmyra Launch coins, the Athar day-tokens and the Zenobia pages. Read-only public data; nothing here signs or pays.
// Athar's own app is the authority on who holds which day-token (its collection address is derived from its settings, never typed in here).
import type { IndexedCoin } from "./vendor/znbtIndexer.cjs";

export const ATHAR_APP = (process.env.NEXT_PUBLIC_ATHAR_URL || "https://athar-meta.jonsnowx1r.workers.dev").replace(/\/$/, "");
const EPOCH = Date.UTC(1950, 0, 1);   // Athar's first date; one token date per day for 36,525 days
export const ATHAR_DATES = 36525;
export const ATHAR_KINDS = ["Normal", "Silver", "Gold", "Bronze", "Rare", "Purple", "Diamond", "Legendary"];

/** The Athar date index of the (UTC) day a moment falls on, or null outside Athar's century. */
export function atharDate(unixSeconds: number): number | null {
  const i = Math.floor((unixSeconds * 1000 - EPOCH) / 86400000);
  return i >= 0 && i < ATHAR_DATES ? i : null;
}
export const dayLabel = (date: number) => new Date(EPOCH + date * 86400000).toISOString().slice(0, 10);

export type DayToken = { id: number; name: string; day: string; url: string };
export function dayToken(id: number): DayToken | null {
  const kind = Math.floor(id / 65536), date = id % 65536;
  if (!Number.isInteger(id) || id < 0 || kind >= ATHAR_KINDS.length || date >= ATHAR_DATES) return null;
  return { id, name: `Athar · ${ATHAR_KINDS[kind]} · ${dayLabel(date)}`, day: dayLabel(date), url: `${ATHAR_APP}/token/${id}` };
}

/** The day-tokens a wallet holds, asked from the Athar app. Best effort: an unreachable app reads as none. */
export async function atharTokensOf(wallet: string, fetchFn: typeof fetch = fetch): Promise<DayToken[]> {
  try {
    const r = await fetchFn(`${ATHAR_APP}/api/me?address=${encodeURIComponent(wallet)}`, { signal: AbortSignal.timeout(6000), cache: "no-store" });
    if (!r.ok) return [];
    const j = (await r.json()) as { tokens?: number[] };
    return (j.tokens ?? []).map(dayToken).filter((t): t is DayToken => !!t);
  } catch { return []; }
}

export type CoinRef = { curve: string; symbol: string; name: string; url: string };
export const coinRef = (c: IndexedCoin, site: string): CoinRef => ({ curve: c.curve, symbol: String(c.symbol || "?").slice(0, 16), name: String(c.name || "").slice(0, 40), url: `${site}/zenobia/trade.html?c=${encodeURIComponent(c.curve)}` });

/** Platform coins launched on that (UTC) day. */
export const coinsBornOn = (coins: IndexedCoin[], date: number, hidden: Set<string>) => coins.filter((c) => atharDate(c.createdAt) === date && !hidden.has(c.curve));

/** The jetton balances of a wallet that are platform coins, largest first by nothing but index order. */
export async function heldCoins(wallet: string, coins: IndexedCoin[], fetchFn: typeof fetch = fetch): Promise<{ coin: IndexedCoin; balance: bigint }[]> {
  const res = await fetchFn(`https://tonapi.io/v2/accounts/${encodeURIComponent(wallet)}/jettons?currencies=ton`, { headers: process.env.TONAPI_KEY ? { authorization: `Bearer ${process.env.TONAPI_KEY}` } : {}, signal: AbortSignal.timeout(8000), cache: "no-store" });
  if (!res.ok) throw new Error(`tonapi-${res.status}`);
  const j = (await res.json()) as { balances?: { balance?: string; jetton?: { address?: string } }[] };
  const { Address } = await import("@ton/core");
  const norm = (a: string) => { try { return Address.parse(a).toRawString(); } catch { return a; } };
  const byMinter = new Map(coins.filter((c) => c.minter).map((c) => [norm(c.minter!), c]));
  const out: { coin: IndexedCoin; balance: bigint }[] = [];
  for (const b of j.balances ?? []) {
    const coin = byMinter.get(norm(b.jetton?.address ?? ""));
    const balance = BigInt(b.balance ?? "0");
    if (coin && balance > 0n) out.push({ coin, balance });
  }
  return out;
}
