/**
 * Wallet top-ups paid with Telegram Stars, received and credited by the platform bot (@Admen10bot), whichever bot the member is in.
 * The member's bot only shows a button with an invoice link created by the platform bot; the platform bot's webhook approves the
 * pre-checkout (own payload, XTR) and credits the member's balance in that bot's own ledger, exactly once per Telegram charge id.
 * Labels match the ones the bots used themselves ("adbot-stars" …), so an old invoice paid in the old bot and a new one can never both credit.
 */
import { prisma } from "@/lib/prisma";
import { creditStarsPayment, parseStarsPayload, starsPayload, usdForStars } from "@/lib/starsPayment";
import { siteBotInvoiceLink } from "@/lib/siteAds";

export const DEPOSIT_KINDS = ["ADBOT_DEPOSIT", "JOBS_DEPOSIT", "MATCH_DEPOSIT", "CONFESSION_DEPOSIT"] as const;
export type DepositKind = (typeof DEPOSIT_KINDS)[number];
export const isDepositKind = (k: string): k is DepositKind => (DEPOSIT_KINDS as readonly string[]).includes(k);

const TITLE: Record<DepositKind, string> = {
  ADBOT_DEPOSIT: "شحن رصيد المحفظة",
  JOBS_DEPOSIT: "شحن رصيد بوت فرص العمل",
  MATCH_DEPOSIT: "شحن رصيد بوت الزواج",
  CONFESSION_DEPOSIT: "شحن رصيد بوت الاعترافات",
};

/** An invoice link created by the platform bot for this member's top-up (stars = one of STAR_DEPOSIT_TIERS). */
export async function depositInvoiceLink(kind: DepositKind, userId: string, stars: number): Promise<{ ok: true; link: string } | { ok: false; error: string }> {
  if (!Number.isInteger(stars) || stars < 1 || stars > 20000) return { ok: false, error: "باقة غير صالحة." };
  const r = await siteBotInvoiceLink({ title: TITLE[kind], description: `شحن $${usdForStars(stars).toFixed(2)} في رصيدك عبر نجوم تيليجرام`, payload: starsPayload(kind, userId), usd: usdForStars(stars), label: "شحن" });
  return r.ok ? { ok: true, link: r.link } : { ok: false, error: r.error };
}

/** The chat message a bot sends instead of its own invoice: one button that opens the platform bot's invoice. */
export async function sendDepositButton(tgApi: { sendMessage: (chat: number, text: string, other?: Record<string, unknown>) => Promise<unknown> }, chatId: number, kind: DepositKind, userId: string, stars: number): Promise<boolean> {
  const r = await depositInvoiceLink(kind, userId, stars).catch(() => null);
  if (!r || !r.ok) { await tgApi.sendMessage(chatId, r && !r.ok ? r.error : "تعذّر إنشاء فاتورة النجوم الآن، حاول بعد قليل.").catch(() => null); return false; }
  await tgApi.sendMessage(chatId, `⭐ ادفع ${stars} نجمة (≈ $${usdForStars(stars).toFixed(2)}). الدفع يتم في بوت المنصة ويُضاف الرصيد هنا تلقائيًا.`, { reply_markup: { inline_keyboard: [[{ text: `⭐ ادفع ${stars}`, url: r.link }]] } }).catch(() => null);
  return true;
}

/** Credits a confirmed Stars payment to the right ledger exactly once. `duplicate` = this charge was already credited. */
export async function creditStarsDeposit(kind: DepositKind, userId: string, stars: number, chargeId: string): Promise<{ outcome: "ok" | "duplicate" | "retry"; usd: number; balance: number }> {
  const usd = usdForStars(stars);
  const label = { ADBOT_DEPOSIT: "adbot-stars", JOBS_DEPOSIT: "jobs-stars", MATCH_DEPOSIT: "match-stars", CONFESSION_DEPOSIT: "confession-stars" }[kind];
  const data = { userId, amount: usd, currency: "stars", type: "DEPOSIT", status: "COMPLETED", txHash: chargeId };
  const outcome = await creditStarsPayment(
    label,
    async (tx) => {
      if (kind === "ADBOT_DEPOSIT") await tx.transaction.create({ data: { ...data, botId: null } });
      else if (kind === "JOBS_DEPOSIT") await tx.jobsTransaction.create({ data });
      else if (kind === "MATCH_DEPOSIT") await tx.matchTransaction.create({ data });
      else await tx.confessionTransaction.create({ data });
    },
    async (tx) => {
      const inc = { balance: { increment: usd } };
      if (kind === "ADBOT_DEPOSIT") await tx.user.update({ where: { id: userId }, data: inc });
      else if (kind === "JOBS_DEPOSIT") await tx.jobsUser.update({ where: { id: userId }, data: inc });
      else if (kind === "MATCH_DEPOSIT") await tx.matchUser.update({ where: { id: userId }, data: inc });
      else await tx.confessionUser.update({ where: { id: userId }, data: inc });
    },
  );
  const row = await (kind === "ADBOT_DEPOSIT" ? prisma.user.findUnique({ where: { id: userId }, select: { balance: true } })
    : kind === "JOBS_DEPOSIT" ? prisma.jobsUser.findUnique({ where: { id: userId }, select: { balance: true } })
    : kind === "MATCH_DEPOSIT" ? prisma.matchUser.findUnique({ where: { id: userId }, select: { balance: true } })
    : prisma.confessionUser.findUnique({ where: { id: userId }, select: { balance: true } })).catch(() => null);
  return { outcome, usd, balance: Number(row?.balance || 0) };
}

/** Pre-checkout rule: a top-up is approved only for the payer's own payload, in Stars. */
export function depositPreCheckoutOk(payload: string, currency: string, fromId: string): boolean {
  const p = parseStarsPayload(String(payload || ""));
  return !!p && isDepositKind(p.kind) && p.userId === String(fromId) && currency === "XTR";
}

/** Tells the member in the bot they are using (their balance lives there), in case they never opened the platform bot. Best effort. */
export async function notifyDepositInOwnBot(kind: DepositKind, userId: string, text: string): Promise<void> {
  try {
    let token: string | undefined;
    if (kind === "ADBOT_DEPOSIT") {
      const u = await prisma.user.findUnique({ where: { id: userId }, select: { botId: true } });
      if (u?.botId) token = (await prisma.bot.findUnique({ where: { id: u.botId }, select: { token: true } }))?.token;
    } else {
      const template = { JOBS_DEPOSIT: "JOBS_BOT", MATCH_DEPOSIT: "MARRIAGE_BOT", CONFESSION_DEPOSIT: "CONFESSION_BOT" }[kind];
      token = (await prisma.bot.findFirst({ where: { template, isActive: true }, select: { token: true } }))?.token;
    }
    if (!token) return;
    await fetch(`https://api.telegram.org/bot${token}/sendMessage`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ chat_id: userId, text }) });
  } catch {
    /* the credit is already done; the notice is a courtesy */
  }
}
