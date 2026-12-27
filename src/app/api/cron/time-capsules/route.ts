import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";

// Delivers every CAPSULE_BOT capsule whose date has come (runs daily, see
// vercel.json). A FRIEND capsule nobody claimed goes back to its sender.
// A blocked/deleted recipient (Telegram 403) is marked delivered so it is
// not retried forever; any other failure is left for tomorrow's run.
export const maxDuration = 60;

function fmt(d: Date): string {
  return d.toLocaleDateString("ar", { year: "numeric", month: "long", day: "numeric" });
}

export async function GET(req: NextRequest) {
  const auth = req.headers.get("authorization");
  const isAuthorized = !!process.env.CRON_SECRET && (!!process.env.CRON_SECRET && (auth === `Bearer ${process.env.CRON_SECRET}`));
  if (!isAuthorized) return NextResponse.json({ error: "unauthorized" }, { status: 401 });

  // only active bots: capsules of a stopped bot used to stay at the head of the queue and take the whole batch
  const bots = await prisma.bot.findMany({ where: { template: "CAPSULE_BOT", isActive: true }, select: { id: true, token: true } });
  const tokens = new Map(bots.map((b) => [b.id, b.token]));
  const due = await prisma.capsule.findMany({
    where: { botId: { in: [...tokens.keys()] }, deliveredAt: null, deliverAt: { lte: new Date() } },
    orderBy: { deliverAt: "asc" },
    take: 300,
  });
  let delivered = 0;
  let failed = 0;

  for (const c of due) {
    const token = tokens.get(c.botId);
    if (!token) continue;

    const toFriend = c.kind === "FRIEND" && c.recipientId;
    const target = c.kind === "SELF" ? c.senderId : c.recipientId || c.senderId;
    const text = toFriend
      ? `🎁 وصلتك كبسولة من الماضي!\n\nكتبها لك صديقك بتاريخ ${fmt(c.created_at)}:\n\n«${c.text}»\n\n⏳ اكتب أنت أيضاً كبسولة لمستقبلك من القائمة.`
      : c.kind === "SELF"
        ? `⏳ وصلتك كبسولة من الماضي!\n\nكتبتها لنفسك بتاريخ ${fmt(c.created_at)}:\n\n«${c.text}»\n\nكيف حالك الآن مقارنةً بذلك اليوم؟ 💭`
        : `↩️ لم يفتح صديقك رابط كبسولتك في الوقت المناسب، فتعود إليك رسالتك التي كتبتها بتاريخ ${fmt(c.created_at)}:\n\n«${c.text}»`;

    try {
      const res = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: Number(target), text }),
      });
      const data = await res.json().catch(() => ({}));
      // blocked bot, deleted account or a chat that no longer exists: retrying tomorrow cannot succeed
      if (data?.ok || data?.error_code === 403 || /chat not found/i.test(String(data?.description || ""))) {
        await prisma.capsule.update({ where: { id: c.id }, data: { deliveredAt: new Date() } });
        if (data?.ok) delivered++;
        else failed++;
      } else {
        failed++;
      }
    } catch {
      failed++;
    }
  }

  return NextResponse.json({ ok: true, due: due.length, delivered, failed });
}
