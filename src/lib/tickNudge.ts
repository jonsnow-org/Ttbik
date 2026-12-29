import { prismaDb, type Db } from "@/lib/coderAuth";

export const NUDGE_EVERY_MS = 55_000;

/** true for exactly one caller per minute, across all server instances */
export async function claimNudge(nowMs = Date.now(), db: Db = prismaDb): Promise<boolean> {
  await db.exec(`CREATE TABLE IF NOT EXISTS coder_flags (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
  const r = await db.query<{ key: string }>(
    `INSERT INTO coder_flags (key, value, updated_at) VALUES ('tick:nudge', $1, now()) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
     WHERE coder_flags.value ~ '^[0-9]+$' AND (coder_flags.value::bigint < $2 OR coder_flags.value::bigint > $3) RETURNING key`,
    String(nowMs), nowMs - NUDGE_EVERY_MS, nowMs + NUDGE_EVERY_MS,
  );
  return r.length > 0;
}
