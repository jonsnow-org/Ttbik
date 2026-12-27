import { NextRequest, NextResponse } from "next/server";
import { sweepSponsorUsdt } from "@/lib/khatma/khatma";
import { retryPendingPrizes, settleDueSponsors } from "@/lib/contests/prizes";
import { remitSweep } from "@/lib/remit/listings";
import { sweepSiteAdUsdt } from "@/lib/siteAds";
import { sweepAdReviews } from "@/lib/adAutoReview";
import { deliverBotCode } from "@/lib/botSalesChat";
import { codeMessage, sweepBotOrdersUsdt } from "@/lib/botSales";
import { gateUrl } from "@/lib/hostingOps";
import { sweepTemplateSales } from "@/lib/templateSales";
import { sweepPromoUsdt } from "@/lib/promote";
import { runAutoApprovalSweeps } from "@/lib/autoApprove/sweeps";

// Everything that used to need the owner, done on a schedule (vercel.json crons, run by the site-crons workflow against the gate):
// USDT (TRC20) payments matched on-chain and activated, ended contest slots settled and prizes delivered, remittance listings
// expired and reminded. Each step is idempotent, so overlapping runs are harmless.
export const dynamic = "force-dynamic";
export const maxDuration = 120;
export async function GET(req: NextRequest) {
  const auth = req.headers.get("authorization");
  if (!process.env.CRON_SECRET || auth !== `Bearer ${process.env.CRON_SECRET}`) return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  const step = async <T,>(f: () => Promise<T>) => f().catch((e) => { console.error("auto-money step failed", e); return { error: String(e?.message || e).replace(/\s+/g, " ").trim().slice(-200) }; });
  const sponsorsPaid = await step(sweepSponsorUsdt);
  const siteAdsPaid = await step(sweepSiteAdUsdt);
  const adReviews = await step(sweepAdReviews);
  const botCodes = await step(async () => {
    return sweepBotOrdersUsdt((buyerId, code) => deliverBotCode(buyerId, codeMessage(code, buyerId, gateUrl(), false)));
  });
  const templates = await step(() => sweepTemplateSales((chat, text) => deliverBotCode(chat, text), gateUrl()));
  const promos = await step(sweepPromoUsdt);
  const contests = await step(settleDueSponsors);
  const prizeRetries = await step(retryPendingPrizes);
  const remit = await step(remitSweep);
  // 2026-12-17: the automatic decisions of the bots (orders, bot purchases, withdrawals, dating photos/badges): src/lib/autoApprove/sweeps.ts
  const autoApprovals = await step(runAutoApprovalSweeps);
  return NextResponse.json({ ok: true, sponsorsPaid, siteAdsPaid, adReviews, botCodes, contests, prizeRetries, remit, autoApprovals });
}
