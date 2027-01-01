import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { activateAd, creditBanner, recordSiteAdConversion } from "@/lib/siteAds";
import { logPayment } from "@/lib/moneyLog";
import { adDailyStats, adReportUrl, slaState, totals, MODERATION_SLA_HOURS } from "@/lib/adStats";
import { reviewConfig } from "@/lib/adAutoReview";
import { checkTrc20Transfer, claimChainTx } from "@/lib/usdtVerify";
import { usdtAddress } from "@/lib/usdtWallet";

// Promo moderation queue (protected by src/middleware.ts, /api/admin/:path*).
export const dynamic = "force-dynamic";

export async function GET() {
  const [ads, review] = await Promise.all([
    prisma.siteBannerAd.findMany({ orderBy: { createdAt: "desc" }, take: 200 }).catch(() => []),
    reviewConfig(),
  ]);
  const rows = await Promise.all(ads.map(async (ad) => {
    const t = ad.adStatus === "ACTIVE" || ad.adStatus === "EXPIRED" ? totals(await adDailyStats(ad.reservationCode)) : { views: 0, clicks: 0, ctr: 0 };
    const waiting = ad.adStatus === "PENDING_APPROVAL" ? slaState(ad.createdAt) : null;
    return {
      code: ad.reservationCode, kind: ad.kind, placement: ad.placement, title: ad.altText, targetUrl: ad.targetUrl, bannerUrl: ad.bannerUrl,
      price: ad.totalPrice, days: ad.durationDays, paymentStatus: ad.paymentStatus, adStatus: ad.adStatus,
      createdAt: ad.createdAt, endsAt: ad.endsAt, waitingHours: waiting?.hours ?? null, late: waiting?.late ?? false,
      ...t, reportUrl: ad.paymentStatus === "PAID" ? adReportUrl(ad.reservationCode) : "",
    };
  }));
  const count = (f: (r: (typeof rows)[number]) => boolean) => rows.filter(f).length;
  return NextResponse.json({
    slaHours: MODERATION_SLA_HOURS,
    automaticReview: review.auto,
    stats: {
      queue: count((r) => r.adStatus === "PENDING_APPROVAL"),
      late: count((r) => r.late),
      active: count((r) => r.adStatus === "ACTIVE"),
      awaitingPayment: count((r) => r.adStatus === "PENDING_PAYMENT"),
      paidUsd: Math.round(rows.filter((r) => r.paymentStatus === "PAID").reduce((s, r) => s + r.price, 0) * 100) / 100,
    },
    ads: rows,
  });
}

export async function POST(req: NextRequest) {
  const body = await req.json().catch(() => ({}));
  const code = String(body.code || "").toUpperCase();
  const action = String(body.action || "");
  const ad = await prisma.siteBannerAd.findUnique({ where: { reservationCode: code } }).catch(() => null);
  if (!ad) return NextResponse.json({ error: "not found" }, { status: 404 });
  if (action === "confirm_paid") {
    if (ad.paymentStatus === "PAID") return NextResponse.json({ error: "هذا الإعلان مدفوع بالفعل." }, { status: 400 });
    // 2026-12-22: a «confirm paid» with no proof marked banners PAID although no transaction existed (two on that day), and the Telegram approve button did the same.
    // Now a manual confirmation needs the transaction hash of a real USDT (TRC20) transfer to the owner's address for at least the price, confirmed on-chain and never used before.
    const hash = String(body.proof || "").trim();
    if (!hash) return NextResponse.json({ error: "لا يُقبل تأكيد دفع بلا إثبات: ألصق هاش معاملة USDT (TRC20). وإن كان الإعلان إعلانك أنت فاستعمل «تفعيل مجاني»." }, { status: 400 });
    const v = await checkTrc20Transfer(hash, usdtAddress(), ad.totalPrice).catch((e) => ({ status: "pending" as const, reason: String(e?.message || e).slice(0, 100) }));
    if (v.status !== "ok") return NextResponse.json({ error: `لم يُتحقق من الدفع على السلسلة: ${v.reason}` }, { status: 400 });
    if (!(await claimChainTx(hash, "banner", code))) return NextResponse.json({ error: "هذا الهاش استُعمل لطلب آخر." }, { status: 400 });
    const moved = await prisma.siteBannerAd.updateMany({
      where: { reservationCode: code, paymentStatus: { not: "PAID" } },
      data: { paymentStatus: "PAID", adStatus: ad.adStatus === "PENDING_PAYMENT" ? "PENDING_APPROVAL" : ad.adStatus },
    });
    if (moved.count !== 1) return NextResponse.json({ error: "تغيرت حالة الإعلان أثناء تأكيد الدفع. راجع سجل الدفع قبل إعادة المحاولة." }, { status: 409 });
    await creditBanner(code).catch(() => null);
    await logPayment("banner", code, ad.totalPrice, "usdt_chain", hash.toLowerCase().replace(/^0x/, ""));
    await recordSiteAdConversion("site_ad_payment_confirmed");
    const { autoReviewSiteAd } = await import("@/lib/adAutoReview");
    const review = await autoReviewSiteAd(code).catch(() => "manual" as const);
    return NextResponse.json({ ok: true, review });
  } else if (action === "owner_free") {
    // the owner's own (or test) banner: live without payment, never counted as revenue (paymentStatus stays OWNER_FREE, not PAID)
    const now = new Date();
    await prisma.siteBannerAd.update({ where: { reservationCode: code }, data: { paymentStatus: ad.paymentStatus === "PAID" ? "PAID" : "OWNER_FREE", adStatus: "ACTIVE", startsAt: now, endsAt: new Date(now.getTime() + ad.durationDays * 86400000) } });
  } else if (action === "activate") {
    if (ad.paymentStatus !== "PAID") return NextResponse.json({ error: "غير مدفوع بعد — أكّد الدفع أولاً" }, { status: 400 });
    await activateAd(code);
  } else if (action === "reject") {
    await prisma.siteBannerAd.update({ where: { reservationCode: code }, data: { adStatus: "REJECTED", paymentStatus: ad.paymentStatus === "PAID" ? "REFUND_REVIEW" : ad.paymentStatus } });
  } else {
    return NextResponse.json({ error: "unknown action" }, { status: 400 });
  }
  return NextResponse.json({ ok: true });
}
