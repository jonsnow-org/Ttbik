import { NextRequest, NextResponse } from "next/server";
import { moneySummary } from "@/lib/moneyLog";

// Where the money came from and where it sits, plus the paid banners that have no proof row (protected by src/middleware.ts, /api/admin/:path*).
export const dynamic = "force-dynamic";
export async function GET(req: NextRequest) {
  const days = Math.min(365, Math.max(1, Number(req.nextUrl.searchParams.get("days")) || 30));
  return NextResponse.json(await moneySummary(days).catch((e) => ({ error: String(e?.message || e).slice(0, 120) })));
}
