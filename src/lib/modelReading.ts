// What a model READ, so that its training can learn from it (owner 2026-12-31 and 2027-01-01: it learns what it reads, the web and what people write to it; passwords never).
// From tools only PUBLIC web text (search, fetched pages, research): never files, mail, repositories, signed-in pages or the computer. From a chat only the person's own words,
// never the model's answer; a message that speaks of a password or a key is not kept at all. Addresses and numbers of people are removed from what is learnt (the weights
// are published; the chat memory itself keeps everything). Each model keeps its own reading, and «انسَ معلوماتي» removes a person's words.
import { createHash } from "crypto";
import { prisma } from "@/lib/prisma";

export type Db = { exec: (sql: string, ...args: unknown[]) => Promise<unknown>; query: <T>(sql: string, ...args: unknown[]) => Promise<T[]> };
/** Said wherever a person starts talking to a model that learns from use (owner 2027-01-01). */
export const LEARNING_NOTICE = {
  ar: "ℹ️ ما تكتبه للنموذج وما يقرؤه من الويب قد يدخل في تدريبه. الرسالة التي فيها كلمة مرور أو مفتاح لا تُستعمل، و«انسَ معلوماتي» يحذف كلامك قبل أن يتدرب عليه.",
  en: "ℹ️ What you write to the model, and what it reads on the web, may be used to train it. A message with a password or a key is never used; \"forget me\" removes your words before it learns them.",
};
export const PUBLIC_READING_TOOLS = new Set(["web_search", "fetch_page", "deep_research"]);
export const LEARNING_MODELS = new Set(["sham", "qalam"]);
const MIN_CHARS = 300;
const MAX_CHARS = 12_000;
const KEEP = 4000; // per model, newest

const sqlDb = (): Db => ({
  exec: (sql, ...args) => prisma.$executeRawUnsafe(sql, ...args),
  query: <T,>(sql: string, ...args: unknown[]) => prisma.$queryRawUnsafe<T[]>(sql, ...args),
});

const SECRET_TALK = /كلمة\s*(ال)?(سر|مرور)|كلمه\s*(ال)?(سر|مرور)|الرقم\s*السري|الرمز\s*السري|رمز\s*(الدخول|التحقق)|pass\s?(word|wd|code|phrase)|\bpwd\b|\bpin\b|\btoken\b|api[ _-]?key|secret|seed phrase|private key|توكن|\b(sk|ghp|gho|github_pat|hf)[-_][\w-]{8,}|\b\d{8,10}:[\w-]{30,}/i;
const MIN_WORDS_CHARS = 40;

/** What may be learnt from one message a person wrote, or "" (too short to teach anything, or it speaks of a secret). */
export function learnableWords(text: string): string {
  if (SECRET_TALK.test(String(text || ""))) return "";
  const clean = cleanReading(text);
  return clean.length >= MIN_WORDS_CHARS ? clean : "";
}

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
    await db.exec(`ALTER TABLE model_reading ADD COLUMN IF NOT EXISTS who TEXT`);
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

const whoOf = (chat: string | number): string => createHash("sha256").update(`reading:${chat}`).digest("hex").slice(0, 24);

/** A person's own words to a model, for its training (best-effort; never the model's answer). */
export async function recordUserWords(model: string, chat: string | number, text: string, db: Db = sqlDb()): Promise<void> {
  const words = learnableWords(text);
  if (!LEARNING_MODELS.has(model) || !words) return;
  try {
    await table(db);
    await db.exec(`INSERT INTO model_reading (model, sha, text, who) VALUES ($1,$2,$3,$4) ON CONFLICT (model, sha) DO NOTHING`, model, createHash("sha256").update(words).digest("hex"), words, whoOf(chat));
    await db.exec(`DELETE FROM model_reading WHERE model=$1 AND id NOT IN (SELECT id FROM model_reading WHERE model=$1 ORDER BY id DESC LIMIT ${KEEP})`, model);
  } catch { /* best-effort */ }
}

/** Removes what one person wrote from what is still to be learnt (what a model has already learnt stays in its weights). */
export async function forgetUserWords(chat: string | number, db: Db = sqlDb()): Promise<void> {
  try {
    await table(db);
    await db.exec(`DELETE FROM model_reading WHERE who=$1`, whoOf(chat));
  } catch { /* best-effort */ }
}

export async function readingOf(model: string, db: Db = sqlDb()): Promise<string[]> {
  if (!LEARNING_MODELS.has(model)) return [];
  await table(db);
  const rows = await db.query<{ text: string }>(`SELECT text FROM model_reading WHERE model=$1 ORDER BY id DESC LIMIT 1500`, model);
  return rows.map((r) => r.text);
}
