import { publicSiteUrl } from "@/lib/siteUrl";
import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { createInvoice, isNowPaymentsConfigured } from "@/lib/nowpayments";
import { checkSiteAdUsdt, recordSiteAdConversion, siteAdStarsInvoice, siteAdUsdtQuote } from "@/lib/siteAds";
import { gateUrl } from "@/lib/hostingOps";
import { usdtAddress, usdtNetwork } from "@/lib/usdtWallet";
import { availableChains, type Chain } from "@/lib/chainDeposits";

export async function POST(req: NextRequest) {
  const body = await req.json().catch(() => ({}));
  const code = String(body.code || "").trim().toUpperCase();
  const method = body.method === "usdt" ? "usdt" : body.method === "usdt-check" ? "usdt-check" : body.method === "stars" ? "stars" : "nowpayments";
  const ad = await prisma.siteBannerAd.findUnique({ where: { reservationCode: code } });
  if (!ad) return NextResponse.json({ error: "الكود غير موجود." }, { status: 404 });
  if (method === "usdt-check") {
    // the buyer's page polls this; the cron /api/cron/auto-money also sweeps every open quote
    const r = await checkSiteAdUsdt(code).catch(() => ({ paid: false }));
    return NextResponse.json({ paid: r.paid, code });
  }
  if (ad.paymentStatus === "PAID") return NextResponse.json({ error: "هذا الحجز مدفوع." }, { status: 400 });

  if (method === "stars") {
    // ⭐ opens in Telegram; the site bot confirms the payment and the ad goes to review automatically
    const r = await siteAdStarsInvoice(ad);
    if (!r.ok) return NextResponse.json({ error: r.error }, { status: 400 });
    await recordSiteAdConversion("site_ad_payment_started");
    return NextResponse.json({ invoiceUrl: r.link, stars: r.stars, code });
  }
  if (method === "usdt") {
    // the owner's four receiving addresses (USDT TRC20 default, TRX, DOGE, TON): one committed address per network, src/lib/usdtWallet.ts
    const wanted = String(body.chain || "USDT_TRC20");
    const chain = (availableChains() as string[]).includes(wanted) ? (wanted as Chain) : "USDT_TRC20";
    const q = await siteAdUsdtQuote(ad, chain).catch(() => null);
    if (q?.ok) {
      await recordSiteAdConversion("site_ad_payment_instructions_shown");
      return NextResponse.json({ auto: true, method: "usdt", amount: q.amount, usd: q.usd, usdt: q.address, network: q.network, asset: q.asset, chain: q.chain, expiresInMin: q.expiresInMin, code });
    }
    await recordSiteAdConversion("site_ad_payment_instructions_shown");
    return NextResponse.json({
      manual: true,
      method: "usdt",
      amount: ad.totalPrice,
      usdt: usdtAddress(),
      network: usdtNetwork(),
      note: "حوّل المبلغ ثم أدخل كود الحجز في الخانة السفلية.",
    });
  }
  if (!isNowPaymentsConfigured()) {
    return NextResponse.json({ error: "فاتورة العملات غير مفعّلة. اختر تحويل USDT." }, { status: 400 });
  }
  // the IPN must reach the live engine: never the paused vercel.app address
  const base = publicSiteUrl();
  const result = await createInvoice({
    priceAmount: ad.totalPrice,
    orderId: code,
    orderDescription: `Sham AI banner ${code}`,
    ipnCallbackUrl: `${base}/api/ads/ipn`,
    successUrl: `${base}/advertise?code=${code}&paid=1`,
    cancelUrl: `${base}/advertise?code=${code}`,
  });
  if (!result.ok) return NextResponse.json({ error: result.error }, { status: 502 });
  await recordSiteAdConversion("site_ad_payment_started");
  return NextResponse.json({ invoiceUrl: result.invoiceUrl, code });
}
