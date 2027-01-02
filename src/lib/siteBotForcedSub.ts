// The platform bot (@Admen10bot) has no row in the Bot table, so its «قناة الاشتراك الإجباري» is kept in bot_settings.
import { Bot as TelegramBot } from "grammy";
import { prisma } from "@/lib/prisma";
import { handleForcedSub } from "@/lib/forcedSub";

const KEY = "site_forced_channel";

async function channel(): Promise<string | null> {
  try {
    const rows = (await prisma.$queryRawUnsafe(`SELECT value::text AS value FROM bot_settings WHERE key=$1`, KEY)) as { value: string }[];
    return rows[0]?.value?.replace(/^"|"$/g, "") || null;
  } catch { return null; }   // unreadable = no gate: a database hiccup never locks people out
}

const save = (value: string | null) => value
  ? prisma.$executeRawUnsafe(`INSERT INTO bot_settings (key, value, updated_at) VALUES ($1, to_jsonb($2::text), now()) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()`, KEY, value).then(() => undefined)
  : prisma.$executeRawUnsafe(`DELETE FROM bot_settings WHERE key=$1`, KEY).then(() => undefined);

/** true = handled here (the owner's setting step, or a visitor asked to join first). */
export async function siteBotForcedSub(token: string, ownerId: string, update: any): Promise<boolean> {
  return handleForcedSub(new TelegramBot(token), { id: "site", template: "SITE_BOT", ownerId, requiredChannel: await channel(), save }, update);
}
