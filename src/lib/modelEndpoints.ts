// Where the owner's models run right now. Each model is hosted by a free GitHub runner (hosting/gh-runner/host.py) behind a Cloudflare quick
// tunnel; the runner publishes <model>.json on the public `model-endpoints` branch every minute. The site reads it here and feeds the answer into the
// hosted-secret layer under the names the model routes already read (AI_SHAM_V1_LIGHTNING_URLS, AI_NOVA_LIGHTNING_URLS ...), so no route changes.
// The bearer token is derived on both sides from CRON_SECRET (HMAC) and is never published.
import { createHmac } from "crypto";

export type EndpointModel = "sham1" | "shampro" | "nova" | "media" | "computer" | "qalam";
const RAW = process.env.MODEL_ENDPOINTS_BASE || "https://raw.githubusercontent.com/jonsnow-org/Ttbik/model-endpoints";
const FRESH_MS = 15 * 60_000;
const FRESH_SPACE_MS = 12 * 3_600_000;   // a Space keeps one fixed URL and GitHub cron is unreliable (one scheduled keeper run in 8 h on 2026-12-06): an old record still points at the live Space

/** secret name -> [model, what]. Names the routes already read; a fresh registry record wins over a stale stored value. */
export const REGISTRY_NAMES: Record<string, [EndpointModel, "url" | "token"]> = {
  AI_SHAM_V1_LIGHTNING_URLS: ["sham1", "url"], AI_SHAM_V1_URL: ["sham1", "url"],
  AI_SHAM_V1_LIGHTNING_TOKEN: ["sham1", "token"], AI_SHAM_V1_TOKEN: ["sham1", "token"],
  AI_SHAM_V2_LIGHTNING_URL: ["shampro", "url"], AI_SHAM_V2_LIGHTNING_TOKEN: ["shampro", "token"],
  AI_NOVA_LIGHTNING_URLS: ["nova", "url"], AI_NOVA_LIGHTNING_TOKEN: ["nova", "token"],
};

type Rec = { url: string; t: number; phase: string };

/** Models hosted on a platform with a permanent address (no tunnel, nothing to publish): Nova's computer hub runs on a Sprite (Fly.io), 8 vCPU / 16 GB, isolated from Athar
 *  and from every secret. The address is public, the hub itself answers only to the derived bearer (hosting/sprite/run.sh). Override with MODEL_STATIC_<MODEL>. */
const STATIC_ENDPOINTS: Partial<Record<EndpointModel, string>> = { computer: "https://nova-computer-test-b7knh.sprites.app" };
const staticUrl = (model: EndpointModel): string => (process.env[`MODEL_STATIC_${model.toUpperCase()}`] || STATIC_ENDPOINTS[model] || "").trim().replace(/\/+$/, "");
const cache = new Map<EndpointModel, { rec: Rec | null; at: number }>();
const inflight = new Map<EndpointModel, Promise<void>>();

export function derivedToken(model: EndpointModel, env: Record<string, string | undefined> = process.env): string {
  const secret = (env.CRON_SECRET || "").trim();
  return secret ? createHmac("sha256", secret).update(`model-token:${model}`).digest("hex") : "";
}

function fresh(rec: Rec | null): rec is Rec {
  return Boolean(rec && rec.phase === "ready" && /^https:\/\/[a-z0-9-]+\.(trycloudflare\.com|lhr\.life|hf\.space|sprites\.app|sslip\.io)(\/[a-z0-9_-]{1,24})?$/.test(rec.url) && Date.now() - rec.t * 1000 < (/\.(hf\.space|sprites\.app|sslip\.io)(\/|$)/.test(rec.url) ? FRESH_SPACE_MS : FRESH_MS));
}

async function load(model: EndpointModel): Promise<void> {
  const fixed = staticUrl(model);
  const asStatic = (): Rec => ({ url: fixed, t: Math.floor(Date.now() / 1000), phase: "ready" });
  try {
    const r = await fetch(`${RAW}/${model}.json?ts=${Math.floor(Date.now() / 30_000)}`, { cache: "no-store", signal: AbortSignal.timeout(8000) });
    const j = r.ok ? ((await r.json()) as Rec) : null;
    const rec = j && typeof j.url === "string" ? { url: j.url, t: Number(j.t) || 0, phase: String(j.phase || "") } : null;
    // A live runner record wins over the fixed address: the fixed one (the Sprite) can be blocked (Fly.io answered 402 billing_blocked on 2026-12-16 while a runner hub was live),
    // and a fixed address used to hide the live record for good. The fixed address is the fallback when no record is fresh.
    cache.set(model, { rec: fixed && !fresh(rec) ? asStatic() : rec, at: Date.now() });
  } catch {
    if (fixed) { cache.set(model, { rec: asStatic(), at: Date.now() }); return; }
    const old = cache.get(model);
    cache.set(model, { rec: old?.rec ?? null, at: Date.now() - 20_000 });   // retry soon, keep the last good record
  }
}

/** Refresh a record if older than ~30 s (shared across concurrent callers). */
export function refreshEndpoint(model: EndpointModel): Promise<void> {
  const hit = cache.get(model);
  if (hit && Date.now() - hit.at < 30_000) return Promise.resolve();
  let p = inflight.get(model);
  if (!p) { p = load(model).finally(() => inflight.delete(model)); inflight.set(model, p); }
  return p;
}

/** Value for a registry-backed secret name, or "" when the registry has nothing fresh (the caller then uses the stored/env value). */
export function registryValue(name: string): string {
  const m = REGISTRY_NAMES[name];
  if (!m || process.env.NODE_ENV === "test" || /^(0|off|false)$/i.test(process.env.MODEL_ENDPOINTS || "")) return "";
  const [model, what] = m;
  void refreshEndpoint(model);
  const rec = cache.get(model)?.rec ?? null;
  if (!fresh(rec)) return "";
  return what === "url" ? rec.url : derivedToken(model);
}

export async function registryValueAsync(name: string): Promise<string> {
  const m = REGISTRY_NAMES[name];
  if (!m || process.env.NODE_ENV === "test" || /^(0|off|false)$/i.test(process.env.MODEL_ENDPOINTS || "")) return "";
  await refreshEndpoint(m[0]);
  return registryValue(name);
}

/** The freshest live record of a model (url + derived token), or null. Used by the env sync below. */
/** What the public registry says about a model right now: its phase ("ready", "booting", "unreachable…") or null when there is no record / the registry is off. Used to tell a user the truth. */
export async function endpointPhase(model: EndpointModel): Promise<string | null> {
  if (process.env.NODE_ENV === "test" || /^(0|off|false)$/i.test(process.env.MODEL_ENDPOINTS || "")) return null;
  await refreshEndpoint(model);
  return cache.get(model)?.rec?.phase || null;
}

export async function liveEndpoint(model: EndpointModel): Promise<{ url: string; token: string } | null> {
  if (process.env.NODE_ENV === "test" || /^(0|off|false)$/i.test(process.env.MODEL_ENDPOINTS || "")) return null;
  await refreshEndpoint(model);
  const rec = cache.get(model)?.rec ?? null;
  return fresh(rec) ? { url: rec.url, token: derivedToken(model) } : null;
}
