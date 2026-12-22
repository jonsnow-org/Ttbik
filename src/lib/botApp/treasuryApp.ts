/**
 * «الخزينة»: the owner's one page for money, inside the platform bot's (@Admen10bot) Mini App. Read-only: no keys, no transfers.
 * Owner only (SUPER_ADMIN_TELEGRAM_ID). Shows the fixed receiving addresses, what payment_log proved by
 * method and where each method's money sits, the banners paid without proof, and the open payment requests.
 */
import type { Bot as BotRow } from "@prisma/client";
import { prisma } from "@/lib/prisma";
import { moneySummary } from "@/lib/moneyLog";
import { OWNER_DOGE, OWNER_TON_RECEIVE, OWNER_USDT_TRC20 } from "@/lib/usdtWallet";
import type { TgWebAppUser } from "@/lib/match/inline";

export type TreasuryResult = { ok: true; [k: string]: unknown } | { ok: false; error: string; code?: string };

export const TREASURY_ADDRESSES = [
  { coin: "USDT", network: "TRC20 (TRON)", address: OWNER_USDT_TRC20, explorer: `https://tronscan.org/#/address/${OWNER_USDT_TRC20}`, where: "محفظة NC wallet (تجمع في المحفظة الرئيسية ويظهر الرصيد في حسابك هناك)" },
  { coin: "TRX", network: "TRON", address: OWNER_USDT_TRC20, explorer: `https://tronscan.org/#/address/${OWNER_USDT_TRC20}`, where: "نفس عنوان USDT" },
  { coin: "DOGE", network: "Dogecoin", address: OWNER_DOGE, explorer: `https://blockchair.com/dogecoin/address/${OWNER_DOGE}`, where: "محفظة NC wallet" },
  { coin: "TON", network: "TON", address: OWNER_TON_RECEIVE, explorer: `https://tonviewer.com/${OWNER_TON_RECEIVE}`, where: "محفظة NC wallet" },
] as const;

export const isTreasuryOwner = (botRow: Pick<BotRow, "ownerId">, tgId: string | number) => {
  const id = String(tgId);
  const sup = process.env.SUPER_ADMIN_TELEGRAM_ID || "";
  return id === String(botRow.ownerId) || (!!sup && id === sup);
};

export async function handleTreasuryAction(botRow: BotRow, tg: TgWebAppUser, action: string): Promise<TreasuryResult> {
  if (!isTreasuryOwner(botRow, tg.id)) return { ok: false, error: "هذه الصفحة للمالك فقط", code: "private" };
  if (action !== "init" && action !== "refresh") return { ok: false, error: "إجراء غير معروف" };
  const [m30, m365] = await Promise.all([moneySummary(30).catch(() => null), moneySummary(365).catch(() => null)]);
  const open = await prisma.$queryRaw<{ chain: string; usd: number; expires_at: Date; user_id: string }[]>`SELECT chain, usd, expires_at, user_id FROM chain_deposit_requests WHERE status = 'OPEN' AND expires_at > now() ORDER BY created_at DESC LIMIT 20`.catch(() => []);
  const banners = await prisma.siteBannerAd.groupBy({ by: ["paymentStatus", "adStatus"] as const, _count: { id: true } }).catch(() => []);
  return {
    ok: true,
    addresses: TREASURY_ADDRESSES,
    last30: m30,
    last365: m365,
    openRequests: open.map((r) => ({ chain: r.chain, usd: Number(r.usd), expiresAt: r.expires_at, payer: String(r.user_id).slice(0, 6) + "…" })),
    banners: banners.map((b) => ({ paymentStatus: b.paymentStatus, status: b.adStatus, count: (b._count as { id: number }).id })),
    note: "الأرقام من سجل الإثبات payment_log: لا تظهر دفعة بلا إثبات كإيراد. الرصيد الفعلي يُقرأ من NC wallet نفسها.",
  };
}
