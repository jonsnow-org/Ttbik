import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { reviewNote } from "@/lib/adAutoReview";

export async function GET(req: NextRequest) {
  const code = req.nextUrl.searchParams.get("code") || "";
  const ad = await prisma.siteBannerAd.findUnique({ where: { reservationCode: code } }).catch(() => null);
  if (ad && (ad.adStatus === "REJECTED" || ad.adStatus === "PENDING_APPROVAL")) {
    // the buyer's page can say what happened to a paid banner (automatic review, 2026-12-15)
    const n = await reviewNote(code);
    return NextResponse.json({ ok: false, state: ad.adStatus, reasons: n?.reasons || [] });
  }
  if (!ad || ad.paymentStatus !== "PAID" || ad.adStatus !== "ACTIVE") return NextResponse.json({ ok: false });
  return NextResponse.json({ ok: true, kind: ad.kind, placement: ad.placement, name: ad.altText, color: ad.bannerUrl, url: ad.targetUrl });
}
