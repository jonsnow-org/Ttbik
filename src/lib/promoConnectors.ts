/**
 * Per-model promotion connectors (Nova = promo_*, Sham Pro = promo_sham_*). One never reads the other.
 *
 * Telegram group posts stay in promoSupervisor.ts: the bot itself writes in public groups where it is a
 * member (including when it is not an admin, if members may post) or an administrator. No userbot, MTProto,
 * Telethon, Pyrogram or TDLib, and never as the owner's personal account.
 *
 * External sites the owner links from the owner panel: YouTube, Facebook, X, Gmail, and any HTTPS webhook
 * (Postiz, Buffer, Make, n8n, or another site that accepts a post). Secrets are stored with encryptToken
 * (AES-256-GCM, CODER_TOKEN_KEY) and are never returned to the Mini App. A post that would go out in the
 * owner's name is a draft until the owner approves it (approval defaults to "draft"; "auto" is opt-in).
 */
import { randomUUID } from "crypto";
import { encryptToken, decryptToken, prismaDb, type Db } from "@/lib/coderAuth";
import { LIMITS, textHash, type PromoLog, type PromoModel, type Project } from "@/lib/promoSupervisor";
import { normWebhook } from "@/lib/promoOutlets";

export const PROMO_KINDS = ["youtube", "facebook", "x", "gmail", "webhook"] as const;
export type PromoKind = (typeof PROMO_KINDS)[number];
export const isPromoKind = (v: unknown): v is PromoKind => (PROMO_KINDS as readonly string[]).includes(String(v));
export type Approval = "draft" | "auto";
export const isApproval = (v: unknown): v is Approval => v === "draft" || v === "auto";

export type PromoConnector = {
  id: string;
  model: PromoModel;
  kind: PromoKind;
  name: string;
  enabled: boolean;
  approval: Approval;
  label: string;
  target: string;
  cadenceH: number;
  lastPostAt: string | null;
  nextAt: string | null;
  note: string;
  linked: boolean;
};

export type PromoDraft = {
  id: string;
  model: PromoModel;
  connectorId: string;
  kind: PromoKind;
  projectId: number | null;
  text: string;
  status: "pending" | "approved" | "rejected" | "sent" | "failed";
  note: string;
  createdAt: string;
  updatedAt: string;
};

export type PublicConnector = PromoConnector; // never includes the secret

export type ConnectorStore = {
  list(): Promise<PublicConnector[]>;
  get(id: string): Promise<PublicConnector | null>;
  put(c: PromoConnector, secret?: string): Promise<void>;
  remove(id: string): Promise<void>;
  secretOf(id: string): Promise<string>;
  listDrafts(status?: PromoDraft["status"]): Promise<PromoDraft[]>;
  getDraft(id: string): Promise<PromoDraft | null>;
  putDraft(d: PromoDraft): Promise<void>;
};

const pfxOf = (model: PromoModel) => (model === "sham_v2" ? "promo_sham" : "promo");

export function publicOf(c: Omit<PromoConnector, "linked"> & { linked?: boolean; tokenEnc?: string }): PublicConnector {
  const { tokenEnc: _t, ...rest } = c as PromoConnector & { tokenEnc?: string };
  void _t;
  return { ...rest, approval: isApproval(rest.approval) ? rest.approval : "draft", linked: Boolean(c.linked) };
}

export function normTarget(kind: PromoKind, raw: unknown): string {
  const s = String(raw ?? "").trim();
  if (kind === "webhook") return normWebhook(s);
  if (kind === "gmail") {
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(s)) throw new Error("gmail connector needs a destination email");
    return s.slice(0, 200);
  }
  return s.slice(0, 200);
}

export function newConnector(model: PromoModel, kind: PromoKind, name: string, target = ""): PromoConnector {
  if (!isPromoKind(kind)) throw new Error("unknown connector");
  return {
    id: randomUUID(), model, kind, name: String(name || kind).trim().slice(0, 80) || kind,
    enabled: false, approval: "draft", label: "", target: target ? normTarget(kind, target) : "",
    cadenceH: LIMITS.defCadenceH, lastPostAt: null, nextAt: null, note: "", linked: false,
  };
}

export function memoryConnectors(model: PromoModel = "coder"): ConnectorStore & { _secrets: Map<string, string> } {
  const rows = new Map<string, PublicConnector>();
  const secrets = new Map<string, string>();
  const drafts = new Map<string, PromoDraft>();
  return {
    _secrets: secrets,
    async list() { return [...rows.values()].map((c) => ({ ...c })); },
    async get(id) { const c = rows.get(id); return c ? { ...c } : null; },
    async put(c, secret) {
      const linked = Boolean((secret && String(secret).trim()) || secrets.get(c.id) || c.linked);
      if (secret && String(secret).trim()) secrets.set(c.id, String(secret).trim());
      rows.set(c.id, publicOf({ ...c, model, linked }));
    },
    async remove(id) { rows.delete(id); secrets.delete(id); },
    async secretOf(id) { return secrets.get(id) || ""; },
    async listDrafts(status) { return [...drafts.values()].filter((d) => !status || d.status === status).sort((a, b) => b.createdAt.localeCompare(a.createdAt)); },
    async getDraft(id) { const d = drafts.get(id); return d ? { ...d } : null; },
    async putDraft(d) { drafts.set(d.id, { ...d, model }); },
  };
}

const readyFor: Record<string, boolean> = {};
export function sqlConnectors(db: Db = prismaDb, model: PromoModel = "coder"): ConnectorStore {
  const pfx = pfxOf(model);
  const tables = async () => {
    if (db === prismaDb && readyFor[pfx]) return;
    await db.exec(`CREATE TABLE IF NOT EXISTS ${pfx}_connectors (id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, enabled BOOLEAN NOT NULL DEFAULT false, approval TEXT NOT NULL DEFAULT 'draft', label TEXT NOT NULL DEFAULT '', target TEXT NOT NULL DEFAULT '', token_enc TEXT NOT NULL DEFAULT '', cadence_h INTEGER NOT NULL DEFAULT 24, last_post_at TIMESTAMPTZ, next_at TIMESTAMPTZ, note TEXT NOT NULL DEFAULT '', updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    await db.exec(`CREATE TABLE IF NOT EXISTS ${pfx}_drafts (id TEXT PRIMARY KEY, connector_id TEXT NOT NULL, kind TEXT NOT NULL, project_id BIGINT, text TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    if (db === prismaDb) readyFor[pfx] = true;
  };
  const row = (r: any): PublicConnector => publicOf({
    id: String(r.id), model, kind: isPromoKind(r.kind) ? r.kind : "webhook", name: String(r.name || ""),
    enabled: Boolean(r.enabled), approval: isApproval(r.approval) ? r.approval : "draft",
    label: String(r.label || ""), target: String(r.target || ""), cadenceH: Number(r.cadence_h) || LIMITS.defCadenceH,
    lastPostAt: r.last_post_at ? new Date(r.last_post_at).toISOString() : null,
    nextAt: r.next_at ? new Date(r.next_at).toISOString() : null, note: String(r.note || ""),
    linked: Boolean(r.token_enc),
  });
  const drow = (r: any): PromoDraft => ({
    id: String(r.id), model, connectorId: String(r.connector_id), kind: isPromoKind(r.kind) ? r.kind : "webhook",
    projectId: r.project_id == null ? null : Number(r.project_id), text: String(r.text || ""),
    status: r.status, note: String(r.note || ""),
    createdAt: new Date(r.created_at).toISOString(), updatedAt: new Date(r.updated_at).toISOString(),
  });
  return {
    async list() { await tables(); return (await db.query<any>(`SELECT id, kind, name, enabled, approval, label, target, cadence_h, last_post_at, next_at, note, CASE WHEN token_enc = '' THEN '' ELSE 'x' END AS token_enc FROM ${pfx}_connectors ORDER BY updated_at DESC`)).map(row); },
    async get(id) { await tables(); const r = (await db.query<any>(`SELECT id, kind, name, enabled, approval, label, target, cadence_h, last_post_at, next_at, note, CASE WHEN token_enc = '' THEN '' ELSE 'x' END AS token_enc FROM ${pfx}_connectors WHERE id = $1`, id))[0]; return r ? row(r) : null; },
    async put(c, secret) {
      await tables();
      const enc = secret && String(secret).trim() ? encryptToken(String(secret).trim()) : "";
      await db.exec(
        `INSERT INTO ${pfx}_connectors (id, kind, name, enabled, approval, label, target, token_enc, cadence_h, last_post_at, next_at, note, updated_at)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,now())
         ON CONFLICT (id) DO UPDATE SET kind=EXCLUDED.kind, name=EXCLUDED.name, enabled=EXCLUDED.enabled, approval=EXCLUDED.approval, label=EXCLUDED.label, target=EXCLUDED.target,
         token_enc = CASE WHEN EXCLUDED.token_enc <> '' THEN EXCLUDED.token_enc ELSE ${pfx}_connectors.token_enc END,
         cadence_h=EXCLUDED.cadence_h, last_post_at=EXCLUDED.last_post_at, next_at=EXCLUDED.next_at, note=EXCLUDED.note, updated_at=now()`,
        c.id, c.kind, c.name, c.enabled, c.approval, c.label, c.target, enc, c.cadenceH, c.lastPostAt, c.nextAt, c.note,
      );
    },
    async remove(id) { await tables(); await db.exec(`DELETE FROM ${pfx}_drafts WHERE connector_id = $1`, id); await db.exec(`DELETE FROM ${pfx}_connectors WHERE id = $1`, id); },
    async secretOf(id) {
      await tables();
      const r = (await db.query<{ token_enc: string }>(`SELECT token_enc FROM ${pfx}_connectors WHERE id = $1`, id))[0];
      return r?.token_enc ? (decryptToken(r.token_enc) || "") : "";
    },
    async listDrafts(status) {
      await tables();
      const rows = status
        ? await db.query<any>(`SELECT * FROM ${pfx}_drafts WHERE status = $1 ORDER BY created_at DESC`, status)
        : await db.query<any>(`SELECT * FROM ${pfx}_drafts ORDER BY created_at DESC`);
      return rows.map(drow);
    },
    async getDraft(id) { await tables(); const r = (await db.query<any>(`SELECT * FROM ${pfx}_drafts WHERE id = $1`, id))[0]; return r ? drow(r) : null; },
    async putDraft(d) {
      await tables();
      await db.exec(
        `INSERT INTO ${pfx}_drafts (id, connector_id, kind, project_id, text, status, note, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,now())
         ON CONFLICT (id) DO UPDATE SET text=EXCLUDED.text, status=EXCLUDED.status, note=EXCLUDED.note, updated_at=now()`,
        d.id, d.connectorId, d.kind, d.projectId, d.text, d.status, d.note,
      );
    },
  };
}

export type SendBody = { text: string; title: string; link: string; projectId: number; model: PromoModel; at: string };
export type SendFn = (c: PublicConnector, secret: string, body: SendBody) => Promise<void>;

export const defaultSend: SendFn = async (c, secret, body) => {
  if (c.kind === "webhook") {
    const { defaultPost } = await import("@/lib/promoOutlets");
    await defaultPost(c.target, body);
    return;
  }
  if (c.kind === "gmail") {
    const raw = [
      `To: ${c.target}`,
      "Subject: " + (body.title || "update").replace(/[\r\n]+/g, " ").slice(0, 140),
      "Content-Type: text/plain; charset=UTF-8",
      "",
      body.text,
    ].join("\r\n");
    const encoded = Buffer.from(raw).toString("base64url");
    const token = gmailAccess(secret);
    const r = await fetch("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "content-type": "application/json" },
      body: JSON.stringify({ raw: encoded }),
    });
    if (!r.ok) throw new Error(`gmail ${r.status}`);
    return;
  }
  if (c.kind === "x") {
    const r = await fetch("https://api.twitter.com/2/tweets", {
      method: "POST",
      headers: { Authorization: `Bearer ${secret}`, "content-type": "application/json" },
      body: JSON.stringify({ text: body.text.slice(0, 280) }),
    });
    if (!r.ok) throw new Error(`x ${r.status}`);
    return;
  }
  if (c.kind === "facebook") {
    if (!c.target) throw new Error("facebook connector needs a page id");
    const r = await fetch(`https://graph.facebook.com/v19.0/${encodeURIComponent(c.target)}/feed`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ message: body.text, access_token: secret, link: body.link }),
    });
    if (!r.ok) throw new Error(`facebook ${r.status}`);
    return;
  }
  if (c.kind === "youtube") throw new Error("YouTube has no public text-post API; keep the draft or attach an HTTPS webhook");
  throw new Error("unknown connector");
};

function gmailAccess(secret: string): string {
  const s = String(secret || "").trim();
  if (s.startsWith("{")) {
    try { const o = JSON.parse(s) as { access?: string }; if (o.access) return o.access; } catch { /* raw token */ }
  }
  return s;
}

export function dueConnectors(list: PublicConnector[], logs: PromoLog[], now: Date): PublicConnector[] {
  const dayAgo = now.getTime() - 86400_000;
  const sent = logs.filter((l) => l.status === "sent");
  return list
    .filter((c) => c.enabled && c.linked && (!c.nextAt || Date.parse(c.nextAt) <= now.getTime()))
    .filter((c) => sent.filter((l) => l.chatId === `conn:${c.id}` && Date.parse(l.at) > dayAgo).length < 1)
    .sort((a, b) => Date.parse(a.nextAt || "0") - Date.parse(b.nextAt || "0"));
}

export function newDraft(model: PromoModel, c: PublicConnector, project: Project, text: string, now = new Date()): PromoDraft {
  const at = now.toISOString();
  return { id: randomUUID(), model, connectorId: c.id, kind: c.kind, projectId: project.id, text, status: "pending", note: c.name, createdAt: at, updatedAt: at };
}

export async function enqueueDraft(store: ConnectorStore, d: PromoDraft, log: (r: Omit<PromoLog, "at">) => Promise<void>): Promise<void> {
  await store.putDraft(d);
  await log({ chatId: `conn:${d.connectorId}`, projectId: d.projectId, status: "info", text: d.text, note: `draft pending approval · ${d.note}`, composer: "", hash: textHash(d.text) });
}

export async function applyConnector(opts: {
  connector: PublicConnector; project: Project; text: string; composer: string; now: Date;
  store: ConnectorStore; log: (r: Omit<PromoLog, "at">) => Promise<void>;
  random?: () => number; model: PromoModel; send?: SendFn;
}): Promise<"sent" | "draft" | "failed"> {
  const c = opts.connector;
  if (!c.enabled) return "failed";
  if (c.approval !== "auto") {
    await enqueueDraft(opts.store, newDraft(opts.model, c, opts.project, opts.text, opts.now), opts.log);
    return "draft";
  }
  return deliver(opts);
}

export async function approveDraft(opts: {
  draftId: string; store: ConnectorStore; now?: Date; send?: SendFn;
  log: (r: Omit<PromoLog, "at">) => Promise<void>; random?: () => number; model: PromoModel;
  project?: Project;
}): Promise<{ result: "sent" | "failed" | "skipped"; note: string }> {
  const d = await opts.store.getDraft(opts.draftId);
  if (!d || d.status !== "pending") return { result: "skipped", note: "no pending draft" };
  const c = await opts.store.get(d.connectorId);
  if (!c) { await opts.store.putDraft({ ...d, status: "failed", note: "connector gone", updatedAt: new Date().toISOString() }); return { result: "failed", note: "connector gone" }; }
  const project = opts.project || { id: d.projectId || 0, title: "", link: "", pitch: "", enabled: true };
  const r = await deliver({ connector: c, project, text: d.text, composer: "approved", now: opts.now || new Date(), store: opts.store, log: opts.log, random: opts.random, model: opts.model, send: opts.send });
  await opts.store.putDraft({ ...d, status: r === "sent" ? "sent" : "failed", note: r === "sent" ? "approved and sent" : "send failed", updatedAt: new Date().toISOString() });
  return { result: r === "sent" ? "sent" : "failed", note: r };
}

export async function rejectDraft(store: ConnectorStore, draftId: string): Promise<void> {
  const d = await store.getDraft(draftId);
  if (!d || d.status !== "pending") throw new Error("no pending draft");
  await store.putDraft({ ...d, status: "rejected", note: "rejected by owner", updatedAt: new Date().toISOString() });
}

async function deliver(opts: {
  connector: PublicConnector; project: Project; text: string; composer: string; now: Date;
  store: ConnectorStore; log: (r: Omit<PromoLog, "at">) => Promise<void>;
  random?: () => number; model: PromoModel; send?: SendFn;
}): Promise<"sent" | "failed"> {
  const c = opts.connector;
  const secret = await opts.store.secretOf(c.id);
  const chatId = `conn:${c.id}`;
  const body: SendBody = { text: opts.text, title: opts.project.title, link: opts.project.link, projectId: opts.project.id, model: opts.model, at: opts.now.toISOString() };
  try {
    await (opts.send || defaultSend)(c, secret, body);
    const next = new Date(opts.now.getTime() + c.cadenceH * 3600_000 * (1 + LIMITS.jitter * (opts.random || Math.random)()));
    await opts.store.put({ ...c, lastPostAt: opts.now.toISOString(), nextAt: next.toISOString(), note: "", linked: true });
    await opts.log({ chatId, projectId: opts.project.id, status: "sent", text: opts.text, note: `${c.kind} · ${c.name} · ${opts.project.title}`, composer: opts.composer, hash: textHash(opts.text) });
    return "sent";
  } catch (e) {
    const msg = String((e as Error)?.message || e).slice(0, 200);
    await opts.store.put({ ...c, note: msg, nextAt: new Date(opts.now.getTime() + 3600_000).toISOString(), linked: c.linked });
    await opts.log({ chatId, projectId: opts.project.id, status: "fail", text: opts.text, note: msg, composer: opts.composer, hash: textHash(opts.text) });
    return "failed";
  }
}

export const _resetPromoConnectors = (): void => { for (const k of Object.keys(readyFor)) delete readyFor[k]; };
