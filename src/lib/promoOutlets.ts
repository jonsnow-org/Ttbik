/**
 * Extra promo destinations the owner authorises: HTTPS webhooks they register (Postiz, Buffer, Make, n8n, their own site).
 * Slack/Discord OAuth in this app is read-only, so we never post there through those connectors.
 * A webhook is off until the owner enables it. Same caps as Telegram posts (cadence, quiet hours, dedup, flood gap).
 * Never posts as the owner's personal Telegram account. Never uses a userbot / MTProto.
 */
import { prismaDb, type Db } from "@/lib/coderAuth";
import { LIMITS, textHash, type PromoModel, type Project, type PromoLog } from "@/lib/promoSupervisor";

export type Outlet = {
  id: string; model: PromoModel; name: string; url: string; enabled: boolean;
  cadenceH: number; lastPostAt: string | null; nextAt: string | null; note: string;
};

export function normWebhook(raw: unknown): string {
  const u = new URL(String(raw || "").trim());
  if (u.protocol !== "https:") throw new Error("webhook must be https");
  if (u.hostname === "localhost" || u.hostname === "127.0.0.1" || u.hostname.endsWith(".local")) throw new Error("webhook host not allowed");
  return u.toString();
}

export interface OutletStore {
  list(): Promise<Outlet[]>;
  get(id: string): Promise<Outlet | null>;
  put(o: Outlet): Promise<void>;
  remove(id: string): Promise<void>;
}

export function memoryOutlets(): OutletStore & { _rows: Outlet[] } {
  const rows = new Map<string, Outlet>();
  return {
    _rows: [] as Outlet[],
    async list() { return [...rows.values()].map((o) => ({ ...o })); },
    async get(id) { const o = rows.get(id); return o ? { ...o } : null; },
    async put(o) { rows.set(o.id, { ...o }); this._rows = [...rows.values()]; },
    async remove(id) { rows.delete(id); this._rows = [...rows.values()]; },
  };
}

let ready = false;
export function sqlOutlets(db: Db = prismaDb, model: PromoModel = "coder"): OutletStore {
  const table = model === "sham_v2" ? "promo_sham_outlets" : "promo_outlets";
  const tables = async () => {
    if (db === prismaDb && ready && model === "coder") return;
    await db.exec(`CREATE TABLE IF NOT EXISTS ${table} (id TEXT PRIMARY KEY, data JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    if (db === prismaDb && model === "coder") ready = true;
  };
  const map = (r: any): Outlet => ({ ...(typeof r.data === "string" ? JSON.parse(r.data) : r.data), id: String(r.id) });
  return {
    async list() { await tables(); return (await db.query<any>(`SELECT id, data FROM ${table} ORDER BY updated_at DESC`)).map(map); },
    async get(id) { await tables(); const r = await db.query<any>(`SELECT id, data FROM ${table} WHERE id = $1`, id); return r[0] ? map(r[0]) : null; },
    async put(o) { await tables(); await db.exec(`INSERT INTO ${table} (id, data, updated_at) VALUES ($1, $2::jsonb, now()) ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data, updated_at = now()`, o.id, JSON.stringify(o)); },
    async remove(id) { await tables(); await db.exec(`DELETE FROM ${table} WHERE id = $1`, id); },
  };
}

export const newOutlet = (model: PromoModel, name: string, url: string): Outlet => ({
  id: `wh_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
  model, name: String(name || "webhook").slice(0, 80), url: normWebhook(url), enabled: false,
  cadenceH: LIMITS.defCadenceH, lastPostAt: null, nextAt: null, note: "",
});

export type PostFn = (url: string, body: Record<string, unknown>) => Promise<void>;

export const defaultPost: PostFn = async (url, body) => {
  const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json", "user-agent": "ttbik-promo" }, body: JSON.stringify(body), signal: AbortSignal.timeout(15000) });
  if (!r.ok) throw new Error(`webhook ${r.status}`);
};

export function dueOutlets(list: Outlet[], logs: PromoLog[], now: Date): Outlet[] {
  const dayAgo = now.getTime() - 86400_000;
  const sent = logs.filter((l) => l.status === "sent");
  return list.filter((o) => o.enabled)
    .filter((o) => !o.nextAt || Date.parse(o.nextAt) <= now.getTime())
    .filter((o) => sent.filter((l) => l.chatId === `outlet:${o.id}` && Date.parse(l.at) > dayAgo).length < 1)
    .sort((a, b) => Date.parse(a.nextAt || "1970-01-01") - Date.parse(b.nextAt || "1970-01-01"));
}

/** Post one promo to a due webhook. The caller already applied global caps. Returns whether something was sent. */
export async function postOutlet(opts: {
  outlet: Outlet; project: Project; text: string; composer: string; now: Date; store: OutletStore;
  log: (row: Omit<PromoLog, "at"> & { at?: string }) => Promise<void>;
  post?: PostFn; random?: () => number; model: PromoModel;
}): Promise<"sent" | "failed"> {
  const post = opts.post || defaultPost;
  const chatId = `outlet:${opts.outlet.id}`;
  try {
    await post(opts.outlet.url, { text: opts.text, title: opts.project.title, link: opts.project.link, projectId: opts.project.id, model: opts.model, at: opts.now.toISOString() });
    const next = new Date(opts.now.getTime() + opts.outlet.cadenceH * 3600_000 * (1 + LIMITS.jitter * (opts.random || Math.random)()));
    await opts.store.put({ ...opts.outlet, lastPostAt: opts.now.toISOString(), nextAt: next.toISOString(), note: "" });
    await opts.log({ chatId, projectId: opts.project.id, status: "sent", text: opts.text, note: `${opts.outlet.name} · ${opts.project.title}`, composer: opts.composer, hash: textHash(opts.text) });
    return "sent";
  } catch (e) {
    const msg = String((e as Error)?.message || e).slice(0, 200);
    await opts.store.put({ ...opts.outlet, note: msg, nextAt: new Date(opts.now.getTime() + 3600_000).toISOString() });
    await opts.log({ chatId, projectId: opts.project.id, status: "fail", text: opts.text, note: msg, composer: opts.composer, hash: textHash(opts.text) });
    return "failed";
  }
}
