// The CENTRAL KNOWLEDGE BANK (ai-system/colab/sham_small/sham_bank.py): everything the crawlers and notebooks collected, compressed and indexed, held by the Sham v1 Studio and asked
// through its read-only `bank_search` call. One bank for Sham, Sham v2 and Nova: it is shared knowledge with sources, not a user's private memory (that is Palmyra Memory
// and the per-user library in shamKnowledge.ts). Best effort: any problem (no token, Studio busy, bank not loaded yet) returns null and the caller carries on without it.
import { shamEndpointFor, shamStudioTokenAsync, shamTokenFor, shamVariant } from "@/lib/shamStudio";
import { modelHostAllowed } from "@/lib/modelHosts";

export type BankHit = { text: string; source: string; score: number; approx?: boolean };

/** The Studio that holds the bank: the v1 Studio, whichever Sham asks (SHAM_BANK_URL overrides). */
export function bankBase(): string {
  const configured = (process.env.SHAM_BANK_URL || "").trim().replace(/\/+$/, "");
  try {
    if (configured && /^https:$/.test(new URL(configured).protocol) && modelHostAllowed(configured)) return configured;
  } catch { /* use Sham 1's dedicated Lightning service */ }
  return shamEndpointFor("v1");
}

export function bankEnabled(): boolean {
  const base = bankBase();
  return Boolean(base && shamTokenFor("v1", base)) && process.env.SHAM_BANK_OFF !== "1";
}

export async function bankSearch(query: string, count = 4, opts: { fetchImpl?: typeof fetch; timeoutMs?: number } = {}): Promise<BankHit[] | null> {
  if (!bankEnabled() || !String(query || "").trim()) return null;
  const f = opts.fetchImpl || fetch;
  const base = bankBase();
  if (!base) return null;
  const token = await shamVariant.run("v1", () => shamStudioTokenAsync(base));
  if (!token) return null;
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
  const deadline = Date.now() + (opts.timeoutMs || 9000);
  try {
    const sub = await f(`${base}/gradio_api/call/v2/bank_search`, { method: "POST", headers, body: JSON.stringify({ data: [String(query).slice(0, 600), Math.max(1, Math.min(8, count))] }), signal: AbortSignal.timeout(Math.max(1, deadline - Date.now())) });
    if (!sub.ok) return null;
    const { event_id } = (await sub.json()) as { event_id?: string };
    if (!event_id) return null;
    const res = await f(`${base}/gradio_api/call/bank_search/${event_id}`, { headers, signal: AbortSignal.timeout(Math.max(1, deadline - Date.now())) });
    if (!res.ok) return null;
    const body = await res.text();
    for (const line of body.split("\n")) {
      if (!line.startsWith("data:")) continue;
      const arr = JSON.parse(line.slice(5).trim());
      const parsed = typeof arr?.[0] === "string" ? JSON.parse(arr[0]) : arr?.[0];
      if (parsed?.ok && Array.isArray(parsed.results)) return (parsed.results as BankHit[]).filter((h) => h && typeof h.text === "string").slice(0, count);
      return null;
    }
    return null;
  } catch {
    return null;
  }
}

/** The bank's passages as text for the model, each with its source; near-word matches (found by the small encoder, no shared words) are marked so the model weighs them lower. */
export function formatBank(hits: BankHit[] | null): string {
  if (!hits || !hits.length) return "";
  return hits.map((h, i) => `[B${i + 1}] (${h.source || "bank"}${h.approx ? " · approximate match" : ""})\n${h.text}`).join("\n\n");
}

/** The shared bank as one section, or "" when it has nothing / is unreachable. */
export async function bankSection(query: string, count = 4, opts: { fetchImpl?: typeof fetch; timeoutMs?: number } = {}): Promise<string> {
  return formatBank(await bankSearch(query, count, opts));
}
