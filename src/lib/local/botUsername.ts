import { prisma } from "@/lib/prisma";
import { sharedCachedString } from "@/lib/sharedCache";

/** @username of the platform's live bot for a template (e.g. MEDICAL_BOT), cached 6 h; "" when none is live. */
export async function templateBotUsername(template: string): Promise<string> {
  return sharedCachedString(`bot-username:${template}`, async () => {
    const row = await prisma.bot.findFirst({ where: { template, isActive: true }, orderBy: { created_at: "asc" }, select: { token: true } }).catch(() => null);
    if (!row) return "";
    const r = await fetch(`https://api.telegram.org/bot${row.token}/getMe`, { signal: AbortSignal.timeout(5000) }).then((x) => x.json()).catch(() => null);
    return String(r?.result?.username || "");
  }, 6 * 3600).catch(() => "");
}
