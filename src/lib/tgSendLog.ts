import type { Bot, RawApi } from "grammy";
import type { Transformer } from "grammy";

/**
 * Outcome of every message the bot sends to Telegram, kept in memory (last 300) and read by /api/ops/chat-probe.
 * Owner 2026-11-29: Sham's answer was saved in the chat history but never reached the phone, and every send in the bot ends in `.catch(() => null)`,
 * so a refused or failed send left no trace at all. This records method, chat (masked by the reader), ok/failed and Telegram's own description.
 */
export type SendRecord = { at: string; chat: string; method: string; ok: boolean; error?: string; len?: number };

const SENDING = new Set(["sendMessage", "editMessageText", "sendPhoto", "sendDocument", "sendVideo", "sendAudio", "sendVoice", "sendMediaGroup", "sendAnimation", "editMessageCaption", "editMessageMedia"]);
const LOG: SendRecord[] = [];

export function recentSends(chat?: string | number): SendRecord[] {
  const want = chat === undefined || chat === null ? "" : String(chat);
  return LOG.filter((r) => !want || r.chat === want).slice(-40).reverse();
}

function note(rec: SendRecord) {
  LOG.push(rec);
  if (LOG.length > 300) LOG.splice(0, LOG.length - 300);
}

export function logSends<B extends Bot<any, any>>(bot: B): B {
  const transformer: Transformer<RawApi> = async (prev, method, payload, signal) => {
    if (!SENDING.has(method)) return prev(method, payload, signal);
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
