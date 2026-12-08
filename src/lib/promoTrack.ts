/**
 * Click tracking for promo posts. Each outgoing link is replaced by a short URL on our site (`/p/<code>`)
 * that counts the click and redirects to the real project link. Local: our own table, no external analytics.
 */
import { defaultModelId } from "@/lib/defaultModel";
import { randomBytes } from "crypto";
import { prismaDb, type Db } from "@/lib/coderAuth";
import { publicSiteUrl } from "@/lib/siteUrl";

export type ClickRow = { code: string; model: string; projectId: number; chatId: string; targetUrl: string; clicks: number; createdAt: string };

export const newCode = (): string => randomBytes(5).toString("base64url").replace(/[^A-Za-z0-9]/g, "").slice(0, 8) || randomBytes(6).toString("hex").slice(0, 8);

export function trackUrl(code: string): string {
  return `${publicSiteUrl().replace(/\/$/, "")}/p/${code}`;
}

/** Replace the project's own link with the tracked URL, once. */
export function applyTrackedLink(text: string, projectLink: string, tracked: string): string {
  const t = String(text || "");
  if (!projectLink || !tracked) return t;
  if (t.includes(tracked)) return t;
  return t.includes(projectLink) ? t.replace(projectLink, tracked) : `${t}\n\n${tracked}`;
}

export interface ClickStore {
  issue(row: Omit<ClickRow, "clicks" | "createdAt" | "code"> & { code?: string }): Promise<ClickRow>;
  resolve(code: string): Promise<ClickRow | null>;   // increments clicks
  peek(code: string): Promise<ClickRow | null>;
  list(opts?: { projectId?: number; chatId?: string; model?: string; limit?: number }): Promise<ClickRow[]>;
}

export function memoryClicks(): ClickStore & { _rows: ClickRow[] } {
  const rows: ClickRow[] = [];
  return {
    _rows: rows,
    async issue(r) {
      const row: ClickRow = { code: r.code || newCode(), model: r.model, projectId: r.projectId, chatId: r.chatId, targetUrl: r.targetUrl, clicks: 0, createdAt: new Date().toISOString() };
      rows.push(row);
      return { ...row };
    },
    async resolve(code) {
      const row = rows.find((x) => x.code === code);
      if (!row) return null;
      row.clicks += 1;
      return { ...row };
    },
    async peek(code) { const row = rows.find((x) => x.code === code); return row ? { ...row } : null; },
    async list(opts = {}) {
      return rows.filter((r) => (opts.projectId == null || r.projectId === opts.projectId) && (!opts.chatId || r.chatId === opts.chatId) && (!opts.model || r.model === opts.model))
        .slice(-(opts.limit || 100)).reverse();
    },
  };
}

let ready = false;
export function sqlClicks(db: Db = prismaDb): ClickStore {
  const tables = async () => {
    if (db === prismaDb && ready) return;
    await db.exec(`CREATE TABLE IF NOT EXISTS promo_clicks (code TEXT PRIMARY KEY, model TEXT NOT NULL DEFAULT 'coder', project_id BIGINT NOT NULL, chat_id TEXT NOT NULL DEFAULT '', target_url TEXT NOT NULL, clicks INT NOT NULL DEFAULT 0, created_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    if (db === prismaDb) ready = true;
  };
  const map = (r: any): ClickRow => ({ code: String(r.code), model: String(r.model || defaultModelId()), projectId: Number(r.project_id), chatId: String(r.chat_id || ""), targetUrl: String(r.target_url), clicks: Number(r.clicks || 0), createdAt: new Date(r.created_at).toISOString() });
  return {
    async issue(r) {
      await tables();
      let code = r.code || newCode();
      for (let i = 0; i < 5; i++) {
        try {
          const rows = await db.query<any>(`INSERT INTO promo_clicks (code, model, project_id, chat_id, target_url) VALUES ($1, $2, $3, $4, $5) RETURNING *`, code, r.model, r.projectId, r.chatId, r.targetUrl);
          return map(rows[0]);
        } catch {
          code = newCode();
        }
      }
      throw new Error("could not issue a tracking code");
    },
    async resolve(code) {
      await tables();
      const rows = await db.query<any>(`UPDATE promo_clicks SET clicks = clicks + 1 WHERE code = $1 RETURNING *`, code);
      return rows[0] ? map(rows[0]) : null;
    },
    async peek(code) {
      await tables();
      const rows = await db.query<any>(`SELECT * FROM promo_clicks WHERE code = $1`, code);
      return rows[0] ? map(rows[0]) : null;
    },
    async list(opts = {}) {
      await tables();
      const rows = await db.query<any>(`SELECT * FROM promo_clicks ORDER BY created_at DESC LIMIT $1`, opts.limit || 100);
      return rows.map(map).filter((r) => (opts.projectId == null || r.projectId === opts.projectId) && (!opts.chatId || r.chatId === opts.chatId) && (!opts.model || r.model === opts.model));
    },
  };
}

export const _resetClicks = (): void => { ready = false; };
