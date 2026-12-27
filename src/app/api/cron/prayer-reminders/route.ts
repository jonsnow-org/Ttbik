import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { sendPersonalMessages } from "@/lib/botBroadcast";
import { dailyReminderText, findCity } from "@/lib/prayerBotLogic";

// Daily morning message for PRAYER_BOT (docs/claude-feature-backlog.md item 6):
// today's prayer times for the user's saved city + a dhikr. Only users who
// opted in ("🔔 تفعيل التذكير اليومي") and picked a city get it.
export const maxDuration = 300;

export async function GET(req: NextRequest) {
  const auth = req.headers.get("authorization");
  const isAuthorized = !!process.env.CRON_SECRET && (auth === `Bearer ${process.env.CRON_SECRET}`);
  if (!isAuthorized) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }

  const bots = await prisma.bot.findMany({ where: { template: "PRAYER_BOT", isActive: true }, select: { id: true, token: true } });
  let sent = 0;
  let candidates = 0;

  for (const b of bots) {
    const users = await prisma.prayerUser.findMany({
      where: { botId: b.id, dailyReminder: true, isBanned: false, cityId: { not: null } },
      select: { id: true, cityId: true },
    });
    const texts = new Map<string, string>();
    for (const u of users) {
      const city = findCity(u.cityId);
      if (city) texts.set(u.id, dailyReminderText(city));
    }
    candidates += texts.size;
    // someone who blocked the bot is switched off instead of being tried again every morning
    const r = await sendPersonalMessages(b.token, texts, (id) => prisma.prayerUser.update({ where: { id }, data: { dailyReminder: false } }));
    sent += r.sent;
  }

  return NextResponse.json({ ok: true, candidates, sent });
}
