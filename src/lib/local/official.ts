import { fetchMarkets } from "@/lib/markets";
import { sharedCachedString } from "@/lib/sharedCache";

/** Official lira per US dollar (daily provider), cached 6 h; null when unknown. Used only to refuse typo reports. */
export async function officialSyp(): Promise<number | null> {
  const s = await sharedCachedString("local:syp-official", async () => String((await fetchMarkets().catch(() => null))?.sypPerUsd || ""), 6 * 3600).catch(() => "");
  const n = Number(s);
  return Number.isFinite(n) && n > 0 ? n : null;
}
