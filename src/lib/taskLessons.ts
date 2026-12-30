// A model's memory of its OWN finished tasks (the episodic layer with outcomes, after Adam's in Lena9: importance, recency and slow forgetting).
// What was asked, which tools it used, whether it worked, what failed. Before a similar request the model reads one line of it, so a way that failed is not repeated.
// One store per model and per user: no model reads another's experience. The line's words are the SAME ones training shows (sham_tools_data.lesson_line).
import { prisma } from "@/lib/prisma";

export type Db = { exec: (sql: string, ...args: unknown[]) => Promise<unknown>; query: <T>(sql: string, ...args: unknown[]) => Promise<T[]> };
export type Episode = { request: string; used: string[]; failed: string[]; ok: boolean; at: number; hits?: number };

export const LESSON_MIN_SIMILARITY = 0.34;
const KEEP = 300; // per model and user; the least useful go first

const sqlDb = (): Db => ({
  exec: (sql, ...args) => prisma.$executeRawUnsafe(sql, ...args),
  query: <T,>(sql: string, ...args: unknown[]) => prisma.$queryRawUnsafe<T[]>(sql, ...args),
});

const words = (t: string): Set<string> => new Set(t.toLowerCase().replace(/[أإآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي").match(/[\p{L}\p{N}_./-]{3,}/gu) || []);

export function similarity(a: string, b: string): number {
  const x = words(a), y = words(b);
  if (!x.size || !y.size) return 0;
  let both = 0;
  for (const w of x) if (y.has(w)) both++;
  return both / (x.size + y.size - both);
}

/** How much an episode matters: a failure teaches more than a plain success, a tool task more than a chat. */
export const importanceOf = (e: Pick<Episode, "ok" | "used" | "failed">): number => Math.min(1, 0.4 + (e.failed.length || !e.ok ? 0.35 : 0) + (e.used.length > 1 ? 0.15 : 0));

/** Similarity first, then importance and recency; all of it fades, important things far more slowly. */
export function score(request: string, e: Episode, now: number): number {
  const sim = similarity(request, e.request);
  if (sim < LESSON_MIN_SIMILARITY) return 0;
  const days = Math.max(0, (now - e.at) / 86_400_000);
  const imp = importanceOf(e);
  return (0.6 * sim + 0.25 * imp + 0.15 / (1 + days / 365)) * Math.exp(-days / (365 * (1 + 9 * imp)));
}

/** Many experiences of similar requests become one rule: a tool that failed more often than it worked is named as failed, one that mostly worked as working.
 *  `list` is newest first; at an even split the newest experience decides. */
export function consolidate(list: Pick<Episode, "ok" | "used" | "failed">[]): Pick<Episode, "ok" | "used" | "failed"> {
  const seen = new Map<string, { good: number; bad: number; last: boolean }>();
  for (const e of list) {
    for (const t of new Set([...e.used, ...e.failed])) {
      const worked = !e.failed.includes(t) && e.ok;
      const c = seen.get(t) || { good: 0, bad: 0, last: worked };
      if (worked) c.good++; else c.bad++;
      seen.set(t, c);
    }
  }
  const rate = [...seen].map(([t, c]) => ({ t, works: c.good > c.bad || (c.good === c.bad && c.last), share: c.good / (c.good + c.bad) }));
  const used = rate.filter((x) => x.works).sort((a, b) => b.share - a.share).map((x) => x.t);
  return { ok: used.length > 0, used, failed: rate.filter((x) => !x.works).map((x) => x.t) };
}

export function lessonLine(e: Pick<Episode, "ok" | "used" | "failed">): string {
  const failed = [...new Set(e.failed)].slice(0, 3);
  const worked = [...new Set(e.used)].filter((t) => !failed.includes(t)).slice(0, 4);
  if (e.ok && worked.length) return `خبرة سابقة في طلب مشابه: نجحت الأدوات ${worked.join("، ")}.${failed.length ? ` وفشلت ${failed.join("، ")}.` : ""}`;
  if (failed.length || (!e.ok && worked.length)) return `خبرة سابقة في طلب مشابه: لم تنجح ${(failed.length ? failed : worked).join("، ")}، فجرّب طريقة أخرى.`;
  return "";
}

/** The request as the model reads it: its own experience of a similar one above it (nothing when there is none). */
export const withLesson = (line: string, request: string): string => (line ? `${line}\n${request}` : request);

let ready: Promise<unknown> | null = null;
async function table(db: Db): Promise<void> {
  ready ||= (async () => {
    await db.exec(`CREATE TABLE IF NOT EXISTS model_task_memory (id BIGSERIAL PRIMARY KEY, chat_id TEXT NOT NULL, model TEXT NOT NULL, request TEXT NOT NULL, used TEXT NOT NULL DEFAULT '', failed TEXT NOT NULL DEFAULT '', ok BOOLEAN NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    await db.exec(`CREATE INDEX IF NOT EXISTS model_task_memory_key ON model_task_memory (chat_id, model, id DESC)`);
  })().catch((e) => { ready = null; throw e; });
  await ready;
}

/** Records a task that used tools. Best-effort: experience never breaks a reply. */
export async function recordTask(chatId: number | string, model: string, e: { request: string; used: string[]; failed: string[]; ok: boolean }, db: Db = sqlDb()): Promise<void> {
  if (!e.used.length && !e.failed.length) return;
  try {
    await table(db);
    const id = String(chatId);
    await db.exec(`INSERT INTO model_task_memory (chat_id, model, request, used, failed, ok) VALUES ($1,$2,$3,$4,$5,$6)`, id, model, e.request.slice(0, 500), e.used.slice(0, 12).join(","), e.failed.slice(0, 8).join(","), e.ok);
    await db.exec(`DELETE FROM model_task_memory WHERE chat_id=$1 AND model=$2 AND id NOT IN (SELECT id FROM model_task_memory WHERE chat_id=$1 AND model=$2 ORDER BY (failed <> '' OR NOT ok) DESC, id DESC LIMIT ${KEEP})`, id, model);
  } catch { /* best-effort */ }
}

/** The one line this model has to say about a similar request of this user, or "". */
export async function recallLesson(chatId: number | string, model: string, request: string, db: Db = sqlDb(), now = Date.now()): Promise<string> {
  try {
    await table(db);
    const rows = await db.query<{ request: string; used: string; failed: string; ok: boolean; created_at: Date | string }>(
      `SELECT request, used, failed, ok, created_at FROM model_task_memory WHERE chat_id=$1 AND model=$2 ORDER BY id DESC LIMIT ${KEEP}`, String(chatId), model);
    const list = (s: string) => String(s || "").split(",").filter(Boolean);
    const similar = rows
      .map((r) => ({ request: r.request, used: list(r.used), failed: list(r.failed), ok: Boolean(r.ok), at: new Date(r.created_at).getTime() }))
      .filter((e) => score(request, e, now) > 0);
    return similar.length ? lessonLine(consolidate(similar)) : "";
  } catch {
    return "";
  }
}

export const prefLine = (preferences: string[]): string => (preferences.length ? `تفضيلاتي المحفوظة: ${preferences.slice(0, 3).join("؛ ")}.` : "");
export const pendingLine = (request: string): string => (request ? `مهمة سابقة لم تكتمل: «${request.slice(0, 120)}».` : "");

/** The unfinished task of the last day (the prospective layer): what «أكمل» means when the chat has moved on. */
export async function recallPending(chatId: number | string, model: string, db: Db = sqlDb(), now = Date.now()): Promise<string> {
  try {
    await table(db);
    const rows = await db.query<{ request: string; ok: boolean; created_at: Date | string }>(`SELECT request, ok, created_at FROM model_task_memory WHERE chat_id=$1 AND model=$2 ORDER BY id DESC LIMIT 1`, String(chatId), model);
    const last = rows[0];
    return last && !last.ok && now - new Date(last.created_at).getTime() < 86_400_000 ? pendingLine(last.request) : "";
  } catch {
    return "";
  }
}

/** Everything this model remembers that bears on this request, above it: preferences, the unfinished task, its experience of similar ones. */
export async function withMemory(chatId: number | string, model: string, request: string, preferences: string[] = [], db?: Db): Promise<string> {
  const lines = [prefLine(preferences), await recallPending(chatId, model, db), await recallLesson(chatId, model, request, db)].filter(Boolean);
  return lines.reduceRight((below, line) => withLesson(line, below), request);
}

/** «انسَ معلوماتي» takes the experience too. */
export async function forgetTasks(chatId: number | string, db: Db = sqlDb()): Promise<void> {
  try { await table(db); await db.exec(`DELETE FROM model_task_memory WHERE chat_id=$1`, String(chatId)); } catch { /* nothing stored */ }
}
