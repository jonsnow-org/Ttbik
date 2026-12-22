import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { activateAd, checkSiteAdUsdt } from "@/lib/siteAds";

function allowed(req: NextRequest) {
  const key = req.nextUrl.searchParams.get("key") || "";
  const secret = process.env.TELEGRAM_WEBHOOK_SECRET || process.env.NOWPAYMENTS_IPN_SECRET || "";
  return Boolean(secret) && key === secret;
}

export async function GET(req: NextRequest) {
  if (!allowed(req)) return new NextResponse("مرفوض", { status: 401 });
  const code = String(req.nextUrl.searchParams.get("code") || "").toUpperCase();
  // never sets PAID (2026-12-22): only a confirmed payment activates a banner
  const cur = await prisma.siteBannerAd.findUnique({ where: { reservationCode: code } }).catch(() => null);
  if (!cur) return new NextResponse("غير موجود", { status: 404 });
  if (cur.paymentStatus !== "PAID") {
    const chk = await checkSiteAdUsdt(code).catch(() => ({ paid: false }));
    if (!chk.paid) return new NextResponse("غير مدفوع: لا تفعيل بلا دفع مؤكد على السلسلة.", { status: 402 });
  }
  const ad = await activateAd(code);
  if (!ad || ad.adStatus !== "ACTIVE") return new NextResponse("لم يُفعَّل. تأكد أن الدفع مؤكد.", { status: 400 });
  return new NextResponse(`الإعلان ${code} أصبح نشطاً حتى ${ad.endsAt?.toISOString()}`);
}
