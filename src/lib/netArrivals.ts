// Which of our own projects sends people to the two coin bots (owner, 2027-01-02: measure before promoting more). A network link carries
// «?start=n_<project>»; the coin bot records the first such project per person. Nothing else is stored and nothing is paid for it.
import { prisma } from "@/lib/prisma";

export type CoinBot = "zenobia" | "palmyra";

export const arrivalSource = (payload: string): string | null => /^n_([a-z]{1,20})$/.exec(String(payload || "").trim())?.[1] ?? null;

let ready: Promise<void> | null = null;
function ensure(): Promise<void> {
  if (!ready) ready = prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS net_arrival (bot TEXT NOT NULL, tg_user_id TEXT NOT NULL, source TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (bot, tg_user_id))`).then(() => undefined).catch((e) => { ready = null; throw e; });
  return ready;
}

/** Best effort: a failed count never blocks the bot's welcome. */
export async function recordArrival(bot: CoinBot, tgUserId: string, payload: string): Promise<void> {
  const source = arrivalSource(payload);
  if (!source) return;
  try {
    await ensure();
    await prisma.$executeRawUnsafe(`INSERT INTO net_arrival (bot, tg_user_id, source) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING`, bot, tgUserId, source);
  } catch { /* counting only */ }
}

/** The owner's «/sources»: people per sending project, all time and the last 7 days. */
export async function arrivalsReport(): Promise<string> {
  await ensure();
  const rows = (await prisma.$queryRawUnsafe(
    `SELECT bot, source, count(*)::int AS total, (count(*) FILTER (WHERE created_at > now() - interval '7 days'))::int AS week FROM net_arrival GROUP BY bot, source ORDER BY total DESC LIMIT 40`,
  )) as { bot: string; source: string; total: number; week: number }[];
  if (!rows.length) return "📊 لم يصل أحد بعد عبر روابط مشاريعنا إلى بوتي العملات.";
  return "📊 من أين وصلوا إلى بوتي العملات (الكل / آخر 7 أيام):\n" + rows.map((r) => `${r.bot} ← ${r.source}: ${r.total} / ${r.week}`).join("\n");
}
