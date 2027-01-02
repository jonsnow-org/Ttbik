// 🏦 Literium top-ups in the treasury (owner, 2027-01-02). Literium sends only a random reference; the amount is read back from
// literium.ai.studio itself over HTTPS, so no shared secret is needed and nobody else can write a number into the owner's books.
// The Literium half: server/shamTreasury.ts in jonsnow-org/Lena9.
import { prisma } from "@/lib/prisma";
import { logPayment } from "@/lib/moneyLog";

export const LITERIUM_ORIGIN = "https://literium.ai.studio";
export const isProofRef = (ref: unknown): ref is string => typeof ref === "string" && /^[a-f0-9]{32}$/.test(ref);

export async function recordLiteriumPayment(ref: string): Promise<{ ok: boolean; fresh: boolean; usd?: number }> {
  const res = await fetch(`${LITERIUM_ORIGIN}/api/public/payment-proof/${ref}`, { signal: AbortSignal.timeout(8000), redirect: "error", cache: "no-store" }).catch(() => null);
  if (!res?.ok) return { ok: false, fresh: false };
  const proof = (await res.json().catch(() => null)) as { ok?: boolean; amountUsd?: unknown; method?: unknown } | null;
  const usd = Number(proof?.amountUsd);
  if (!proof?.ok || !Number.isFinite(usd) || usd <= 0 || usd > 50_000) return { ok: false, fresh: false };
  const seen = await prisma.$queryRaw<{ n: number }[]>`SELECT 1 n FROM payment_log WHERE product = 'literium' AND ref = ${ref} LIMIT 1`.catch(() => []);
  await logPayment("literium", ref, usd, "nowpayments", `literium ${String(proof.method || "").slice(0, 60)}`);
  return { ok: true, fresh: !seen.length, usd };
}

/** For the treasury's «المدفوعات» page: what Literium brought in over the last days. */
export async function literiumTotals(days = 30): Promise<{ count: number; usd: number }> {
  const since = new Date(Date.now() - days * 86400000);
  const r = await prisma.$queryRaw<{ n: bigint; usd: number }[]>`SELECT count(*) n, coalesce(sum(usd),0) usd FROM payment_log WHERE product = 'literium' AND at >= ${since}`.catch(() => []);
  return { count: Number(r[0]?.n || 0), usd: Math.round(Number(r[0]?.usd || 0) * 100) / 100 };
}
