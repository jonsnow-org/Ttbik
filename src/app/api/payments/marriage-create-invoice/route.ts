import { NextResponse } from "next/server";

/**
 * Legacy MARRIAGE_BOT multi-crypto checkout is retired. Telegram requires
 * digital goods/services sold inside bots and Mini Apps to use Stars (XTR).
 * Keep this endpoint explicit so old payment pages cannot create new invoices;
 * the existing webhook remains available to settle invoices issued earlier.
 */
export async function POST() {
  return NextResponse.json(
    { error: "شحن الميزات الرقمية في بوت تيليجرام متاح عبر نجوم تيليجرام فقط. افتح «💰 رصيدي وإيداع» داخل البوت." },
    { status: 410 },
  );
}
