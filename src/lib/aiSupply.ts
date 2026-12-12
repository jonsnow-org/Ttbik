/**
 * The owner's switches for the AI supply of the projects (owner, 2026-12-12): which projects get AI (dating, ads, media, store, then the site tools and the creator hub) and which engine feeds them.
 * Controlled from the models Mini App (OwnerModelsPanel, ops `ai_supply` / `ai_supply_test`); stored in coder_flags (key ai_supply) like the mesh and T-LDM switches.
 *
 *   groq_first (default): Groq answers; Sham Pro is the backup when Groq fails or is out of quota.
 *   groq_only           : Groq only (Sham Pro is never asked).
 *   sham_only           : Sham Pro only (Groq is never asked; slower, but nothing leaves our server).
 *
 * Readers on the hot path (keyboards are built synchronously) use `aiSupplySync()`: the last known value, refreshed in the background every 20 s.
 * The default is ON for every project, so a database hiccup never switches the AI off by itself.
 */
import { prismaDb, type Db } from "@/lib/coderAuth";

export const AI_PROJECTS = ["match", "ads", "media", "store", "tools", "hub", "faq"] as const;
export type AiProject = (typeof AI_PROJECTS)[number];
export const AI_ENGINE_MODES = ["groq_first", "groq_only", "sham_only"] as const;
export type AiEngineMode = (typeof AI_ENGINE_MODES)[number];
export type AiSupply = { projects: Record<AiProject, boolean>; engine: AiEngineMode };

export const DEFAULT_SUPPLY: AiSupply = { projects: { match: true, ads: true, media: true, store: true, tools: true, hub: true, faq: true }, engine: "groq_first" };

const KEY = "ai_supply";
const TTL = 20_000;
let cache: AiSupply = DEFAULT_SUPPLY;
let at = 0;

/** Tolerant parse of the stored JSON: anything missing or unknown falls back to the default (never throws). */
export function parseSupply(raw: string | null | undefined): AiSupply {
  let o: any = null;
  try { o = raw ? JSON.parse(raw) : null; } catch { o = null; }
  const projects = { ...DEFAULT_SUPPLY.projects };
  for (const p of AI_PROJECTS) if (o && o.projects && typeof o.projects[p] === "boolean") projects[p] = o.projects[p];
  const engine = (AI_ENGINE_MODES as readonly string[]).includes(o?.engine) ? (o.engine as AiEngineMode) : DEFAULT_SUPPLY.engine;
  return { projects, engine };
}

async function ensureTable(db: Db): Promise<void> {
  await db.exec(`CREATE TABLE IF NOT EXISTS coder_flags (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
}

export async function aiSupply(db: Db = prismaDb, force = false): Promise<AiSupply> {
  if (!force && Date.now() - at < TTL) return cache;
  try {
    await ensureTable(db);
    const rows = await db.query<{ value: string }>(`SELECT value FROM coder_flags WHERE key = $1`, KEY);
    cache = parseSupply(rows[0]?.value);
  } catch { /* keep the last known value */ }
  at = Date.now();
  return cache;
}

/** The last known value right now; a stale one triggers a background refresh. Never blocks, never throws. */
export function aiSupplySync(): AiSupply {
  if (Date.now() - at >= TTL) { at = Date.now() - TTL + 3_000; void aiSupply(prismaDb, true).catch(() => null); }
  return cache;
}

export async function setAiSupply(patch: { projects?: Partial<Record<AiProject, boolean>>; engine?: AiEngineMode }, db: Db = prismaDb): Promise<AiSupply> {
  const cur = await aiSupply(db, true);
  const next: AiSupply = { projects: { ...cur.projects }, engine: cur.engine };
  if (patch.projects) for (const p of AI_PROJECTS) if (typeof patch.projects[p] === "boolean") next.projects[p] = patch.projects[p] as boolean;
  if (patch.engine && (AI_ENGINE_MODES as readonly string[]).includes(patch.engine)) next.engine = patch.engine;
  await ensureTable(db);
  await db.exec(`INSERT INTO coder_flags (key, value, updated_at) VALUES ($1, $2, now()) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()`, KEY, JSON.stringify(next));
  cache = next;
  at = Date.now();
  return cache;
}

export const _setSupplyForTests = (s: AiSupply): void => { cache = s; at = Date.now(); };
