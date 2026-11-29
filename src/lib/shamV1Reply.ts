import { shamChatAuto, shamChatMemory, shamGenerateAny, type ShamReply } from "@/lib/shamStudio";
import { stripToolCallMarkup } from "@/lib/shamReplyGuard";
import type { loadChatMemory } from "@/lib/shamThreads";

type MemoryContext = NonNullable<Awaited<ReturnType<typeof loadChatMemory>>>;

/**
 * Sham 1's answer, in Sham's own code (owner 2026-11-29: memory, thinking, agents, chat and generation are Sham's, not the Telegram bot's or the Mini App's;
 * those two only receive the message, call this and show the result).
 *
 * One short chain: Sham 1's memory-aware chat, then its plain chat, then generate_any. Only words are kept (a bare tool call is never an answer). When no words
 * come back it says so plainly. Nothing is written for the model and nothing is forced: `text` is exactly what Sham 1 produced.
 */
export const SHAM_NO_ANSWER_USER = "لم أستطع صياغة جواب مفهوم لهذه الرسالة. أعد صياغتها بجملة أخرى، أو اختر نموذجًا آخر من /model.";

/** `owner`: the chat belongs to the bot owner (decided by the caller; Sham's code does not import Nova's auth). */
export async function shamV1Reply(text: string, mem: MemoryContext | null, owner: boolean, budgetMs = 52000): Promise<{ text: string; said: boolean }> {
  const t0 = Date.now();
  const rawTest = owner && process.env.MODEL_RAW_TEST_MODE !== "0";
  const words = (reply: ShamReply | null): string => {
    if (!reply || reply.type !== "text") return "";
    return stripToolCallMarkup(String(reply.text || "")).trim();
  };
  const memArgs = mem ? { userId: mem.chatKey, history: mem.history, summary: mem.summary, facts: mem.facts } : null;
  const left = () => budgetMs - (Date.now() - t0);
  let out = memArgs ? words(await shamChatMemory(text, memArgs, 80, Math.min(45000, left()), { bypassContentHeuristics: rawTest }).catch(() => null)) : "";
  if (!out && left() > 6000) out = words(await shamChatAuto(text, 80, Math.max(5000, left()), { bypassContentHeuristics: rawTest }).catch(() => null));
  if (!out && left() > 6000) out = words(await shamGenerateAny(text, 80, Math.max(5000, left()), { bypassContentHeuristics: rawTest }).catch(() => null));
  return out ? { text: out, said: true } : { text: SHAM_NO_ANSWER_USER, said: false };
}
