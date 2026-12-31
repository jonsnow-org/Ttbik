import { shamChatAuto, shamChatMemory, shamGenerateAny, type ShamReply } from "@/lib/shamStudio";
import { stripToolCallMarkup } from "@/lib/shamReplyGuard";
import { signLink } from "@/lib/linkSigning";
import type { loadChatMemory } from "@/lib/shamThreads";
import { nearSameReply, normReply } from "@/lib/shamMemory";

type MemoryContext = NonNullable<Awaited<ReturnType<typeof loadChatMemory>>>;

/**
 * Sham 1's answer, in Sham's own code (owner 2026-11-29: memory, thinking, agents, chat and generation are Sham's, not the Telegram bot's or the Mini App's;
 * those two only receive the message, call this and show the result).
 *
 * One short chain: Sham 1's memory-aware chat, then its plain chat, then generate_any. Only words are kept (a bare tool call is never an answer). When no words
 * come back it says so plainly. Nothing is written for the model and nothing is forced: `text` is exactly what Sham 1 produced.
 */
export const SHAM_NO_ANSWER_USER = "لم يخرج من شام رد مفهوم هذه المرة. أرسل رسالتك مرة أخرى.";

/** Debris, not words: the half of a tool call that was cut (`", "path": "abig"}}`), template residue (`{"${"}}">`), or Latin and Arabic letters fused into one word.
 *  A sample like this is thrown away and Sham is asked again (a different sample at a lower temperature); it is never shown as an answer. */
export function looksLikeDebris(text: string): boolean {
  const t = String(text || "").trim();
  if (t.length < 2) return true;
  if (/["'][^"'\n]{0,40}["']\s*:\s*["'{\[]/.test(t)) return true;        // "key": "value" / "key": {
  if (/\}\}|\{\{|\$\{|<\/?[a-z]+[^>]*>/i.test(t)) return true;         // }}  {{  ${  html tags
  if (/[A-Za-z]{3,}[\u0600-\u06FF]|[\u0600-\u06FF][A-Za-z]{3,}/.test(t)) return true;   // Implementationجاف
  const letters = (t.match(/[\p{L}\p{N}]/gu) || []).length;
  return letters < t.replace(/\s/g, "").length * 0.5;                      // mostly symbols
}

/** The user's workspace key for Sham's embedded computer, browser and desktop (sham_studio_chat.py reads `sid=`): a keyed hash of the chat, never the chat id itself.
 *  Empty without a memory context or a server secret: Sham then works in a throwaway workspace for that request only. */
export function shamWorkspaceKey(chatKey: string | undefined): string {
  const mac = chatKey ? signLink("sham-computer", chatKey) : "";
  return mac ? Buffer.from(mac, "base64url").toString("hex").slice(0, 32) : "";
}

/** Sham copying an earlier answer of this chat to a DIFFERENT message (live 2026-12-29: «عاصمة ايطاليا هي بوخارست» three times, the last one to the user's correction).
 *  A repeated question may get the same answer; a new message may not. */
export function isEchoOfEarlierReply(text: string, answer: string, history: { q: string; a: string }[]): boolean {
  return history.some((t) => normReply(t.q) !== normReply(text) && nearSameReply(t.a, answer));
}

/** `owner`: the chat belongs to the bot owner (decided by the caller; Sham's code does not import Nova's auth). */
export async function shamV1Reply(text: string, mem: MemoryContext | null, owner: boolean, budgetMs = 52000, trace?: (step: string) => void): Promise<{ text: string; said: boolean; media?: ShamReply }> {
  const t0 = Date.now();
  if (mem && process.env.NODE_ENV !== "test") void import("@/lib/modelReading").then((m) => m.recordUserWords("sham", mem.chatKey, text)).catch(() => undefined);      // what people write is what it learns (passwords never)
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
  // Sham is asked up to three times; a sample that is debris (looksLikeDebris) or empty is discarded and the next call is a new, calmer sample (temperature header the Studio understands).
  const sid = shamWorkspaceKey(mem?.chatKey);
  const own = sid ? `[[sham sid=${sid}]]\n${text}` : text;                    // chat_memory gets the bare text: it stores what it is given
  const calm = (temp: number) => `[[sham temp=${temp.toFixed(2)} text=1${sid ? ` sid=${sid}` : ""}]]\n${text}`;
  const good = async (name: string, call: () => Promise<ShamReply | null>): Promise<string> => {
    const w = await step(name, call);
    if (w && looksLikeDebris(w)) { trace?.(`${name}: debris discarded (${w.length} chars)`); return ""; }
    return w;
  };
  // Evidence from the live traces (2026-11-30): chat_memory answered null (the endpoint had been lost from app.py; restored 2026-12-29); a plain chat_auto sample often came back as a bare tool call or debris,
  // while the calm samples (temp header + text=1, no tools) gave words. So the calm samples go first and the plain call is the last try.
  // The model decides whether its answer is words, a picture, a sound or a video (generate_any with the plain message, no text=1 header): when it answers with media that IS the answer.
  // Verified live 2026-12-06: «قم بتوليد صورة ارنب» through generate_any returns an image (16 s); the words-only chain below used to throw it away and say nothing understood.
  let plainWords = "";
  if (left() > 20000) {
    try {
      // A picture takes about 40 s on Sham 1's host (measured 2026-12-29, four requests: 34-42 s): a 30 s limit cut it off and scattered words went out instead.
      const first = await shamGenerateAny(own, 60, Math.max(8000, Math.min(45000, left() - 7000)), { bypassContentHeuristics: rawTest });
      trace?.(`generate_any plain: ${first ? first.type : "null"} ${Date.now() - t0}ms`);
      if (first && (first.type === "image" || first.type === "audio" || first.type === "video") && first.b64) return { text: "", said: true, media: first };
      // Sham's own statement about the media it tried (a picture that came out blank or noise, a clip it cannot make) IS the answer: scattered words were shown instead (live 2026-12-28).
      if (first && ((first.type === "error" && first.reason) || (first.type === "notice" && /فيديو/.test(String(first.text || "")))) && String(first.text || "").trim()) return { text: String(first.text).trim(), said: true };
      plainWords = words(first);
      if (plainWords && looksLikeDebris(plainWords)) plainWords = "";
    } catch (e) {
      trace?.(`generate_any plain: threw ${String((e as Error)?.message || e).replace(/\s+/g, " ").slice(0, 90)}`);
    }
  }
  let out = "";
  if (memArgs && process.env.SHAM_V1_CHAT_MEMORY !== "0") out = await good("chat_memory", () => shamChatMemory(text, memArgs, 80, Math.min(45000, left()), { bypassContentHeuristics: rawTest }));
  if (out && memArgs && isEchoOfEarlierReply(text, out, memArgs.history)) {      // the next calls carry no history, so there is nothing to copy
    trace?.(`chat_memory: an earlier answer copied to a new message, discarded (${out.length} chars)`);
    out = "";
  }
  if (!out && left() > 6000) out = await good("chat_auto calm 0.30", () => shamChatAuto(calm(0.3), 80, Math.max(5000, Math.min(20000, left())), { bypassContentHeuristics: rawTest }));
  if (!out && left() > 6000) out = await good("generate_any calm 0.20", () => shamGenerateAny(calm(0.2), 80, Math.max(5000, Math.min(20000, left())), { bypassContentHeuristics: rawTest }));
  if (!out && left() > 6000) out = await good("chat_auto plain", () => shamChatAuto(own, 80, Math.max(5000, left()), { bypassContentHeuristics: rawTest }));
  if (!out && plainWords) out = plainWords;                                 // the plain sample is better than saying nothing
  if (out && owner) trace?.(`words: ${out.slice(0, 40).replace(/\s+/g, " ")}`);
  return out ? { text: out, said: true } : { text: SHAM_NO_ANSWER_USER, said: false };
}
