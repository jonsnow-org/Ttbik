// One text generator for the creator hub (owner's AI supply, project "hub"): it goes through the AI bridge (src/lib/aiAssist.ts), so the models Mini App switch, the engine
// order (Groq first, Sham Pro as the backup) and the allowance apply. Null when no engine answers: every hub tool has a rule-based fallback, so a hub tool never shows a raw error.
// Inputs are clipped; the system prompts carry the guardrails. (`prefer` is kept for the callers; the order is the owner's now.)
import { aiAssist } from "@/lib/aiAssist";

export type HubAiResult = { text: string; engine: "sham" | "groq" } | null;

export async function hubGenerate(system: string, input: string, maxTokens = 500, _prefer: "sham" | "groq" = "sham"): Promise<HubAiResult> {
  const r = await aiAssist({ project: "hub", system, input: (input || "").slice(0, 4000), maxTokens });
  if (!r.ok) return null;
  return { text: r.text.trim(), engine: r.engine === "sham_pro" ? "sham" : "groq" };
}
