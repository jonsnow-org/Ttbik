// One-time setup code for a model host (Oracle: hosting/oracle/run.sh; Nova's computer hub on a Sprite: hosting/sprite/run.sh). A code works ONCE within 20 minutes and is
// created by the assistant straight in the database (no panel, nothing for the owner to click); the host redeems it here and receives only what it needs: the per-model bearer token (derived
// from CRON_SECRET, which never leaves the server), and the secrets the owner already stored with /secret (AI_HOST_GITHUB_TOKEN, AI_KAGGLE_API_TOKEN). Nothing to remember.
import { createHash, createHmac, randomBytes } from "crypto";
import { prisma } from "@/lib/prisma";
import { derivedToken, type EndpointModel } from "@/lib/modelEndpoints";
import { getSecret } from "@/lib/hostedSecrets";

export const HOST_MODELS: EndpointModel[] = ["sham1", "shampro", "nova", "media", "computer", "qalam"];
const TTL_MIN = 20;

export const hashCode = (code: string): string => createHash("sha256").update("model-host-code|" + code.trim()).digest("hex");
export const newCode = (): string => randomBytes(18).toString("base64url");      // 24 chars, single use

export function parseModels(v: unknown): EndpointModel[] {
  const list = (Array.isArray(v) ? v : String(v ?? "").split(",")).map((x) => String(x).trim()).filter(Boolean);
  const ok = list.filter((m): m is EndpointModel => (HOST_MODELS as string[]).includes(m));
  return Array.from(new Set(ok));
}

/** The environment file the host needs (pure: no database). Values come from the caller; empty ones are left out. */
/** Secrets a model host may receive. The computer hub runs commands written by a model, so it gets its bearer and NOTHING else (no GitHub token, no Kaggle token). */
const NEEDS_GITHUB: EndpointModel[] = ["sham1", "shampro", "nova", "media", "qalam"];      // they publish their tunnel address to the registry branch
const NEEDS_KAGGLE: EndpointModel[] = ["sham1", "shampro"];                         // they download their weights from Kaggle

export function buildHostEnv(models: EndpointModel[], secrets: { githubToken?: string; kaggleToken?: string }, env: Record<string, string | undefined> = process.env): string {
  const lines: string[] = [];
  for (const m of models) {
    const t = derivedToken(m, env);
    if (t) lines.push(`HOST_TOKEN_${m.toUpperCase()}=${t}`);
    // Sham Pro's newer head / motion rows are ciphertext release assets; the key is derived here so CRON_SECRET itself never reaches the host (hosting/hf-space/assetcrypt.py derive_key)
    const secret = (env.CRON_SECRET || "").trim();
    if (m === "shampro" && secret) lines.push(`RELEASE_KEY_SHAMPRO=${createHmac("sha256", secret).update("asset-key:shampro").digest("hex")}`);
  }
  if (secrets.githubToken && models.some((m) => NEEDS_GITHUB.includes(m))) lines.push(`GITHUB_TOKEN=${secrets.githubToken}`);
  if (secrets.kaggleToken && models.some((m) => NEEDS_KAGGLE.includes(m))) lines.push(`KAGGLE_API_TOKEN=${secrets.kaggleToken}`);
  return lines.join("\n") + "\n";
}

let ready: Promise<void> | null = null;
function ensureTable(): Promise<void> {
  ready ??= prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS model_host_codes (hash TEXT PRIMARY KEY, models TEXT NOT NULL, expires_at TIMESTAMPTZ NOT NULL, used_at TIMESTAMPTZ)`).then(() => undefined);
  return ready;
}

/** Single use: the UPDATE succeeds for exactly one caller. Returns the env file text, or null for an unknown / used / expired code. */
export async function redeemCode(code: string): Promise<string | null> {
  if (!/^[A-Za-z0-9_-]{20,40}$/.test(code || "")) return null;
  await ensureTable();
  const rows = (await prisma.$queryRawUnsafe(`UPDATE model_host_codes SET used_at = now() WHERE hash = $1 AND used_at IS NULL AND expires_at > now() RETURNING models`, hashCode(code))) as { models: string }[];
  if (!rows[0]) return null;
  const models = parseModels(rows[0].models);
  return buildHostEnv(models, { githubToken: await getSecret("AI_HOST_GITHUB_TOKEN"), kaggleToken: await getSecret("AI_KAGGLE_API_TOKEN") });
}
