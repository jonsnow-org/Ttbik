import type { Bot, RawApi } from "grammy";
import { prisma } from "@/lib/prisma";
import type { Transformer } from "grammy";

/**
 * Outcome of every message the bot sends to Telegram, kept in memory (last 300) and read by /api/ops/chat-probe.
 * Owner 2026-11-29: Sham's answer was saved in the chat history but never reached the phone, and every send in the bot ends in `.catch(() => null)`,
 * so a refused or failed send left no trace at all. This records method, chat (masked by the reader), ok/failed and Telegram's own description.
 */
export type SendRecord = { at: string; chat: string; method: string; ok: boolean; error?: string; len?: number };

const SENDING = new Set(["sendChatAction", "sendMessage", "editMessageText", "sendPhoto", "sendDocument", "sendVideo", "sendAudio", "sendVoice", "sendMediaGroup", "sendAnimation", "editMessageCaption", "editMessageMedia"]);
const LOG: SendRecord[] = [];

export function recentSends(chat?: string | number): SendRecord[] {
  const want = chat === undefined || chat === null ? "" : String(chat);
  return LOG.filter((r) => !want || r.chat === want).slice(-40).reverse();
}

export let lastInsertError = "";
let tableReady: Promise<unknown> | null = null;
function ensureTable() {
  tableReady ??= prisma
    .$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS tg_send_log (id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), chat text NOT NULL, method text NOT NULL, ok boolean NOT NULL, error text, len integer)`)
    .then(() => prisma.$executeRawUnsafe(`DELETE FROM tg_send_log WHERE at < now() - interval '2 days'`))
    .catch(() => { tableReady = null; });
  return tableReady;
}

/** Kept in the database too: the server that answers the probe is not always the process that handled the webhook (the first, in-memory-only version read an empty list). */
function note(rec: SendRecord) {
  LOG.push(rec);
  if (LOG.length > 300) LOG.splice(0, LOG.length - 300);
  void ensureTable()
    .then(() => prisma.$executeRawUnsafe(`INSERT INTO tg_send_log (chat, method, ok, error, len) VALUES ($1, $2, $3, $4, $5)`, rec.chat, rec.method, rec.ok, rec.error ?? null, rec.len ?? null))
    .catch((e) => { lastInsertError = String((e as Error)?.message || e).slice(0, 200); });
}

export let lastStoreError = "";
export async function storedSends(chat: string | number): Promise<SendRecord[]> {
  try {
    lastStoreError = "";
    await ensureTable();
    const rows = await prisma.$queryRawUnsafe<Array<{ at: Date; chat: string; method: string; ok: boolean; error: string | null; len: number | null }>>(
      `SELECT at, chat, method, ok, error, len FROM tg_send_log WHERE chat = $1 ORDER BY id DESC LIMIT 40`, String(chat));
    return rows.map((r) => ({ at: new Date(r.at).toISOString(), chat: r.chat, method: r.method, ok: r.ok, error: r.error ?? undefined, len: r.len ?? undefined }));
  } catch (e) {
    lastStoreError = String((e as Error)?.message || e).slice(0, 200);
    return [];
  }
}

export function logSends<B extends Bot<any, any>>(bot: B): B {
  const transformer: Transformer<RawApi> = async (prev, method, payload, signal) => {
    if (!SENDING.has(method) && !process.env.TG_TRACE_ALL_OFF) {
      const t0 = Date.now();
      try { const r = await prev(method, payload, signal); note({ at: new Date().toISOString(), chat: String((payload as { chat_id?: unknown })?.chat_id ?? ""), method, ok: Boolean((r as { ok?: boolean })?.ok ?? true) }); return r; }
      catch (e) { note({ at: new Date().toISOString(), chat: String((payload as { chat_id?: unknown })?.chat_id ?? ""), method, ok: false, error: String((e as Error)?.message || e).slice(0, 160), len: Date.now() - t0 }); throw e; }
    }
    const p = (payload || {}) as { chat_id?: number | string; text?: string; caption?: string };
    const chat = String(p.chat_id ?? "");
    const len = typeof p.text === "string" ? p.text.length : typeof p.caption === "string" ? p.caption.length : undefined;
    try {
      const res = await prev(method, payload, signal);
      note({ at: new Date().toISOString(), chat, method, ok: Boolean((res as { ok?: boolean }).ok), error: (res as { ok?: boolean; description?: string }).ok ? undefined : String((res as { description?: string }).description || "").slice(0, 160), len });
      return res;
    } catch (e) {
      note({ at: new Date().toISOString(), chat, method, ok: false, error: String((e as Error)?.message || e).slice(0, 160), len });
      throw e;
    }
  };
  bot.api.config.use(transformer);
  return bot;
}

/** One row per update the webhook receives (before any handling): proves the message reached this server and which chat it was. */
export function noteInbound(update: unknown): void {
  try {
    const u = (update || {}) as Record<string, { chat?: { id?: unknown }; message?: { chat?: { id?: unknown } } } | undefined>;
    const kind = Object.keys(u).find((k) => k !== "update_id") || "unknown";
    const chat = String(u.message?.chat?.id ?? u.edited_message?.chat?.id ?? u.callback_query?.message?.chat?.id ?? "");
    note({ at: new Date().toISOString(), chat, method: "inbound:" + kind, ok: true });
  } catch { /* tracing must never break the webhook */ }
}

/** A named point in a handler (the bot's reply path): one row `stage:<label>` for the chat, so the log shows which path ran and where it stopped. Never throws. */
export function traceStage(chatId: number | string | undefined, label: string): void {
  try { note({ at: new Date().toISOString(), chat: String(chatId ?? ""), method: "stage:" + label.slice(0, 80), ok: true }); } catch { /* tracing must never break the bot */ }
}
