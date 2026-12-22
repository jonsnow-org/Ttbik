import { NextRequest, NextResponse } from "next/server";
import { scanTonDeposits } from "@/services/ton-service";

// Native TON deposit scanner only. AD_BOT platform net profit is tracked separately
// in PlatformSettings and direct USDT/TRC20 campaign receipts use the canonical TRON
// receiver. This cron must never sweep the platform-profit ledger to a TON wallet.
function isAuthorized(req: NextRequest): boolean {
  const auth = req.headers.get("authorization");
  return !!process.env.CRON_SECRET && (auth === `Bearer ${process.env.CRON_SECRET}`);
}

export async function GET(req: NextRequest) {
  if (!isAuthorized(req)) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }
  if (!process.env.MASTER_TON_MNEMONIC || !process.env.MASTER_HOT_WALLET_ADDRESS) {
    return NextResponse.json({ ok: true, skipped: "native TON not configured" });
  }
  try {
    const depositResult = await scanTonDeposits();
    return NextResponse.json({ ok: true, ...depositResult });
  } catch (error: any) {
    return NextResponse.json({ ok: false, error: error.message || "scan failed" }, { status: 500 });
  }
}
