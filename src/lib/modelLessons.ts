// Pictures and sounds a model was TAUGHT from (owner 2026-12-31: it learns from what it sees and hears). Only an explicit lesson from the platform owner
// («/علّم وصف» on a photo or a recording): never media that merely passed by, because a model's weights may be published.
// Sham 1 keeps its lessons through its own host (understand_media with `teach`); this store is Qalam's, read by its training round.
import { createHash } from "crypto";
import { prisma } from "@/lib/prisma";

export type Db = { exec: (sql: string, ...args: unknown[]) => Promise<unknown>; query: <T>(sql: string, ...args: unknown[]) => Promise<T[]> };
export type Lesson = { kind: "image" | "audio"; b64: string; caption: string };
export const MAX_B64 = 1_500_000;
const KEEP = 500;

export type TeachCommand = { model: "sham" | "qalam"; caption: string };

/** «/علّم <وصف>» teaches Sham 1, «/علّم قلم <وصف>» teaches Qalam; anything else is not a lesson. */
export function teachCommand(text: string): TeachCommand | null {
  const m = /^\/(?:علّم|علم|teach)(?:@\w+)?\s+([\s\S]+)$/.exec(String(text || "").trim());
  if (!m) return null;
  const rest = m[1].trim();
  const q = /^(?:قلم|qalam)\s+([\s\S]+)$/.exec(rest);
  const caption = (q ? q[1] : rest).replace(/\s+/g, " ").trim().slice(0, 300);
  return caption.length >= 4 ? { model: q ? "qalam" : "sham", caption } : null;
}

const sqlDb = (): Db => ({
  exec: (sql, ...args) => prisma.$executeRawUnsafe(sql, ...args),
  query: <T,>(sql: string, ...args: unknown[]) => prisma.$queryRawUnsafe<T[]>(sql, ...args),
});

let ready: Promise<unknown> | null = null;
async function table(db: Db): Promise<void> {
  ready ||= (async () => {
    await db.exec(`CREATE TABLE IF NOT EXISTS model_media (id BIGSERIAL PRIMARY KEY, model TEXT NOT NULL, sha TEXT NOT NULL, kind TEXT NOT NULL, b64 TEXT NOT NULL, caption TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE (model, sha))`);
  })().catch((e) => { ready = null; throw e; });
  await ready;
}

export async function saveLesson(model: string, l: Lesson, db: Db = sqlDb()): Promise<boolean> {
  if (model !== "qalam" || !l.b64 || l.b64.length > MAX_B64 || (l.kind !== "image" && l.kind !== "audio")) return false;
  await table(db);
  const sha = createHash("sha256").update(`${l.kind}:${l.caption}:${l.b64}`).digest("hex");
  await db.exec(`INSERT INTO model_media (model, sha, kind, b64, caption) VALUES ($1,$2,$3,$4,$5) ON CONFLICT (model, sha) DO NOTHING`, model, sha, l.kind, l.b64, l.caption);
  await db.exec(`DELETE FROM model_media WHERE model=$1 AND id NOT IN (SELECT id FROM model_media WHERE model=$1 ORDER BY id DESC LIMIT ${KEEP})`, model);
  return true;
}

export async function lessonsOf(model: string, db: Db = sqlDb()): Promise<Lesson[]> {
  if (model !== "qalam") return [];
  await table(db);
  return db.query<Lesson>(`SELECT kind, b64, caption FROM model_media WHERE model=$1 ORDER BY id DESC LIMIT 200`, model);
}
