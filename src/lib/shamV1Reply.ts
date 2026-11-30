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
export async function shamV1Reply(text: string, mem: MemoryContext | null, owner: boolean, budgetMs = 52000, trace?: (step: string) => void): Promise<{ text: string; said: boolean }> {
  const t0 = Date.now();
  const rawTest = owner && process.env.MODEL_RAW_TEST_MODE !== "0";
  const words = (reply: ShamReply | null): string => {
    if (!reply || reply.type !== "text") return "";
    return stripToolCallMarkup(String(reply.text || "")).trim();
  };
  const memArgs = mem ? { userId: mem.chatKey, history: mem.history, summary: mem.summary, facts: mem.facts } : null;
  const left = () => budgetMs - (Date.now() - t0);
  // `trace` (optional, given by the caller) gets one short line per step: what came back or why it did not, so a silent null is never the only evidence
  const step = async (name: string, call: () => Promise<ShamReply | null>): Promise<string> => {
    try {
      const r = await call();
      const w = words(r);
      trace?.(`${name}: ${r ? r.type : "null"} ${w ? `${w.length} chars` : "no words"} ${Date.now() - t0}ms`);
      return w;
    } catch (e) {
      trace?.(`${name}: threw ${String((e as Error)?.message || e).replace(/\s+/g, " ").slice(0, 90)}`);
      return "";
    }
  };
  let out = memArgs ? await step("chat_memory", () => shamChatMemory(text, memArgs, 80, Math.min(45000, left()), { bypassContentHeuristics: rawTest })) : "";
  if (!out && left() > 6000) out = await step("chat_auto", () => shamChatAuto(text, 80, Math.max(5000, left()), { bypassContentHeuristics: rawTest }));
  if (!out && left() > 6000) out = await step("generate_any", () => shamGenerateAny(text, 80, Math.max(5000, left()), { bypassContentHeuristics: rawTest }));
  return out ? { text: out, said: true } : { text: SHAM_NO_ANSWER_USER, said: false };
}
