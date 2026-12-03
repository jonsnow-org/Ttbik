// Keeps explicitly provisioned Lightning model services warm on the always-on application host.
// Each service is probed with its own endpoint and bearer credential. No ModelScope control-plane calls or implicit provider defaults.

import { getSecret } from "@/lib/hostedSecrets";

export const KEEP_AWAKE_MS = 8 * 60_000;

const ENDPOINT_KEYS = [
  "NOVA_STUDIO_URLS", "OPEN_CODER_STUDIO_URL", "OPEN_CODER_STUDIO_URLS",
  "NOVA2_STUDIO_URLS", "NOVA_IMAGE_STUDIO_URL", "NOVA_MEDIA_STUDIO_URL",
  "NOVA2_MEDIA_STUDIO_URL", "NOVA_COMPUTER_STUDIO_URL", "COMPUTER_STUDIO_URL",
  "NOVA2_COMPUTER_STUDIO_URL", "SHAM_V2_URL", "SHAM_V1_LIGHTNING_URLS",
] as const;

type LightningService = { owner: string; name: string; url: string };

function parseLightningUrl(raw: string): LightningService | null {
  try {
    const u = new URL(raw.trim());
    if (u.protocol !== "https:" || !/\.lightning\.ai$|\.litng\.ai$/i.test(u.hostname)) return null;
    const url = u.toString().replace(/\/+$/, "");
    return { owner: "lightning", name: u.hostname.split(".")[0], url };
  } catch {
    return null;
  }
}

/** Compatibility parser names now accept only Lightning public service URLs. */
export function parseStudioUrl(raw: string): LightningService | null {
  return parseLightningUrl(raw);
}
export function parseAiStudioUrl(raw: string): LightningService | null {
  return parseLightningUrl(raw);
}

export function studiosToKeepAwake(env: Record<string, string | undefined> = process.env): LightningService[] {
  const seen = new Map<string, LightningService>();
  for (const key of ENDPOINT_KEYS) {
    for (const part of String(env[key] || "").split(",")) {
      const service = parseLightningUrl(part);
      if (service) seen.set(service.url, service);
    }
  }
  return [...seen.values()];
}

const ENDPOINT_SECRETS: Record<string, string> = {
  NOVA_STUDIO_URLS: "AI_NOVA_LIGHTNING_URLS",
  OPEN_CODER_STUDIO_URL: "AI_NOVA_LIGHTNING_URLS",
  OPEN_CODER_STUDIO_URLS: "AI_NOVA_LIGHTNING_URLS",
  NOVA2_STUDIO_URLS: "AI_NOVA2_URLS",
  NOVA_IMAGE_STUDIO_URL: "AI_NOVA_IMAGE_LIGHTNING_URL",
  NOVA_MEDIA_STUDIO_URL: "AI_NOVA_MEDIA_LIGHTNING_URL",
  NOVA2_MEDIA_STUDIO_URL: "AI_NOVA2_MEDIA_LIGHTNING_URL",
  NOVA_COMPUTER_STUDIO_URL: "AI_NOVA_COMPUTER_LIGHTNING_URL",
  COMPUTER_STUDIO_URL: "AI_NOVA_COMPUTER_LIGHTNING_URL",
  NOVA2_COMPUTER_STUDIO_URL: "AI_NOVA2_COMPUTER_LIGHTNING_URL",
  SHAM_V2_URL: "AI_SHAM_V2_LIGHTNING_URL",
  SHAM_V1_LIGHTNING_URLS: "AI_SHAM_V1_LIGHTNING_URLS",
};

async function studiosToKeepAwakeAsync(env: Record<string, string | undefined>): Promise<LightningService[]> {
  const resolved = { ...env };
  for (const [key, secret] of Object.entries(ENDPOINT_SECRETS)) {
    if (!String(resolved[key] || "").trim()) resolved[key] = await getSecret(secret);
  }
  return studiosToKeepAwake(resolved);
}

function same(env: Record<string, string | undefined>, url: string, key: string): boolean {
  return String(env[key] || "").split(",").some((x) => x.trim().replace(/\/+$/, "") === url);
}
async function credential(env: Record<string, string | undefined>, url: string): Promise<string> {
  const choose = async (envKey: string, secretKey: string, fallback?: string) =>
    String(env[envKey] || (fallback ? env[fallback] : "") || await getSecret(secretKey) || "").trim();

  if (same(env, url, "NOVA2_MEDIA_STUDIO_URL")) return choose("NOVA2_MEDIA_LIGHTNING_TOKEN", "AI_NOVA2_MEDIA_LIGHTNING_TOKEN");
  if (same(env, url, "NOVA_MEDIA_STUDIO_URL")) return choose("NOVA_MEDIA_LIGHTNING_TOKEN", "AI_NOVA_MEDIA_LIGHTNING_TOKEN");
  if (same(env, url, "NOVA_IMAGE_STUDIO_URL")) return choose("NOVA_IMAGE_LIGHTNING_TOKEN", "AI_NOVA_IMAGE_LIGHTNING_TOKEN");
  if (same(env, url, "NOVA2_COMPUTER_STUDIO_URL")) return choose("NOVA2_COMPUTER_LIGHTNING_TOKEN", "AI_NOVA2_LIGHTNING_TOKEN", "NOVA2_LIGHTNING_TOKEN");
  if (same(env, url, "NOVA_COMPUTER_STUDIO_URL") || same(env, url, "COMPUTER_STUDIO_URL")) return choose("NOVA_COMPUTER_LIGHTNING_TOKEN", "AI_NOVA_LIGHTNING_TOKEN", "NOVA_LIGHTNING_TOKEN");
  if (same(env, url, "NOVA2_STUDIO_URLS")) return choose("NOVA2_LIGHTNING_TOKEN", "AI_NOVA2_LIGHTNING_TOKEN");
  if (same(env, url, "NOVA_STUDIO_URLS") || same(env, url, "OPEN_CODER_STUDIO_URL") || same(env, url, "OPEN_CODER_STUDIO_URLS")) return choose("NOVA_LIGHTNING_TOKEN", "AI_NOVA_LIGHTNING_TOKEN");
  if (same(env, url, "SHAM_V2_URL")) return choose("SHAM_V2_LIGHTNING_TOKEN", "AI_SHAM_V2_LIGHTNING_TOKEN");
  if (same(env, url, "SHAM_V1_LIGHTNING_URLS")) return choose("SHAM_V1_LIGHTNING_TOKEN", "AI_SHAM_V1_LIGHTNING_TOKEN");
  return "";
}

async function ping(url: string, token: string, fetchFn: typeof fetch): Promise<string> {
  if (!token) return "no_token";
  try {
    const response = await fetchFn(url + "/", {
      headers: { Authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(20_000),
    });
    return String(response.status);
  } catch (error) {
    return `error ${String((error as Error)?.name || error).slice(0, 40)}`;
  }
}

export async function keepAwakeOnce(fetchFn: typeof fetch = fetch, env: Record<string, string | undefined> = process.env): Promise<Record<string, string>> {
  if ((env.STUDIO_KEEP_AWAKE || "").trim() === "0") return {};
  const out: Record<string, string> = {};
  for (const service of await studiosToKeepAwakeAsync(env)) {
    const token = await credential(env, service.url);
    out[service.name] = await ping(service.url, token, fetchFn);
  }
  return out;
}

/** Historical function name retained for callers; the listed endpoints must now be Lightning URLs. */
export async function keepNova2AwakeOnce(urls: string[], token: string, fetchFn: typeof fetch = fetch): Promise<Record<string, string>> {
  const out: Record<string, string> = {};
  for (const service of urls.map(parseLightningUrl).filter((x): x is LightningService => Boolean(x))) {
    out[service.name] = await ping(service.url, token, fetchFn);
  }
  return out;
}

async function warmTick(): Promise<void> {
  const { warmNovaStarts } = await import("@/lib/coderSections");
  const result = await warmNovaStarts();
  const cold = Object.entries(result).flatMap(([model, states]) =>
    Object.entries(states).filter(([, state]) => state === "warming").map(([base]) => `${model}@${base}`),
  );
  if (cold.length) console.log("[nova-start-warm] warming", cold.join(", ").slice(0, 400));
}

export function startKeepAwake(): void {
  if ((process.env.STUDIO_KEEP_AWAKE || "").trim() === "0") return;
  const tick = () => {
    void keepAwakeOnce().catch(() => undefined);
    void warmTick().catch(() => undefined);
  };
  const first = setTimeout(tick, 90_000);
  first.unref?.();
  const timer = setInterval(tick, KEEP_AWAKE_MS);
  timer.unref?.();
}
