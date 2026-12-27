import { isChatMember } from "@/lib/tgMember";
import { NextRequest, NextResponse } from "next/server";
import { Bot as TelegramBot } from "grammy";
import { prisma } from "@/lib/prisma";

// Anti-cheat retention gate (owner spec, 2026-08-31): a worker who joins a
// Telegram channel just long enough to pass getChatMember and immediately
// leaves shouldn't keep the reward. Runs daily via Vercel Cron (vercel.json)
// and re-checks every TELEGRAM-ad TASK_REWARD from the last 7 days; anyone
// no longer a member gets the reward clawed back and the transaction is
// flipped to REJECTED so it isn't rechecked again.
const RETENTION_DAYS = 7;

function isAuthorized(req: NextRequest): boolean {
  const auth = req.headers.get("authorization");
  return !!process.env.CRON_SECRET && (auth === `Bearer ${process.env.CRON_SECRET}`);
}

export const maxDuration = 300;

export async function GET(req: NextRequest) {
  if (!isAuthorized(req)) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }

  const since = new Date(Date.now() - RETENTION_DAYS * 24 * 60 * 60 * 1000);
  const candidates = await prisma.transaction.findMany({
    where: { type: "TASK_REWARD", status: "COMPLETED", created_at: { gte: since }, txHash: { startsWith: "task_" } },
    // oldest first and a wider window: without an order the same first 500 rows were re-checked every day and the rest never
    orderBy: { created_at: "asc" },
    take: 3000,
  });

  let checked = 0;
  let penalized = 0;
  const botCache = new Map<string, TelegramBot>();

  const deadline = Date.now() + 280_000;
  for (const tx of candidates) {
    if (Date.now() > deadline) break;
    const adId = tx.txHash?.match(/^task_(.+)_[^_]+$/)?.[1];
    if (!adId) continue;
    const ad = await prisma.ad.findUnique({ where: { id: adId } });
    if (!ad || ad.type !== "TELEGRAM") continue;
    checked++;

    let bot = botCache.get(ad.botId);
    if (!bot) {
      const botRow = await prisma.bot.findUnique({ where: { id: ad.botId } });
      if (!botRow) continue;
      bot = new TelegramBot(botRow.token);
      botCache.set(ad.botId, bot);
    }

    let stillMember = true;
    try {
      const member = await bot.api.getChatMember(ad.content, Number(tx.userId));
      stillMember = isChatMember(member);
    } catch {
      // Inconclusive (bot no longer admin, channel deleted, rate limit) —
      // never penalize on a check we can't actually confirm.
      continue;
    }
    if (stillMember) continue;

    // claim the reward row first, so an overlapping or repeated run can never claw the same reward back twice
    const clawed = await prisma.$transaction(async (db) => {
      const claim = await db.transaction.updateMany({ where: { id: tx.id, status: "COMPLETED" }, data: { status: "REJECTED" } });
      if (claim.count !== 1) return false;
      await db.user.update({ where: { id: tx.userId }, data: { balance: { decrement: Number(tx.amount) } } });
      await db.transaction.create({
        data: { userId: tx.userId, botId: tx.botId, amount: -Number(tx.amount), currency: "internal", type: "PENALTY", status: "COMPLETED" },
      });
      return true;
    });
    if (!clawed) continue;
    penalized++;

    await bot.api
      .sendMessage(Number(tx.userId), `⚠️ لاحظنا مغادرتك للقناة قبل انتهاء فترة المراجعة (7 أيام)، لذلك تم خصم ${Number(tx.amount).toFixed(2)}$ من رصيدك.`)
      .catch(() => null);
  }

  return NextResponse.json({ ok: true, checked, penalized });
}
