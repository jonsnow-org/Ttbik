import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { sendPersonalMessages } from "@/lib/botBroadcast";
import { streaksAtRisk } from "@/lib/streakBotLogic";

// Daily "don't break your streak" nudge for STREAK_BOT (docs/claude-feature-backlog.md
// item 5) — runs once a day (see vercel.json), well after midnight UTC so
// `lastCheckInDate !== today` reliably means "hasn't checked in today yet"
// for the whole run. Only messages a user who has at least one category
// with an active streak (currentStreak > 0) still uncompleted for today —
// a brand-new user with no streak yet gets no reminder, same reasoning as
// every other broadcast on this platform (don't spam people who never
// engaged).
export const maxDuration = 300;

const CATEGORY_TITLES: Record<string, string> = {
  fasting: "🌙 الصيام",
  prayer: "🕌 الصلاة",
  reading: "📖 القراءة",
  exercise: "🏃 الرياضة",
  quiz: "🧠 سؤال اليوم",
};

export async function GET(req: NextRequest) {
  const auth = req.headers.get("authorization");
  const isAuthorized = !!process.env.CRON_SECRET && (auth === `Bearer ${process.env.CRON_SECRET}`);
  if (!isAuthorized) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }

  const bots = await prisma.bot.findMany({ where: { template: "STREAK_BOT", isActive: true }, select: { id: true, token: true } });

  let sent = 0;
  let candidates = 0;

  for (const b of bots) {
    const visits = await prisma.botVisit.findMany({ where: { botId: b.id }, select: { tgUserId: true } });
    // one query for all of this bot's people (it was one query per person, which ran out of time as the list grew)
    const users = await prisma.streakUser.findMany({ where: { id: { in: visits.map((v) => v.tgUserId) }, isBanned: false }, include: { streaks: true } });
    const texts = new Map<string, string>();
    for (const user of users) {
      if (user.mutedUntil && user.mutedUntil > new Date()) continue;
      const atRisk = streaksAtRisk(user.streaks);
      if (atRisk.length === 0) continue;
      const lines = atRisk.map((s) => `${CATEGORY_TITLES[s.category] || s.category}: 🔥 ${s.currentStreak} يوم`).join("\n");
      texts.set(user.id, `⏰ لا تفوّت سلسلتك اليوم!\n\n${lines}\n\nسجّل الآن قبل انتهاء اليوم للحفاظ عليها.`);
    }
    candidates += texts.size;
    sent += (await sendPersonalMessages(b.token, texts)).sent;
  }

  return NextResponse.json({ ok: true, candidates, sent });
}
