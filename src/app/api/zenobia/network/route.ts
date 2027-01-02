import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { HOSTING } from "@/lib/hostingOps";
import { OWNER_WALLET } from "@/lib/znbtConfig";
import { readSnapshot } from "@/lib/znbtIndex";
import { ensureHiddenTable } from "@/lib/znbtHideDb";
import { ATHAR_DATES, atharTokensOf, coinRef, coinsBornOn, heldCoins } from "@/lib/palmyraNetwork";

export const dynamic = "force-dynamic";

// Public chain facts only, so any of our apps (Athar runs on another address) may read them.
const json = (body: unknown, seconds: number, status = 200) => NextResponse.json(body, { status, headers: { "Access-Control-Allow-Origin": "*", "Cache-Control": `public, s-maxage=${seconds}, stale-while-revalidate=${seconds}` } });
let badgeCache: { at: number; badges: Record<string, { athar: number; holder: boolean }> } | null = null;

/** ?date=<Athar date index> coins born that day · ?w=<wallet> coins held and launched · ?badges=1 which creators also hold Athar days or the official coin. */
export async function GET(req: NextRequest) {
  const q = req.nextUrl.searchParams;
  try {
    await ensureHiddenTable();
    const hidden = new Set(((await prisma.$queryRawUnsafe(`SELECT curve FROM znbt_hidden`)) as { curve: string }[]).map((h) => h.curve));
    const snap = await readSnapshot();
    const coins = snap?.coins ?? [];
    const ref = (c: (typeof coins)[number]) => coinRef(c, HOSTING.gateUrl);

    if (q.has("date")) {
      const date = Number(q.get("date"));
      if (!/^\d{1,5}$/.test(q.get("date") || "") || date >= ATHAR_DATES) return json({ born: [] }, 60, 400);
      return json({ born: coinsBornOn(coins, date, hidden).slice(0, 20).map(ref) }, 120);
    }
    if (q.has("w")) {
      const w = q.get("w") || "";
      if (!/^[A-Za-z0-9_:-]{48,70}$/.test(w)) return json({ held: [], created: [] }, 60, 400);
      const { Address } = await import("@ton/core");
      const raw = (a: string) => { try { return Address.parse(a).toRawString(); } catch { return a; } };
      const visible = coins.filter((c) => !hidden.has(c.curve));
      const held = await heldCoins(w, visible).catch(() => []);
      return json({ held: held.map((h) => ref(h.coin)), created: visible.filter((c) => raw(c.creator) === raw(w)).map(ref) }, 60);
    }
    if (q.has("badges")) {
      if (!badgeCache || Date.now() - badgeCache.at > 10 * 60_000) {
        const creators = [...new Set(coins.filter((c) => !hidden.has(c.curve)).map((c) => c.creator))].slice(0, 25);
        // the official coin is the one the platform owner launched under that symbol (a copycat with the same symbol does not count)
        const official = coins.filter((c) => c.symbol === "ZNBt" && c.creator === OWNER_WALLET);
        const badges: Record<string, { athar: number; holder: boolean }> = {};
        for (const w of creators) {   // one at a time: the public chain API is rate limited
          const [athar, held] = await Promise.all([atharTokensOf(w), heldCoins(w, official).catch(() => [])]);
          if (athar.length || held.length) badges[w] = { athar: athar.length, holder: held.length > 0 };
        }
        badgeCache = { at: Date.now(), badges };
      }
      return json({ badges: badgeCache.badges }, 600);
    }
    return json({ error: "bad_request" }, 60, 400);
  } catch { return json({ born: [], held: [], created: [], badges: {} }, 15, 503); }
}
