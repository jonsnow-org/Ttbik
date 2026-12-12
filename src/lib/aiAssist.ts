/**
 * ONE bridge between the projects (dating, ads, media, store) and the AI engines (owner, 2026-12-12). The bots and apps only call `aiAssist`; which engine answers,
 * whether the project has AI at all and the daily allowance are decided here and by the owner's switches (src/lib/aiSupply.ts, models Mini App).
 *
 *   Groq     : fast (about 1-2 s), good Arabic. First by default.
 *   Extra    : any OpenAI-compatible provider whose key is set (src/lib/aiProviders.ts: Gemini, OpenRouter, Cerebras, custom). They come after Groq.
 *   Sham Pro : the owner's own model on our server (7-18 s on 2 cores). The last backup, or the only engine when the owner says so.
 * No silent mix of Sham models: Sham Pro is asked through its own v2 path only (shamGenerateChat, direct, no T-LDM head).
 */
import { callGroq } from "@/lib/groq";
import { callOpenAiCompat, configuredProviders, type ExtraEngine } from "@/lib/aiProviders";
import { shamGenerateChat, shamStudioEnabled, shamStudioEnabledAsync, shamVariant } from "@/lib/shamStudio";
import { aiSupply, aiSupplySync, type AiEngineMode, type AiProject } from "@/lib/aiSupply";

export type AiEngine = "groq" | "sham_pro" | ExtraEngine;
export type AiTask = { project: AiProject; system: string; input: string; maxTokens?: number; userKey?: string; /** override of the daily allowance for this call (e.g. free users 3, subscribers 30) */ dailyLimit?: number };
export type AiFailReason = "off" | "no_engine" | "limit" | "failed" | "empty";
export type AiResult = { ok: true; text: string; engine: AiEngine; ms: number } | { ok: false; reason: AiFailReason; error: string };

/** Engines to try, in order. Pure. */
export function enginesFor(mode: AiEngineMode, groqReady: boolean, shamReady: boolean, extras: ExtraEngine[] = []): AiEngine[] {
  const out: AiEngine[] = [];
  if (mode === "sham_only") { if (shamReady) out.push("sham_pro"); return out; }
  if (groqReady) out.push("groq");
  if (mode === "groq_first") { out.push(...extras); if (shamReady) out.push("sham_pro"); }
  return out;
}

const groqReady = (): boolean => Boolean(process.env.GROQ_API_KEY);
const extraIds = (): ExtraEngine[] => configuredProviders().map((p) => p.id);
const shamReadySync = (): boolean => { try { return shamVariant.run("v2", () => shamStudioEnabled()); } catch { return false; } };

/** Sync answer for keyboards: is there AI for this project right now (switch on AND at least one engine configured)? */
export function aiAvailableSync(project: AiProject): boolean {
  const s = aiSupplySync();
  if (!s.projects[project]) return false;
  return enginesFor(s.engine, groqReady(), shamReadySync(), extraIds()).length > 0;
}

// ---- a small daily allowance per person and project (cost control; the in-memory count resets on a restart, which is fine for this purpose)
const DAILY = Math.max(1, Number(process.env.AI_ASSIST_DAILY) || 30);
const used = new Map<string, number>();
const dayKey = (): string => new Date().toISOString().slice(0, 10);
function takeAllowance(project: AiProject, userKey?: string, limit: number = DAILY): boolean {
  if (!userKey) return true;
  const k = `${dayKey()}|${project}|${userKey}`;
  if (used.size > 5000) for (const key of used.keys()) if (!key.startsWith(dayKey())) used.delete(key);
  const n = (used.get(k) || 0) + 1;
  if (n > limit) return false;
  used.set(k, n);
  return true;
}

// ---- last result per engine, for the owner's status line in the Mini App (per server instance)
export type EngineStat = { ok: boolean; ms: number; at: number; error?: string };
const last: Partial<Record<AiEngine, EngineStat>> = {};
export const aiEngineStats = (): Partial<Record<AiEngine, EngineStat>> => ({ ...last });

const withTimeout = <T,>(p: Promise<T>, ms: number): Promise<T> => Promise.race([p, new Promise<T>((_, rej) => setTimeout(() => rej(new Error("timeout")), ms))]);

async function runEngine(engine: AiEngine, system: string, input: string, maxTokens: number): Promise<string | null> {
  if (engine === "groq") return withTimeout(callGroq(system, input, maxTokens), 25_000);
  if (engine !== "sham_pro") {
    const p = configuredProviders().find((x) => x.id === engine);
    if (!p) return null;
    return callOpenAiCompat(p, system, input, maxTokens);
  }
  return shamVariant.run("v2", async () => {
    if (!(await shamStudioEnabledAsync())) return null;
    const r = await shamGenerateChat([{ role: "user", content: `${system}\n\n${input}` }], Math.min(maxTokens, 400), 70_000, { direct: true });
    return r && r.type === "text" ? String(r.text || "") : null;
  });
}

async function tryEngine(engine: AiEngine, system: string, input: string, maxTokens: number): Promise<{ text: string | null; ms: number; error?: string }> {
  const t0 = Date.now();
  try {
    const text = (await runEngine(engine, system, input, maxTokens)) ?? null;
    const ms = Date.now() - t0;
    const clean = text && text.trim().length >= 2 ? text.trim() : null;
    last[engine] = { ok: Boolean(clean), ms, at: Date.now(), ...(clean ? {} : { error: "empty" }) };
    return { text: clean, ms };
  } catch (e) {
    const ms = Date.now() - t0;
    const error = String((e as Error)?.message || e).slice(0, 120);
    last[engine] = { ok: false, ms, at: Date.now(), error };
    return { text: null, ms, error };
  }
}

export async function aiAssist(task: AiTask): Promise<AiResult> {
  const s = await aiSupply();
  if (!s.projects[task.project]) return { ok: false, reason: "off", error: "مساعد الذكاء متوقف حاليًا." };
  const engines = enginesFor(s.engine, groqReady(), shamReadySync(), extraIds());
  if (!engines.length) return { ok: false, reason: "no_engine", error: "مساعد الذكاء غير متاح الآن." };
  if (!takeAllowance(task.project, task.userKey, task.dailyLimit && task.dailyLimit > 0 ? task.dailyLimit : DAILY)) return { ok: false, reason: "limit", error: "وصلت حدّك اليومي من المساعد. جرّب غدًا." };
  const input = String(task.input || "").slice(0, 4000);
  const max = Math.max(60, Math.min(Number(task.maxTokens) || 500, 800));
  for (const engine of engines) {
    const r = await tryEngine(engine, task.system, input, max);
    if (r.text) return { ok: true, text: r.text, engine, ms: r.ms };
  }
  return { ok: false, reason: "failed", error: "تعذّر الحصول على اقتراح الآن، حاول بعد قليل." };
}

/** Owner's test button: one tiny request per configured engine, in parallel, so the Mini App can show which engine works and how fast. */
export async function aiPing(): Promise<Record<string, { configured: boolean; ok: boolean; ms: number; error?: string }>> {
  const probe = async (engine: AiEngine, configured: boolean) => {
    if (!configured) return { configured, ok: false, ms: 0, error: "not configured" };
    const r = await tryEngine(engine, "أجب بكلمة واحدة فقط.", "قل: جاهز", 20);
    return { configured, ok: Boolean(r.text), ms: r.ms, ...(r.text ? {} : { error: r.error || "empty" }) };
  };
  const engines: [AiEngine, boolean][] = [["groq", groqReady()], ...configuredProviders().map((p): [AiEngine, boolean] => [p.id, true]), ["sham_pro", shamReadySync()]];
  const out: Record<string, { configured: boolean; ok: boolean; ms: number; error?: string }> = {};
  (await Promise.all(engines.map(([e, c]) => probe(e, c)))).forEach((r, i) => { out[engines[i][0]] = r; });
  return out;
}

export const _resetAssistForTests = (): void => { used.clear(); for (const k of Object.keys(last)) delete (last as Record<string, unknown>)[k]; };
