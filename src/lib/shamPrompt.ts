// Sham's own prompt limits and plain-conversation prompt format (Sham is a small model with a short context). Moved out of Nova's provider file:
// Sham owns these; Nova's lesson export (coderLessons.ts) uses the same format only because Nova may train the old Sham.
import { shamVariant } from "@/lib/shamStudio";
import type { ShamMessage as CoderMessage } from "@/lib/shamTypes";

/** What Sham is given. Sham Pro / open defaults fill the 16,384-token Studio window. SHAM_LIMITS=closed keeps the old small-model caps; each SHAM_* can still be set alone.
 *  Read per call so a changed environment value applies at once. */
export const SHAM_LIM = {
  get open() { return shamVariant.getStore() === "v2" || (process.env.SHAM_LIMITS || "").trim().toLowerCase() === "open"; },
  get maxNew() { return Number(process.env.SHAM_MAX_NEW_TOKENS) || (this.open ? 4096 : 200); },
  get turns() { return Number(process.env.SHAM_HISTORY_TURNS) || (this.open ? 48 : 6); },
  get turnChars() { return Number(process.env.SHAM_TURN_CHARS) || (this.open ? 4000 : 300); },
  get sources() { return Number(process.env.SHAM_SOURCES_CHARS) || (this.open ? 24000 : 1800); },
  get promptChars() { return Number(process.env.SHAM_PROMPT_CHARS) || (this.open ? 48000 : 3200); },
};

/**
 * Sham's prompt. Sham is a small model with a short context and no tool calling, so it gets neither Nova's
 * system prompt nor tool schemas: only the last few turns, and, when the engine ran a research for it, a short excerpt of the SOURCES to
 * write from.
 */
export function shamConversationPrompt(messages: CoderMessage[]): string {
  const turns = messages.filter((m) => (m.role === "user" || m.role === "assistant") && String(m.content || "").trim() && !String(m.content).startsWith("[harness]"));
  const tool = [...messages].reverse().find((m) => m.role === "tool" && String(m.content || "").trim().length > 40);
  const last = [...turns].reverse().find((m) => m.role === "user");
  const me = shamVariant.getStore() === "v2" ? "شام برو" : "شام";
  const history = turns.slice(-(SHAM_LIM.turns + 1), -1).map((m) => `${m.role === "user" ? "المستخدم" : me}: ${String(m.content).trim().slice(0, SHAM_LIM.turnChars)}`);
  const parts: string[] = [];
  if (tool) parts.push(`المصادر:\n${String(tool.content).trim().slice(0, SHAM_LIM.sources)}`);
  if (history.length) parts.push(history.join("\n"));
  parts.push(`${tool ? "السؤال" : "المستخدم"}: ${String(last?.content || "").trim().slice(0, SHAM_LIM.turnChars)}\n${me}:`);
  return parts.join("\n\n").slice(0, SHAM_LIM.promptChars);
}

/** The real date and time, read from the server clock at every call (owner screenshot 2026-12-17: the bot said 2026 was "the future" and offered 2024/2025).
 *  Sent next to the newest turn (never at the head of the prompt, so the cached history stays the same from one minute to the next). */
export function shamClockLine(now: Date = new Date(), tz = (process.env.SHAM_CLOCK_TZ || "Europe/Istanbul").trim() || "Europe/Istanbul"): string {
  let day = "", hm = "";
  try {
    day = new Intl.DateTimeFormat("ar-u-nu-latn", { timeZone: tz, weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(now);
    hm = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(now);
  } catch {
    day = now.toISOString().slice(0, 10);
    hm = now.toISOString().slice(11, 16) + " UTC";
  }
  const iso = new Intl.DateTimeFormat("sv-SE", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
  return "[الوقت الحقيقي الآن: " + day + " (" + iso + ")، الساعة " + hm + " (" + tz + "). هذا هو اليوم الحالي وليس مستقبلًا؛ ما بعد تاريخ تدريبك يُؤخذ من الأدوات (web_search) لا من الذاكرة.]";
}
