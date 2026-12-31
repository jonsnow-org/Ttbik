// What a model READ, so that its training can learn from it (owner 2026-12-31: continuous learning from what it reads and searches).
// Only PUBLIC web text (web search, fetched pages, research): never chats, files, mail, repositories, the browser's signed-in pages or the computer, because a model's weights
// are published. The query is not kept (it may be personal), addresses of people are removed, and each model keeps its own reading.
import { createHash } from "crypto";
import { prisma } from "@/lib/prisma";

export type Db = { exec: (sql: string, ...args: unknown[]) => Promise<unknown>; query: <T>(sql: string, ...args: unknown[]) => Promise<T[]> };
export const PUBLIC_READING_TOOLS = new Set(["web_search", "fetch_page", "deep_research"]);
export const LEARNING_MODELS = new Set(["sham", "qalam"]);
const MIN_CHARS = 300;
const MAX_CHARS = 12_000;
const KEEP = 4000; // per model, newest

const sqlDb = (): Db => ({
  exec: (sql, ...args) => prisma.$executeRawUnsafe(sql, ...args),
  query: <T,>(sql: string, ...args: unknown[]) => prisma.$queryRawUnsafe<T[]>(sql, ...args),
});

export function cleanReading(text: string): string {
  return String(text || "")
    .replace(/[\w.+-]+@[\w-]+\.[\w.]+/g, "[بريد]")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/\b[A-Za-z0-9_-]{32,}\b/g, "")
    .replace(/\+?\d[\d\s().-]{7,}\d/g, "[رقم]")
    .replace(/[ \t]+/g, " ")
    .trim()
    .slice(0, MAX_CHARS);
}

let ready: Promise<unknown> | null = null;
async function table(db: Db): Promise<void> {
  ready ||= (async () => {
    await db.exec(`CREATE TABLE IF NOT EXISTS model_reading (id BIGSERIAL PRIMARY KEY, model TEXT NOT NULL, sha TEXT NOT NULL, text TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE (model, sha))`);
  })().catch((e) => { ready = null; throw e; });
  await ready;
}

/** Best-effort: learning never breaks a task. */
export async function recordReading(model: string, tool: string, result: string, db: Db = sqlDb()): Promise<void> {
  if (!LEARNING_MODELS.has(model) || !PUBLIC_READING_TOOLS.has(tool) || /^\s*error/i.test(result)) return;
  const text = cleanReading(result);
  if (text.length < MIN_CHARS) return;
  try {
    await table(db);
    await db.exec(`INSERT INTO model_reading (model, sha, text) VALUES ($1,$2,$3) ON CONFLICT (model, sha) DO NOTHING`, model, createHash("sha256").update(text).digest("hex"), text);
    await db.exec(`DELETE FROM model_reading WHERE model=$1 AND id NOT IN (SELECT id FROM model_reading WHERE model=$1 ORDER BY id DESC LIMIT ${KEEP})`, model);
  } catch { /* best-effort */ }
}

export async function readingOf(model: string, db: Db = sqlDb()): Promise<string[]> {
  if (!LEARNING_MODELS.has(model)) return [];
  await table(db);
  const rows = await db.query<{ text: string }>(`SELECT text FROM model_reading WHERE model=$1 ORDER BY id DESC LIMIT 1500`, model);
  return rows.map((r) => r.text);
}
