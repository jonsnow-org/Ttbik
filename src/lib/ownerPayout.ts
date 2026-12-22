/**
 * Read-only summary for the AD_BOT platform revenue stream.
 * payoutTask records the net PLATFORM_PROFIT after worker, creator and referral shares.
 * Direct USDT/TRC20 advertiser receipts use the same canonical TRON receiver.
 * This ledger is not a live on-chain wallet balance and must never be swept to itself.
 * Worker and creator balances remain separate liabilities in their own ledgers.
 */
import { prisma } from "@/lib/prisma";
import { OWNER_USDT_TRC20 } from "@/lib/usdtWallet";

/** The platform's canonical TRON receiving address (not an outgoing signing wallet). */
export function ownerPayoutAddress(): string {
  return OWNER_USDT_TRC20;
}

export type OwnerWalletSummary = {
  address: string;
  accumulatedUsd: number;
};

export async function ownerWalletSummary(): Promise<OwnerWalletSummary> {
  const settings = await prisma.platformSettings.findUnique({
    where: { id: 1 },
    select: { accumulatedOwnerProfit: true },
  });
  return {
    address: OWNER_USDT_TRC20,
    accumulatedUsd: Number(settings?.accumulatedOwnerProfit || 0),
  };
}
