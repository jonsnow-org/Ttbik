/**
 * Extra cloud engines for the AI bridge (owner, 2026-12-12; idea taken from LangBot's provider abstraction): any OpenAI-compatible chat endpoint becomes an engine
 * by setting its key in the server environment, with no code change. Groq answers first; these come next (in this order); Sham Pro is the last backup.
 *
 *   GEMINI_API_KEY      (+ GEMINI_MODEL)      Google's OpenAI-compatible endpoint
 *   OPENROUTER_API_KEY  (+ OPENROUTER_MODEL)  OpenRouter (use a model whose id ends with :free for the free tier)
 *   CEREBRAS_API_KEY    (+ CEREBRAS_MODEL)
 *   AI_CUSTOM_BASE_URL + AI_CUSTOM_API_KEY + AI_CUSTOM_MODEL   any other OpenAI-compatible server (all three are required)
 *
 * The default model names below are the providers' public names at the time of writing and CAN be retired by them: when one stops answering, the owner's «اختبار»
 * button in the models Mini App shows the error and the bridge simply moves to the next engine; set the *_MODEL variable to a current name.
 */
export type ExtraEngine = "gemini" | "openrouter" | "cerebras" | "custom";
export type Provider = { id: ExtraEngine; label: string; baseUrl: string; apiKey: string; model: string };

type Env = Record<string, string | undefined>;
const clean = (x: string | undefined): string => String(x ?? "").trim();
const httpsBase = (x: string): string => (/^https:\/\/[^\s]+$/i.test(x) ? x.replace(/\/+$/, "") : "");

/** The providers whose keys are set, in the fixed order of use. Pure (reads only the env it is given). */
export function configuredProviders(env: Env = process.env): Provider[] {
  const out: Provider[] = [];
  if (clean(env.GEMINI_API_KEY)) out.push({ id: "gemini", label: "Gemini", baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai", apiKey: clean(env.GEMINI_API_KEY), model: clean(env.GEMINI_MODEL) || "gemini-2.0-flash" });
  if (clean(env.OPENROUTER_API_KEY)) out.push({ id: "openrouter", label: "OpenRouter", baseUrl: "https://openrouter.ai/api/v1", apiKey: clean(env.OPENROUTER_API_KEY), model: clean(env.OPENROUTER_MODEL) || "meta-llama/llama-3.3-70b-instruct:free" });
  if (clean(env.CEREBRAS_API_KEY)) out.push({ id: "cerebras", label: "Cerebras", baseUrl: "https://api.cerebras.ai/v1", apiKey: clean(env.CEREBRAS_API_KEY), model: clean(env.CEREBRAS_MODEL) || "llama-3.3-70b" });
  const base = httpsBase(clean(env.AI_CUSTOM_BASE_URL));
  if (base && clean(env.AI_CUSTOM_API_KEY) && clean(env.AI_CUSTOM_MODEL)) out.push({ id: "custom", label: "Custom", baseUrl: base, apiKey: clean(env.AI_CUSTOM_API_KEY), model: clean(env.AI_CUSTOM_MODEL) });
  return out;
}

export const providerLabel = (id: string): string => ({ groq: "Groq", sham_pro: "Sham Pro", gemini: "Gemini", openrouter: "OpenRouter", cerebras: "Cerebras", custom: "Custom" } as Record<string, string>)[id] || id;

/** One chat completion against an OpenAI-compatible endpoint. Throws on a non-200 answer or an empty message. */
export async function callOpenAiCompat(p: Provider, system: string, input: string, maxTokens: number, fetchImpl: typeof fetch = fetch): Promise<string> {
  const res = await fetchImpl(`${p.baseUrl}/chat/completions`, {
    method: "POST",
    headers: { "content-type": "application/json", authorization: `Bearer ${p.apiKey}` },
    body: JSON.stringify({ model: p.model, messages: [{ role: "system", content: system }, { role: "user", content: input }], max_tokens: maxTokens, temperature: 0.6 }),
    signal: AbortSignal.timeout(25_000),
  });
  if (!res.ok) throw new Error(`${p.id} HTTP ${res.status}`);
  const data = (await res.json().catch(() => null)) as { choices?: { message?: { content?: unknown } }[] } | null;
  const text = String(data?.choices?.[0]?.message?.content ?? "").replace(/<think>[\s\S]*?<\/think>/g, "").trim();
  if (!text) throw new Error(`${p.id} empty answer`);
  return text;
}
