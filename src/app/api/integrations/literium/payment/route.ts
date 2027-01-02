import { NextRequest, NextResponse } from "next/server";
import { isProofRef, recordLiteriumPayment } from "@/lib/literiumBridge";
import { isRateLimited } from "@/lib/rateLimit";
import { notifyAdminText } from "@/lib/siteAds";

export const dynamic = "force-dynamic";

// Literium's «a top-up settled» notice. The body is only a reference; see src/lib/literiumBridge.ts for why that is enough.
export async function POST(req: NextRequest) {
  if (isRateLimited("literium-bridge", 60, 60_000)) return NextResponse.json({ ok: false }, { status: 429 });
  const body = await req.json().catch(() => null);
  if (!isProofRef(body?.ref)) return NextResponse.json({ ok: false }, { status: 400 });
  const r = await recordLiteriumPayment(body.ref);
  if (r.ok && r.fresh) await notifyAdminText(`💰 ليتيريوم: إيداع $${r.usd!.toFixed(2)} مؤكد عبر NOWPayments. سُجّل في الخزينة.`, "LITERIUM", "none").catch(() => null);
  return NextResponse.json({ ok: r.ok }, { status: r.ok ? 200 : 422 });
}
