// The way the site reaches Qalam's OWN inference server (qalam/serve/server.py, run on the Oracle box by deploy/oracle: profile "qalam").
// This file is only a transport: it sends a prompt and returns what Qalam produced. It builds no prompt, rewrites no word and never falls back to another model.
// Two addresses are tried in order: the box's internal one (the site container sits on the same Docker network: http://qalam:8800) and the box's public HTTPS address (/qalam-srv/ in Caddy).
// The bearer key is derived from CRON_SECRET (HMAC, the same derivation the server does), never stored or sent anywhere else.
import { createHmac } from "crypto";

export type QalamHealth = { reachable: boolean; phase: "idle" | "loading" | "ready" | "busy" | "error" | "down"; loaded: boolean; step: number | null; sha: string | null; error: string | null; via: string };
export type QalamAnswer = { ok: true; reply: string; step: number | null; sha: string; why: string | null; promptTokens: number; newTokens: number; loadMs: number; genMs: number; totalMs: number }
  | { ok: false; status: number; error: string; phase?: string };

export const qalamKey = (env: Record<string, string | undefined> = process.env): string => {
  const secret = (env.CRON_SECRET || "").trim();
  return secret ? createHmac("sha256", secret).update("model-token:qalam").digest("hex") : "";
};

/** Qalam's endpoints in the order they are tried. QALAM_URL (comma list) overrides; the defaults are the box's internal and public addresses. */
export function qalamBases(env: Record<string, string | undefined> = process.env): string[] {
  const custom = (env.QALAM_URL || "").split(",").map((x) => x.trim().replace(/\/+$/, "")).filter(Boolean);
  if (custom.length) return custom;
  const pub = (env.QALAM_PUBLIC_URL || "https://89-168-89-15.sslip.io/qalam-srv").trim().replace(/\/+$/, "");
  // a model host (Lightning Studio, GitHub runner) registers its live address; src/lib/modelEndpointsEnv.ts writes it into QALAM_HOST_URL every minute
  const host = (env.QALAM_HOST_URL || "").trim().replace(/\/+$/, "");
  return [...(host ? [host] : []), "http://qalam:8800", pub];
}

const j = async (res: Response) => res.json().catch(() => null) as Promise<Record<string, any> | null>;

export async function qalamHealth(f: typeof fetch = fetch, env: Record<string, string | undefined> = process.env): Promise<QalamHealth> {
  for (const base of qalamBases(env)) {
    try {
      const r = await f(`${base}/health`, { cache: "no-store", signal: AbortSignal.timeout(4000) });
      const d = await j(r);
      if (r.ok && d && d.model === "qalam") return { reachable: true, phase: d.phase || "idle", loaded: Boolean(d.loaded), step: typeof d.step === "number" ? d.step : null, sha: d.sha || null, error: d.error || null, via: base.startsWith("http://") ? "internal" : "public" };
    } catch { /* the next address */ }
  }
  return { reachable: false, phase: "down", loaded: false, step: null, sha: null, error: null, via: "" };
}

/** One prompt to Qalam. A first message after a quiet period loads the model (and, the very first time, downloads the published checkpoint): allow a long wait. */
export async function qalamChat(text: string, o: { maxNew?: number; temperature?: number; topP?: number } = {}, f: typeof fetch = fetch, env: Record<string, string | undefined> = process.env, timeoutMs = 100_000): Promise<QalamAnswer> {
  const key = qalamKey(env);
  if (!key) return { ok: false, status: 503, error: "no key configured on this server (CRON_SECRET)" };
  let last: QalamAnswer = { ok: false, status: 503, error: "Qalam's host is not reachable from this server" };
  for (const base of qalamBases(env)) {
    try {
      const r = await f(`${base}/chat`, { method: "POST", cache: "no-store", headers: { "content-type": "application/json", authorization: `Bearer ${key}` }, body: JSON.stringify({ text, max_new: o.maxNew ?? 80, temperature: o.temperature ?? 0.7, top_p: o.topP ?? 0.9 }), signal: AbortSignal.timeout(timeoutMs) });
      const d = await j(r);
      if (r.ok && d?.ok) return { ok: true, reply: String(d.reply ?? ""), step: typeof d.step === "number" ? d.step : null, sha: String(d.sha || ""), why: d.why ?? null, promptTokens: Number(d.prompt_tokens) || 0, newTokens: Number(d.new_tokens) || 0, loadMs: Number(d.load_ms) || 0, genMs: Number(d.gen_ms) || 0, totalMs: Number(d.total_ms) || 0 };
      last = { ok: false, status: r.status, error: String(d?.error || `HTTP ${r.status}`), phase: d?.phase };
      if (r.status === 429 || r.status === 401) return last;         // reached the host: another address would say the same
    } catch (e) {
      last = { ok: false, status: 503, error: `Qalam's host did not answer (${(e as Error)?.name === "TimeoutError" ? "timeout" : "unreachable"})` };
    }
  }
  return last;
}
