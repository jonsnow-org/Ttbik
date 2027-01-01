// The way the site reaches Qalam's OWN inference server (qalam/serve/server.py, run on the Oracle box by deploy/oracle: profile "qalam").
// This file is only a transport: it sends a prompt and returns what Qalam produced. It builds no prompt, rewrites no word and never falls back to another model.
// Two addresses are tried in order: the box's internal one (the site container sits on the same Docker network: http://qalam:8800) and the box's public HTTPS address (/qalam-srv/ in Caddy).
// The bearer key is derived from CRON_SECRET (HMAC, the same derivation the server does), never stored or sent anywhere else.
import { createHmac } from "crypto";
import { liveEndpoint } from "@/lib/modelEndpoints";
import { isRetiredUrl } from "@/lib/retiredHosts";

export type QalamHealth = { reachable: boolean; phase: "idle" | "loading" | "ready" | "busy" | "error" | "down"; loaded: boolean; step: number | null; sha: string | null; error: string | null; via: string };
export type QalamFile = { name: string; b64: string };
export type QalamAnswer = { ok: true; files?: QalamFile[]; call?: { name: string; args: Record<string, unknown> }; stream?: number[]; reply: string; step: number | null; sha: string; why: string | null; promptTokens: number; newTokens: number; loadMs: number; genMs: number; totalMs: number }
  | { ok: false; status: number; error: string; phase?: string };

export const qalamKey = (env: Record<string, string | undefined> = process.env): string => {
  const secret = (env.CRON_SECRET || "").trim();
  return secret ? createHmac("sha256", secret).update("model-token:qalam").digest("hex") : "";
};

/** Qalam's endpoints in the order they are tried. QALAM_URL (comma list) overrides; the defaults are the box's internal and public addresses. */
export function qalamBases(env: Record<string, string | undefined> = process.env): string[] {
  const live = (x: string) => !isRetiredUrl(x, env);
  const custom = (env.QALAM_URL || "").split(",").map((x) => x.trim().replace(/\/+$/, "")).filter(Boolean).filter(live);
  if (custom.length) return custom;
  // 2026-12-17: no built-in public address any more. The old one (the deleted Oracle VM) dropped packets, so a Qalam chat waited up to 100 s on it.
  // A public address is used only when QALAM_PUBLIC_URL names a live one.
  const pub = (env.QALAM_PUBLIC_URL || "").trim().replace(/\/+$/, "");
  // a model host (Lightning Studio, GitHub runner) registers its live address; src/lib/modelEndpointsEnv.ts writes it into QALAM_HOST_URL every minute
  const host = (env.QALAM_HOST_URL || "").trim().replace(/\/+$/, "");
  return [...(host && live(host) ? [host] : []), "http://qalam:8800", ...(pub && live(pub) ? [pub] : [])];
}

/** The addresses with the host's LIVE registered one first. A fresh server instance has not run the minute sync yet, so it asks the registry itself
 *  (live 2026-12-31: Qalam's screen said "unreachable" while its host answered, because QALAM_HOST_URL was still empty). */
async function basesNow(env: Record<string, string | undefined>): Promise<string[]> {
  const live = env === process.env ? await liveEndpoint("qalam").catch(() => null) : null;
  return qalamBases(live ? { ...env, QALAM_HOST_URL: live.url } : env);
}

const j = async (res: Response) => res.json().catch(() => null) as Promise<Record<string, any> | null>;

export async function qalamHealth(f: typeof fetch = fetch, env: Record<string, string | undefined> = process.env): Promise<QalamHealth> {
  // every address is asked at once (one slow address no longer delays the next); the first good answer in list order wins
  const answers = await Promise.all((await basesNow(env)).map(async (base) => {
    try {
      const r = await f(`${base}/health`, { cache: "no-store", signal: AbortSignal.timeout(4000) });
      const d = await j(r);
      if (r.ok && d && d.model === "qalam") return { reachable: true, phase: d.phase || "idle", loaded: Boolean(d.loaded), step: typeof d.step === "number" ? d.step : null, sha: d.sha || null, error: d.error || null, via: base.startsWith("http://") ? "internal" : "public" } as QalamHealth;
    } catch { /* the next address */ }
    return null;
  }));
  const hit = answers.find((a) => a);
  if (hit) return hit;
  return { reachable: false, phase: "down", loaded: false, step: null, sha: null, error: null, via: "" };
}

/** One prompt to Qalam. A first message after a quiet period loads the model (and, the very first time, downloads the published checkpoint): allow a long wait. */
export async function qalamChat(text: string, o: { image?: string; audio?: string; user?: string; owner?: boolean; maxNew?: number; temperature?: number; topP?: number; history?: { q: string; a: string }[]; tools?: string[]; resume?: { stream: number[]; result: string; ok: boolean } } = {}, f: typeof fetch = fetch, env: Record<string, string | undefined> = process.env, timeoutMs = 100_000): Promise<QalamAnswer> {
  const key = qalamKey(env);
  if (!key) return { ok: false, status: 503, error: "no key configured on this server (CRON_SECRET)" };
  let last: QalamAnswer = { ok: false, status: 503, error: "Qalam's host is not reachable from this server" };
  for (const base of await basesNow(env)) {
    try {
      const r = await f(`${base}/chat`, { method: "POST", cache: "no-store", headers: { "content-type": "application/json", authorization: `Bearer ${key}` }, body: JSON.stringify({ text, max_new: o.maxNew ?? 80, temperature: o.temperature ?? 0.7, top_p: o.topP ?? 0.9, ...(o.history?.length ? { history: o.history.slice(-6) } : {}), ...(o.tools?.length ? { tools: o.tools } : {}), ...(o.resume ? { resume: o.resume } : {}), ...(o.image ? { image: o.image } : {}), ...(o.audio ? { audio: o.audio } : {}), ...(o.user ? { user: o.user } : {}), ...(o.owner ? { owner: true } : {}) }), signal: AbortSignal.timeout(timeoutMs) });
      const d = await j(r);
      if (r.ok && d?.ok) return { ok: true, ...(d.call?.name && Array.isArray(d.stream) ? { call: { name: String(d.call.name), args: (d.call.args || {}) as Record<string, unknown> }, stream: d.stream as number[] } : {}), reply: String(d.reply ?? ""), ...(Array.isArray(d.files) && d.files.length ? { files: (d.files as QalamFile[]).filter((f) => f?.name && f?.b64).slice(0, 3) } : {}), step: typeof d.step === "number" ? d.step : null, sha: String(d.sha || ""), why: d.why ?? null, promptTokens: Number(d.prompt_tokens) || 0, newTokens: Number(d.new_tokens) || 0, loadMs: Number(d.load_ms) || 0, genMs: Number(d.gen_ms) || 0, totalMs: Number(d.total_ms) || 0 };
      last = { ok: false, status: r.status, error: String(d?.error || `HTTP ${r.status}`), phase: d?.phase };
      if (r.status === 429 || r.status === 401) return last;         // reached the host: another address would say the same
    } catch (e) {
      last = { ok: false, status: 503, error: `Qalam's host did not answer (${(e as Error)?.name === "TimeoutError" ? "timeout" : "unreachable"})` };
    }
  }
  return last;
}

/** «انسَ معلوماتي»: the model deletes what it keeps about this user itself (its turns, notes, task experience). */
export async function qalamForget(user: string, f: typeof fetch = fetch, env: Record<string, string | undefined> = process.env): Promise<boolean> {
  const key = qalamKey(env);
  if (!key) return false;
  for (const base of await basesNow(env)) {
    try {
      const r = await f(`${base}/forget`, { method: "POST", cache: "no-store", headers: { "content-type": "application/json", authorization: `Bearer ${key}` }, body: JSON.stringify({ user }), signal: AbortSignal.timeout(8000) });
      if (r.ok) return true;
    } catch { /* the next address */ }
  }
  return false;
}

/** What the model itself keeps about this user (its host), or null when the host cannot be asked. */
export async function qalamMemory(user: string, f: typeof fetch = fetch, env: Record<string, string | undefined> = process.env): Promise<{ turns: number; tasks: number; notes: string[] } | null> {
  const key = qalamKey(env);
  if (!key) return null;
  for (const base of await basesNow(env)) {
    try {
      const r = await f(`${base}/memory?user=${encodeURIComponent(user)}`, { cache: "no-store", headers: { authorization: `Bearer ${key}` }, signal: AbortSignal.timeout(8000) });
      const d = await j(r);
      if (r.ok && d?.ok) return { turns: Number(d.turns) || 0, tasks: Number(d.tasks) || 0, notes: Array.isArray(d.notes) ? d.notes.map(String) : [] };
    } catch { /* the next address */ }
  }
  return null;
}
