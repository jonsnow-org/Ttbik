import { NextRequest, NextResponse } from "next/server";
import { decisionStats, listDecisions } from "@/lib/autoApprove/audit";

// 🤖 Audit of every automatic decision the bots make (protected by src/middleware.ts, /api/admin/:path*). Read-only.
export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  const q = req.nextUrl.searchParams;
  try {
    const [rows, stats] = await Promise.all([
      listDecisions({ limit: Number(q.get("limit") || 150), bot: q.get("bot") || undefined, verdict: q.get("verdict") || undefined }),
      decisionStats(Number(q.get("days") || 7)),
    ]);
    return NextResponse.json({ ok: true, rows, stats });
  } catch (e) {
    return NextResponse.json({ ok: false, error: e instanceof Error ? e.message : String(e), rows: [], stats: [] }, { status: 500 });
  }
}
