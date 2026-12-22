import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { bindSiteBot, checkSiteAdUsdt, creditBanner, notifyAdminText } from "@/lib/siteAds";
import { adReportUrl } from "@/lib/adStats";

export async function POST(req: NextRequest) {
  const body = await req.json().catch(() => ({}));
  const code = String(body.code || "").trim().toUpperCase();
  const ad = await prisma.siteBannerAd.findUnique({ where: { reservationCode: code } });
  if (!ad) return NextResponse.json({ error: "الكود غير موجود." }, { status: 404 });
  // «I paid»: check the chain right now. An unpaid banner stays PENDING_PAYMENT (it used to be moved to PENDING_APPROVAL with an approve button for the owner, which let
  // banners go live unpaid); it activates by itself the moment the payment is matched.
  let paid = ad.paymentStatus === "PAID";
  if (!paid) paid = (await checkSiteAdUsdt(code).catch(() => ({ paid: false }))).paid;
  await bindSiteBot().catch(() => null);
  await creditBanner(code).catch(() => null);
  await notifyAdminText(
    `${paid ? "✅ دفع مؤكد" : "⏳ بانتظار الدفع (لا إجراء مطلوب منك: يُفعَّل آليًا عند وصوله)"} · بنر ${code}\nالعنوان: ${ad.altText}\nالرابط: ${ad.targetUrl}\nالمدة: ${ad.durationDays} يوم · السعر: ${ad.totalPrice}$`,
    code, "none",
  ).catch(() => null);
  return NextResponse.json({
    ok: true,
    status: paid ? "تم تأكيد الدفع؛ يُفحص الإعلان آليًا ويُفعَّل خلال دقائق." : "لم يصل الدفع بعد. أرسل المبلغ المميَّز بالضبط؛ يُفعَّل إعلانك آليًا فور وصوله.",
    reportUrl: adReportUrl(code) || undefined, // the advertiser's private views/clicks report
  });
}
