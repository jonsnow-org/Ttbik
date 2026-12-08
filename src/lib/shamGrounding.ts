// Sham Pro's fact grounding (model code, owner 2026-12-08: "weak information" must be fixed). A short factual question (who / what / when / where / how many ...) is answered
// from a web search done first, so the 2B body writes from sources instead of from memory. Conversation, identity questions and calculations are never grounded.
import { solveArithmetic } from "@/lib/shamArithmetic";

const Q_START = /^(?:من|ما|ماذا|متى|أين|اين|كم|أي|اي|لماذا|كيف\s+(?:يبلغ|عدد)|عاصمة|عدد|تاريخ|سنة|who|what|when|where|which|how\s+(?:many|much|old|tall|long|far))(?=\s|$)/i;
const NOT_FACT = /(?:(?<![\p{L}])(?:أنت|انت|you|your)(?![\p{L}])|اسمك|نفسك|عنك|من\s+صنعك|ما\s+رأيك|ما\s+رايك|رأيك|هل\s+تستطيع|اكتب|ارسم|صمم|شغل|نفذ|قصة|نكتة|مرحبا|اهلا|شكرا)/iu;

export function isFactQuestion(text: string): boolean {
  const t = String(text || "").trim();
  if (t.length < 6 || t.length > 160 || /\n|```/.test(t)) return false;
  if (!Q_START.test(t) && !/[؟?]\s*$/.test(t)) return false;
  if (NOT_FACT.test(t)) return false;
  if (solveArithmetic(t) !== null) return false;
  return true;
}

/** Search results to put in front of the question, or "" (no tool, a failure, nothing found, or too slow: the model then answers as before). */
export async function groundFacts(text: string, search: (query: string) => Promise<string>, maxMs = 6000): Promise<string> {
  if (!isFactQuestion(text)) return "";
  try {
    const timeout = new Promise<string>((res) => setTimeout(() => res(""), maxMs));
    const raw = String(await Promise.race([search(text.replace(/[؟?]+\s*$/, "").trim()), timeout]) || "").trim();
    if (!raw || /^error/i.test(raw) || raw.length < 40) return "";
    return `[نتائج بحث ويب للتو، اعتمد عليها في الإجابة إن كانت متعلقة بالسؤال وتجاهلها إن لم تكن:\n${raw.slice(0, 1400)}]\n\n`;
  } catch { return ""; }
}
