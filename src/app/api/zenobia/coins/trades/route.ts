import { NextRequest, NextResponse } from "next/server";
import { readSnapshot, recentTrades } from "@/lib/znbtIndex";
import { ensureHiddenTable } from "@/lib/znbtHideDb";

export const dynamic = "force-dynamic";

/** Public: confirmed trades read from the chain. ?c=<curve> for one coin (up to 500), without it the latest of the whole platform. */
export async function GET(req: NextRequest) {
  const c = req.nextUrl.searchParams.get("c") || "";
  if (c && !/^[A-Za-z0-9_-]{48}$/.test(c)) return NextResponse.json({ trades: [] }, { status: 400 });
  const limit = Number(req.nextUrl.searchParams.get("limit")) || 30;
  try {
    await ensureHiddenTable();
    const [rows, snap] = await Promise.all([recentTrades(c || null, limit), readSnapshot()]);
    const names = new Map((snap?.coins ?? []).map((x) => [x.curve, x.symbol]));
    return NextResponse.json(
      { trades: rows.map((t) => ({ ...t, symbol: names.get(t.curve) ?? "" })), updatedAt: snap?.updatedAt ?? 0 },
      { headers: { "Cache-Control": "public, s-maxage=20, stale-while-revalidate=60" } },
    );
  } catch { return NextResponse.json({ trades: [], updatedAt: 0 }); }
}
