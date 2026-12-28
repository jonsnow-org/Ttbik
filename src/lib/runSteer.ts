// Neutral module (neither Nova nor Sham: the boundary test forbids Sham modules importing coder*).
// Messages the owner sends WHILE a Sham task is working join that task (like a coding agent), instead of starting a second task that fights the first one for the single model host.
// The note is stored on the running run; the agent loop reads it before its next step, and one that arrives after the last step is answered right after the task's own answer.
import { coderChatKey, prismaDb, type Db } from "@/lib/coderAuth";
import { ensureTaskTables, shamTaskSlot, stopTaskRow } from "@/lib/coderTasks";

export type { Db };
export const STEER_PREFIX = "[رسالة من المستخدم أثناء العمل على المهمة]";

let ready = false;
async function table(db: Db): Promise<void> {
  if (db === prismaDb && ready) return;
  await db.exec(`CREATE TABLE IF NOT EXISTS sham_run_notes (id BIGSERIAL PRIMARY KEY, run_id TEXT NOT NULL, text TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
  if (db === prismaDb) ready = true;
}

/** The chat's Sham run that is working right now (it beat in the last 3 minutes), or null. A dead or finished run never swallows a new message. */
export async function runningShamRun(chatId: number | string, variant: "v1" | "v2", db: Db = prismaDb, threadId?: string): Promise<string | null> {
  try {
    await ensureTaskTables(db);
    const rows = await db.query<{ run_id: string; thread_id?: string | null }>(
      `SELECT run_id, thread_id FROM coder_tasks WHERE chat_key = $1 AND slot = $2 AND status = 'running' AND run_id LIKE 'sham-%' AND updated_at > now() - interval '3 minutes' ORDER BY started_at DESC LIMIT 8`,
      coderChatKey(chatId), shamTaskSlot(variant),
    );
    // with a thread given (the Mini App), only that thread's task is joined: another thread is its own agent, working beside it
    const same = threadId === undefined ? rows[0] : rows.find((r) => String(r.thread_id || "") === threadId);
    return same?.run_id || null;
  } catch { return null; }
}

export async function addRunNote(runId: string, text: string, db: Db = prismaDb): Promise<boolean> {
  try {
    await table(db);
    await db.exec(`INSERT INTO sham_run_notes (run_id, text) VALUES ($1, $2)`, runId, String(text).slice(0, 4000));
    return true;
  } catch { return false; }
}

/** Reads AND removes the run's waiting notes, oldest first (each one is given to the model once). */
export async function takeRunNotes(runId: string, db: Db = prismaDb): Promise<string[]> {
  try {
    await table(db);
    const rows = await db.query<{ id: string | number; text: string }>(`DELETE FROM sham_run_notes WHERE run_id = $1 RETURNING id, text`, runId);
    return rows.sort((a, b) => Number(a.id) - Number(b.id)).map((r) => String(r.text));
  } catch { return []; }
}

/** A short "stop it" while a task works stops the task (it is not a note for the model). */
export const isStopMessage = (text: string): boolean => /^\s*(\/stop|stop|cancel|توقف|أوقف|اوقف|إيقاف|ايقاف|الغ|إلغاء|الغاء)(\s+(المهمة|العمل))?\s*[.!]?\s*$/i.test(String(text || ""));

export const stopRunningRun = (chatId: number | string, runId: string, db: Db = prismaDb): Promise<boolean> => stopTaskRow(chatId, runId, db);
