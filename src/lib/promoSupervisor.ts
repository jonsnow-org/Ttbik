/**
 * Promotion supervisor (owner only, panel switch `tg_promo`: off | owner, default off).
 *
 * The owner registers OUR projects (bots, store, jobs board…) with their links, and the bot posts short, varied promo messages for them
 * into Telegram groups where THE BOT ITSELF is a member. Plain facts this design is built on:
 *  - Telegram Business (Secretary Mode) only reaches the linked account's PRIVATE chats (`business_message`). It gives no way to post in
 *    groups as the user, so a group post here is always sent by the bot (@NovaAI_sy_bot), never by the owner's personal account.
 *  - No userbot / MTProto / client-library session is ever used. The Bot API can only post where the bot is a member and allowed to write.
 *  - A group becomes a target only when the bot is added to it (`my_chat_member`); it starts DISABLED with links NOT allowed. The owner
 *    confirms per group that the group's rules allow links, and sets the cadence. A group whose description forbids links is blocked.
 *  - Anti-spam: one post per tick, a global gap between any two posts, a daily cap, per-group cadence (min 6 h) with jitter, a per-group
 *    daily limit, quiet hours (Europe/Istanbul), no project repeated in the same group within 7 days, never the same text twice in a group.
 *    Telegram's 429 `retry_after` pauses everything; a kick / lost right disables the group and tells the owner.
 *  - Local-first: the text is written by our own Nova Studio (no external API); if it does not answer or its text fails the checks, a
 *    built-in template is used. The log records which one wrote each post.
 */
import { defaultModelId } from "@/lib/defaultModel";
import { createHash } from "crypto";
import { prismaDb, ownerIds, tierFor, type Db } from "@/lib/coderAuth";

export type Project = { id: number; title: string; link: string; pitch: string; enabled: boolean };
export type PromoModel = "coder" | "sham_v2";
export type MemberStatus = "member" | "administrator" | "restricted" | "left" | "kicked" | "unknown";
export type Target = {
  chatId: string; botId: string; title: string; username: string; type: string; status: MemberStatus; addedBy: string;
  allowLinks: boolean; enabled: boolean; cadenceH: number; maxPerDay: number; quietFrom: number; quietTo: number;
  lastPostAt: string | null; nextAt: string | null; note: string;
  /** the group's own description (for the strategist; refreshed by verifyTarget) */
  about?: string;
  /** pinned message text (rules often live here); refreshed by verifyTarget */
  pinnedRules?: string;
  /** how many of our promo posts were deleted in this group (7-day window, updated by checkDeletions) */
  deletions?: number;
};
export type LogStatus = "sent" | "skip" | "fail" | "info";
export type PromoLog = { at: string; chatId: string; projectId: number | null; status: LogStatus; text: string; note: string; composer: string; hash: string; messageId?: number };

export const LIMITS = {
  minCadenceH: 6, maxCadenceH: 168, defCadenceH: 24,
  maxPerDayCap: 3, defMaxPerDay: 1,
  globalGapMin: 15,            // minutes between any two posts, all groups together
  globalDailyCap: 20,          // posts per 24 h, all groups together
  dedupDays: 7,                // the same project is not posted twice in one group within this window
  dedupDaysSham: 14,           // Sham Pro repeats a project in one group only after this many days (owner 2026-12-23: long intervals)
  jitter: 0.25,                // next post = cadence × (1 + random 0..25 %)
  defQuietFrom: 23, defQuietTo: 9,
  maxText: 700,
  postNowGapMin: 2,        // even an owner "post now" waits this long after the last post (Telegram flood)
  deleteWindowH: 48,       // only messages this recent can be checked for deletion via the Bot API
  deletePauseAt: 3,        // this many deleted posts in 7 days pauses the group
};
/** How long one project is kept out of one group: Sham Pro waits longer than Nova did. */
export const dedupFor = (model: string): number => (model === "sham_v2" ? LIMITS.dedupDaysSham : LIMITS.dedupDays);
export const TZ = "Europe/Istanbul";

// ---------------------------------------------------------------- validation
export function normLink(raw: unknown): string {
  let s = String(raw ?? "").trim();
  if (/^@[A-Za-z][A-Za-z0-9_]{3,31}$/.test(s)) s = `https://t.me/${s.slice(1)}`;
  if (/^t\.me\//i.test(s)) s = `https://${s}`;
  let u: URL;
  try { u = new URL(s); } catch { throw new Error("bad link"); }
  if (u.protocol !== "https:") throw new Error("link must be https");
  if (s.length > 300) throw new Error("link too long");
  return u.toString().replace(/\/$/, "");
}
const clampInt = (v: unknown, lo: number, hi: number, def: number): number => {
  const n = Math.round(Number(v));
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : def;
};
export function normProject(p: any): Omit<Project, "id"> {
  const title = String(p?.title ?? "").replace(/\s+/g, " ").trim().slice(0, 80);
  if (!title) throw new Error("title required");
  return { title, link: normLink(p?.link), pitch: String(p?.pitch ?? "").trim().slice(0, 500), enabled: p?.enabled !== false };
}
/** Only the owner-editable fields of a target, clamped to the safe ranges. */
export function normTargetSettings(t: any): Partial<Pick<Target, "allowLinks" | "enabled" | "cadenceH" | "maxPerDay" | "quietFrom" | "quietTo">> {
  const out: any = {};
  if (t?.allowLinks !== undefined) out.allowLinks = Boolean(t.allowLinks);
  if (t?.enabled !== undefined) out.enabled = Boolean(t.enabled);
  if (t?.cadenceH !== undefined) out.cadenceH = clampInt(t.cadenceH, LIMITS.minCadenceH, LIMITS.maxCadenceH, LIMITS.defCadenceH);
  if (t?.maxPerDay !== undefined) out.maxPerDay = clampInt(t.maxPerDay, 1, LIMITS.maxPerDayCap, LIMITS.defMaxPerDay);
  if (t?.quietFrom !== undefined) out.quietFrom = clampInt(t.quietFrom, 0, 23, LIMITS.defQuietFrom);
  if (t?.quietTo !== undefined) out.quietTo = clampInt(t.quietTo, 0, 23, LIMITS.defQuietTo);
  return out;
}

/** The retired name «NOVA AI» taken out of a saved text, with the separator or brackets it leaves behind. Text without it is returned as it is. */
export function dropRetiredName(text: string): string {
  const NAME = /nova[\s_-]*ai(?![a-z0-9_])|نوفا(?:\s+للذكاء(?:\s+الاصطناعي)?)?/i;
  const s = String(text ?? "");
  if (!NAME.test(s)) return s;
  const n = NAME.source;
  return s
    .replace(new RegExp(`\\s*[(（\\[«"]\\s*(?:${n})\\s*[)）\\]»"]`, "gi"), "")
    .replace(new RegExp(`(?<![a-z0-9_@/.])(?:${n})\\s*[:：\\-—–|·،,+&/]*\\s*`, "gi"), "")
    .replace(/\s*[:：\-—–|·،,+&/]+\s*$/, "")
    .replace(/[ \t]{2,}/g, " ")
    .trim();
}

/** Phrases in a group's description that mean "no links / no ads". Such a group is never posted to. */
const NO_LINKS = [
  /no\s+(links?|ads|advertis\w*|promo\w*|spam)/i, /links?\s+(are\s+)?(not\s+allowed|forbidden|prohibited)/i,
  /ممنوع\s*(نشر\s*)?(ال)?(روابط|رابط|إعلان|اعلان|إعلانات|اعلانات|ترويج|تسويق)/, /(يمنع|يُمنع|منع)\s*(نشر\s*)?(ال)?(روابط|رابط|إعلان|اعلان|إعلانات|اعلانات|ترويج|تسويق)/,
  /(لا|بدون)\s*(روابط|إعلانات|اعلانات|ترويج)/,
];
export const forbidsLinks = (description: string): boolean => NO_LINKS.some((r) => r.test(String(description || "")));
/** A group whose own rules say in so many words that ads, promotion or links are welcome (a promo/ads group). Only such words count: a group
 *  that merely lets members write is not one (owner 2026-12-19: post where posting is allowed, without spamming groups that did not ask for it). */
const ALLOWS_PROMO = [
  /(ads?|advertis\w*|promo\w*|links?|marketing)\s+(are\s+)?(allowed|welcome|permitted|ok)/i, /(free|open)\s+(ads?|advertising|promotion)/i, /(post|share)\s+your\s+(links?|ads?|channels?|groups?|bots?)/i,
  /(مسموح|يسمح|يُسمح)\s*(ب)?\s*(نشر\s*)?(ال)?(روابط|رابط|إعلان|اعلان|إعلانات|اعلانات|ترويج|تسويق)/, /(انشر|نشر)\s*(روابط|رابط)\s*(قناتك|قنواتك|مجموعتك|بوتك|بوتاتك)/,
  /(مجموعة|كروب|قروب|جروب)\s*(لل)?(إعلانات|اعلانات|ترويج|تسويق|نشر\s*الروابط|تبادل\s*(ال)?(دعم|روابط))/, /(إعلانات|اعلانات|ترويج)\s*(مجاني[ةه]?|مجانا|مجانًا)/,
];
export const allowsPromo = (rules: string): boolean => !forbidsLinks(rules) && ALLOWS_PROMO.some((r) => r.test(String(rules || "")));

export function hourIn(now: Date, tz = TZ): number {
  const h = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", hourCycle: "h23" }).format(now);
  return Number(h) % 24;
}
export function inQuiet(now: Date, from: number, to: number): boolean {
  if (from === to) return false;
  const h = hourIn(now);
  return from < to ? h >= from && h < to : h >= from || h < to;
}
export const textHash = (t: string): string => createHash("sha1").update(String(t).replace(/\s+/g, " ").trim().toLowerCase()).digest("hex").slice(0, 16);

/** Owner instructions for this model's supervisor (tone, content, limits). Stored per model via store.setState("instructions"). */
export const INSTRUCTIONS_MAX = 2000;
export function normInstructions(raw: unknown): string {
  return String(raw ?? "").replace(/\s+$/g, "").slice(0, INSTRUCTIONS_MAX);
}

// ---------------------------------------------------------------- storage (interface + SQL; tests use the in-memory one)
export interface Store {
  projects(): Promise<Project[]>;
  addProject(p: Omit<Project, "id">): Promise<Project>;
  updateProject(id: number, p: Partial<Omit<Project, "id">>): Promise<void>;
  deleteProject(id: number): Promise<void>;
  targets(): Promise<Target[]>;
  target(chatId: string): Promise<Target | null>;
  putTarget(t: Target): Promise<void>;
  deleteTarget(chatId: string): Promise<void>;
  log(row: Omit<PromoLog, "at"> & { at?: string }): Promise<void>;
  logs(limit: number, chatId?: string): Promise<PromoLog[]>;
  getState(key: string): Promise<string>;
  setState(key: string, value: string): Promise<void>;
  /** One tick at a time across servers (the GitHub scheduler and the Oracle sweeper can call in the same minute). */
  claimTick(nowMs: number, holdMs: number): Promise<boolean>;
}

export function memoryStore(): Store & { _logs: PromoLog[] } {
  const P = new Map<number, Project>(); const T = new Map<string, Target>(); const S = new Map<string, string>(); const L: PromoLog[] = [];
  let seq = 0;
  return {
    _logs: L,
    async projects() { return [...P.values()].map((p) => ({ ...p })); },
    async addProject(p) { const r = { id: ++seq, ...p }; P.set(r.id, r); return { ...r }; },
    async updateProject(id, p) { const o = P.get(id); if (o) P.set(id, { ...o, ...p }); },
    async deleteProject(id) { P.delete(id); },
    async targets() { return [...T.values()].map((t) => ({ ...t })); },
    async target(id) { const t = T.get(id); return t ? { ...t } : null; },
    async putTarget(t) { T.set(t.chatId, { ...t }); },
    async deleteTarget(id) { T.delete(id); },
    async log(r) { L.push({ at: r.at || new Date().toISOString(), chatId: r.chatId, projectId: r.projectId, status: r.status, text: r.text, note: r.note, composer: r.composer, hash: r.hash, messageId: r.messageId || 0 }); },
    async logs(limit, chatId) { return L.filter((r) => !chatId || r.chatId === chatId).slice().sort((a, b) => b.at.localeCompare(a.at)).slice(0, limit); },
    async getState(k) { return S.get(k) || ""; },
    async setState(k, v) { S.set(k, v); },
    async claimTick(nowMs, holdMs) { const l = Number(S.get("lock") || 0); if (l > nowMs - holdMs && l <= nowMs) return false; S.set("lock", String(nowMs)); return true; },
  };
}

const readyFor: Record<string, boolean> = {};
export function sqlStore(db: Db = prismaDb, model: PromoModel = "coder"): Store {
  const pfx = model === "sham_v2" ? "promo_sham" : "promo";
  const flag = model === "sham_v2" ? "promo_sham" : "promo";
  const tables = async () => {
    if (db === prismaDb && readyFor[pfx]) return;
    await db.exec(`CREATE TABLE IF NOT EXISTS ${pfx}_projects (id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, link TEXT NOT NULL, pitch TEXT NOT NULL DEFAULT '', enabled BOOLEAN NOT NULL DEFAULT true, created_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    await db.exec(`CREATE TABLE IF NOT EXISTS ${pfx}_targets (chat_id TEXT PRIMARY KEY, data JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    await db.exec(`CREATE TABLE IF NOT EXISTS ${pfx}_log (id BIGSERIAL PRIMARY KEY, at TIMESTAMPTZ NOT NULL DEFAULT now(), chat_id TEXT NOT NULL, project_id BIGINT, status TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', composer TEXT NOT NULL DEFAULT '', hash TEXT NOT NULL DEFAULT '', message_id BIGINT NOT NULL DEFAULT 0)`);
    await db.exec(`ALTER TABLE ${pfx}_log ADD COLUMN IF NOT EXISTS message_id BIGINT NOT NULL DEFAULT 0`);
    await db.exec(`CREATE INDEX IF NOT EXISTS ${pfx}_log_chat ON ${pfx}_log (chat_id, at DESC)`);
    await db.exec(`CREATE TABLE IF NOT EXISTS coder_flags (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    if (db === prismaDb) readyFor[pfx] = true;
  };
  const proj = (r: any): Project => ({ id: Number(r.id), title: String(r.title), link: String(r.link), pitch: String(r.pitch || ""), enabled: Boolean(r.enabled) });
  const tgt = (r: any): Target => ({ ...(typeof r.data === "string" ? JSON.parse(r.data) : r.data), chatId: String(r.chat_id) });
  return {
    async projects() { await tables(); return (await db.query<any>(`SELECT * FROM ${pfx}_projects ORDER BY id`)).map(proj); },
    async addProject(p) { await tables(); const r = await db.query<any>(`INSERT INTO ${pfx}_projects (title, link, pitch, enabled) VALUES ($1, $2, $3, $4) RETURNING *`, p.title, p.link, p.pitch, p.enabled); return proj(r[0]); },
    async updateProject(id, p) {
      await tables();
      const cur = (await db.query<any>(`SELECT * FROM ${pfx}_projects WHERE id = $1`, id))[0];
      if (!cur) throw new Error("no such project");
      const n = { ...proj(cur), ...p };
      await db.exec(`UPDATE ${pfx}_projects SET title = $1, link = $2, pitch = $3, enabled = $4 WHERE id = $5`, n.title, n.link, n.pitch, n.enabled, id);
    },
    async deleteProject(id) { await tables(); await db.exec(`DELETE FROM ${pfx}_projects WHERE id = $1`, id); },
    async targets() { await tables(); return (await db.query<any>(`SELECT chat_id, data FROM ${pfx}_targets ORDER BY updated_at DESC`)).map(tgt); },
    async target(id) { await tables(); const r = await db.query<any>(`SELECT chat_id, data FROM ${pfx}_targets WHERE chat_id = $1`, id); return r[0] ? tgt(r[0]) : null; },
    async putTarget(t) { await tables(); await db.exec(`INSERT INTO ${pfx}_targets (chat_id, data, updated_at) VALUES ($1, $2::jsonb, now()) ON CONFLICT (chat_id) DO UPDATE SET data = EXCLUDED.data, updated_at = now()`, t.chatId, JSON.stringify(t)); },
    async deleteTarget(id) { await tables(); await db.exec(`DELETE FROM ${pfx}_targets WHERE chat_id = $1`, id); },
    async log(r) {
      await tables();
      await db.exec(`INSERT INTO ${pfx}_log (chat_id, project_id, status, text, note, composer, hash, message_id) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)`,
        r.chatId, r.projectId, r.status, String(r.text || "").slice(0, 2000), String(r.note || "").slice(0, 300), r.composer, r.hash, r.messageId || 0);
    },
    async logs(limit, chatId) {
      await tables();
      const rows = chatId
        ? await db.query<any>(`SELECT * FROM ${pfx}_log WHERE chat_id = $1 ORDER BY at DESC, id DESC LIMIT $2`, chatId, limit)
        : await db.query<any>(`SELECT * FROM ${pfx}_log ORDER BY at DESC, id DESC LIMIT $1`, limit);
      return rows.map((r) => ({ at: new Date(r.at).toISOString(), chatId: String(r.chat_id), projectId: r.project_id == null ? null : Number(r.project_id), status: r.status, text: String(r.text || ""), note: String(r.note || ""), composer: String(r.composer || ""), hash: String(r.hash || ""), messageId: Number(r.message_id || 0) }));
    },
    async getState(k) { await tables(); const r = await db.query<{ value: string }>(`SELECT value FROM coder_flags WHERE key = $1`, `${flag}:${k}`); return r[0]?.value || ""; },
    async setState(k, v) { await tables(); await db.exec(`INSERT INTO coder_flags (key, value, updated_at) VALUES ($1, $2, now()) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()`, `${flag}:${k}`, v); },
    async claimTick(nowMs, holdMs) {
      await tables();
      const r = await db.query<{ key: string }>(
        `INSERT INTO coder_flags (key, value, updated_at) VALUES ('${flag}:lock', $1, now()) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
         WHERE coder_flags.value ~ '^[0-9]+$' AND (coder_flags.value::bigint < $2 OR coder_flags.value::bigint > $3) RETURNING key`,
        String(nowMs), nowMs - holdMs, nowMs,
      );
      return r.length > 0;
    },
  };
}

// ---------------------------------------------------------------- targets: the bot is added to / removed from a group
export const newTarget = (chatId: string, botId: string): Target => ({
  chatId, botId, title: "", username: "", type: "", status: "unknown", addedBy: "", allowLinks: false, enabled: false,
  cadenceH: LIMITS.defCadenceH, maxPerDay: LIMITS.defMaxPerDay, quietFrom: LIMITS.defQuietFrom, quietTo: LIMITS.defQuietTo, lastPostAt: null, nextAt: null, note: "",
});
const statusOf = (s: unknown): MemberStatus => (["member", "administrator", "restricted", "left", "kicked"].includes(String(s)) ? (String(s) as MemberStatus) : s === "creator" ? "administrator" : "unknown");
const canWrite = (s: MemberStatus): boolean => s === "member" || s === "administrator" || s === "restricted";

type RawApi = { raw: Record<string, (p?: Record<string, unknown>) => Promise<unknown>> };

/**
 * `my_chat_member` for a group / supergroup / channel. Joining registers the group (disabled, links not allowed); leaving or being removed
 * disables it. The owner is told only when HE added or removed the bot (anyone else adding it never reaches his chat). Never throws.
 */
export async function handleMyChatMember(api: RawApi, upd: any, botId: string, store?: Store): Promise<"registered" | "updated" | "ignored"> {
  if (!store) {
    // Sham Pro's supervisor is the one that may start a new group by itself (Nova is paused); Nova's keeps the old opt-in.
    const b = await handleMyChatMemberOn(api, upd, botId, sqlStore(prismaDb, "sham_v2"), true, true);
    await handleMyChatMemberOn(api, upd, botId, sqlStore(prismaDb, "coder"), false, false);
    return b;
  }
  return handleMyChatMemberOn(api, upd, botId, store, true, true);
}
async function handleMyChatMemberOn(api: RawApi, upd: any, botId: string, store: Store, notify: boolean, autoEnable: boolean): Promise<"registered" | "updated" | "ignored"> {
  try {
    const chat = upd?.chat;
    const type = String(chat?.type || "");
    if (!chat || !["group", "supergroup", "channel"].includes(type)) return "ignored";
    // A channel's direct-messages chat (Bot API 9.2, `is_direct_messages`) is a supergroup the bot joins with the channel, but a plain post
    // there is always refused («channel direct messages»: 157 failed posts, 2026-12-07). It is never a promo target.
    if (chat.is_direct_messages === true) return "ignored";
    const chatId = String(chat.id);
    const status = statusOf(upd?.new_chat_member?.status);
    const by = String(upd?.from?.id ?? "");
    const old = await store.target(chatId);
    const t = old || newTarget(chatId, botId);
    t.botId = botId; t.title = String(chat.title || t.title || "").slice(0, 120); t.username = String(chat.username || t.username || ""); t.type = type; t.status = status;
    if (!old) t.addedBy = by;
    if (!canWrite(status)) { t.enabled = false; t.note = status === "kicked" ? "the bot was removed from the group" : "the bot left the group"; }
    else if (upd?.new_chat_member?.status === "restricted" && upd?.new_chat_member?.can_send_messages === false) { t.enabled = false; t.note = "the bot may not send messages here"; }
    else if (!old) {
      // Owner 2026-12-19: the supervisor works on its own. A group or channel the OWNER added the bot to is the owner's choice: it starts
      // enabled. A group someone else added it to starts enabled only when its own rules say that ads or links are welcome. Either way
      // verifyTarget re-reads the rules before every post and switches the group off if they forbid links; the owner can turn any group off.
      const byOwner = Boolean(by) && tierFor(by) === "owner";
      let rules = "";
      if (autoEnable && !byOwner) {
        const c = (await api.raw.getChat({ chat_id: Number(chatId) || chatId }).catch(() => null)) as any;
        rules = `${String(c?.description || "")}\n${String(c?.pinned_message?.text || c?.pinned_message?.caption || "")}`;
      }
      if (autoEnable && (byOwner || allowsPromo(rules))) { t.enabled = true; t.allowLinks = true; t.note = byOwner ? "added by the owner: enabled" : "the group's rules welcome ads/links: enabled"; }
      else t.note = "new: confirm that the group's rules allow links, then enable";
    }
    await store.putTarget(t);
    await store.log({ chatId, projectId: null, status: "info", text: "", note: `bot status: ${status} (by ${by || "?"})`, composer: "", hash: "" });
    if (notify && by && tierFor(by) === "owner") {
      const name = t.title || chatId;
      const text = canWrite(status)
        ? t.enabled ? `📣 أُضيف البوت إلى «${name}»، وبدأ مشرف الترويج يختار له ما يناسبه وينشر فيه بهدوء (منشور واحد في اليوم على الأكثر). يمكنك إيقافه من لوحة المالك ← الترويج.`
          : `📣 أُضيف البوت إلى «${name}». سُجِّلت مجموعة ترويج مُعطّلة.\nافتح التطبيق المصغّر ← لوحة المالك ← الترويج، وأكّد أن قوانين المجموعة تسمح بالروابط ثم فعّلها.`
        : `📣 خرج البوت من «${name}»؛ أُوقف النشر فيها.`;
      await api.raw.sendMessage({ chat_id: Number(by), text }).catch(() => null);
    }
    return old ? "updated" : "registered";
  } catch { return "ignored"; }
}

/** Ask Telegram whether the bot can still write in this group, and refresh title / description rules. */
export async function verifyTarget(api: RawApi, t: Target, botUserId: number): Promise<{ ok: boolean; note: string; t: Target }> {
  const n = { ...t };
  try {
    const chat = (await api.raw.getChat({ chat_id: Number(t.chatId) || t.chatId })) as any;
    n.title = String(chat?.title || n.title || "").slice(0, 120); n.username = String(chat?.username || n.username || ""); n.type = String(chat?.type || n.type);
    if (chat?.is_direct_messages === true) { n.enabled = false; n.allowLinks = false; n.note = "a channel's direct-messages chat: posts are refused there"; return { ok: false, note: n.note, t: n }; }
    n.about = String(chat?.description || n.about || "").slice(0, 400);
    n.pinnedRules = String(chat?.pinned_message?.text || chat?.pinned_message?.caption || n.pinnedRules || "").slice(0, 800);
    const rules = `${n.about}\n${n.pinnedRules}`;
    if (forbidsLinks(rules)) { n.allowLinks = false; n.enabled = false; n.note = n.pinnedRules && forbidsLinks(n.pinnedRules) ? "the group's pinned rules forbid links/ads" : "the group's description forbids links/ads"; return { ok: false, note: n.note, t: n }; }
    const m = (await api.raw.getChatMember({ chat_id: Number(t.chatId) || t.chatId, user_id: botUserId })) as any;
    n.status = statusOf(m?.status);
    if (!canWrite(n.status)) { n.enabled = false; n.note = "the bot is not a member"; return { ok: false, note: n.note, t: n }; }
    if (n.status === "restricted" && m?.can_send_messages === false) { n.enabled = false; n.note = "the bot may not send messages here"; return { ok: false, note: n.note, t: n }; }
    if (n.status === "member" && chat?.permissions && chat.permissions.can_send_messages === false) { n.note = "members may not send messages here"; return { ok: false, note: n.note, t: n }; }
    if (n.type === "channel" && n.status !== "administrator") { n.enabled = false; n.note = "in a channel the bot must be an admin"; return { ok: false, note: n.note, t: n }; }
    return { ok: true, note: "", t: n };
  } catch (e) {
    const msg = String((e as Error)?.message || e);
    if (/kicked|not a member|chat not found|bot was blocked|have no rights|CHAT_WRITE_FORBIDDEN/i.test(msg)) { n.enabled = false; n.status = "left"; n.note = msg.slice(0, 200); }
    return { ok: false, note: msg.slice(0, 200), t: n };
  }
}

// ---------------------------------------------------------------- choosing what to post where
const sentRows = (logs: PromoLog[]) => logs.filter((l) => l.status === "sent");

export function dueTargets(targets: Target[], logs: PromoLog[], now: Date): Target[] {
  const dayAgo = now.getTime() - 86400_000;
  return targets
    .filter((t) => t.enabled && t.allowLinks && canWrite(t.status))
    .filter((t) => !inQuiet(now, t.quietFrom, t.quietTo))
    .filter((t) => !t.nextAt || Date.parse(t.nextAt) <= now.getTime())
    .filter((t) => sentRows(logs).filter((l) => l.chatId === t.chatId && Date.parse(l.at) > dayAgo).length < t.maxPerDay)
    .sort((a, b) => (Date.parse(a.nextAt || "1970-01-01") - Date.parse(b.nextAt || "1970-01-01")));
}

/** Rotation: never a project posted to this group within the dedup window; the one this group saw least recently (never = first), then the least posted overall. */
export function pickProject(projects: Project[], chatId: string, logs: PromoLog[], now: Date, dedupDays: number = LIMITS.dedupDays): Project | null {
  const sent = sentRows(logs);
  const cut = now.getTime() - dedupDays * 86400_000;
  const lastIn = (p: Project) => Math.max(0, ...sent.filter((l) => l.chatId === chatId && l.projectId === p.id).map((l) => Date.parse(l.at)));
  const total = (p: Project) => sent.filter((l) => l.projectId === p.id).length;
  const ok = projects.filter((p) => p.enabled && lastIn(p) < cut);
  ok.sort((a, b) => lastIn(a) - lastIn(b) || total(a) - total(b) || a.id - b.id);
  return ok[0] || null;
}

// ---------------------------------------------------------------- composing
const OPENERS = [
  "🌟 هل جرّبت {t}؟", "💡 فكرة مفيدة لك: {t}", "🚀 تعرّف على {t}", "✨ نرشّح لكم {t}", "📌 لمن يبحث عن شيء مفيد: {t}", "🔥 جديد ومجاني للتجربة: {t}",
];
const CLOSERS = ["ابدأ من هنا:", "الرابط:", "جرّبه الآن:", "للدخول:", "رابط مباشر:", "اضغط للبدء:"];
const VIDEO_OPENERS = ["🎬 من قناتنا: {t}", "💡 معلومة في أقل من دقيقة: {t}", "📺 شاهد: {t}", "✨ جديد القناة: {t}"];
const VIDEO_BLURB = "فيديو قصير من قناتنا على يوتيوب. اشترك ليصلك الجديد.";
const isVideo = (p: Project) => p.title.startsWith("🎬");
/** A video's `pitch` is a brief for the model (who it suits, what to ask for), never words for the group: live 2026-12-29 the template posted it, «[FRESH]» and all. */
export const publicPitch = (p: Project): string => (isVideo(p) ? VIDEO_BLURB : p.pitch.replace(/\[FRESH\]\s*/g, "").trim());

/** A built-in template, picked so that the text was not used in this group before (`used` = hashes already posted there). */
export function templateText(p: Project, used: Set<string>, seed = 0): string {
  const openers = isVideo(p) ? VIDEO_OPENERS : OPENERS;
  const title = isVideo(p) ? p.title.replace(/^🎬\s*(فيديو جديد:\s*)?/, "") : p.title;
  for (let i = 0; i < OPENERS.length * CLOSERS.length; i++) {
    const k = (seed + i) % (OPENERS.length * CLOSERS.length);
    const o = openers[k % openers.length].replace("{t}", title).replace(/([؟?!])؟$/, "$1");
    const c = CLOSERS[Math.floor(k / OPENERS.length) % CLOSERS.length];
    const text = [o, publicPitch(p), `${c} ${p.link}`].filter(Boolean).join("\n\n");
    if (!used.has(textHash(text))) return text;
  }
  return "";
}

/** A model-written text is accepted only if it carries the project's link, no other link or @mention, and fits. */
export function acceptComposed(text: string | null | undefined, p: Project): string {
  let t = String(text || "").replace(/\[FRESH\]\s*/g, "").trim().replace(/^["'«»]+|["'«»]+$/g, "");
  if (!t) return "";
  if (!t.includes(p.link)) t = `${t}\n\n${p.link}`;
  const urls = t.match(/(https?:\/\/|t\.me\/)\S+/gi) || [];
  const norm = (u: string) => { const x = u.replace(/[).,!؟»"']+$/, ""); return /^t\.me\//i.test(x) ? `https://${x}` : x; };
  if (urls.some((u) => !norm(u).startsWith(p.link))) return "";
  const handle = (p.link.match(/t\.me\/([A-Za-z0-9_]+)/) || [])[1]?.toLowerCase();
  const mentions = (t.match(/@[A-Za-z0-9_]{4,}/g) || []).map((m) => m.slice(1).toLowerCase());
  if (mentions.some((m) => m !== handle)) return "";
  if (t.length > LIMITS.maxText) return "";
  return t;
}

/** Errors that will never succeed on a retry: the group is switched off (found live 2026-12-07: 157 retries on a «channel direct messages» chat, each one a failed post). */
export const PERMANENT_SEND_ERROR = /kicked|not enough rights|CHAT_WRITE_FORBIDDEN|chat not found|have no rights|channel direct messages|bot was blocked|user is deactivated|group chat was upgraded|bot is not a member|need administrator rights/i;

export type Compose = (p: Project, t: Target) => Promise<string | null>;
/** Our own Nova Studio writes the post (no external API). Returns null when it does not answer. */
export function novaComposeFor(instructions = ""): Compose {
  return async (p, t) => {
    const { coderChat } = await import("@/lib/openCoderStudio");
    const system = [
      "You write ONE short Telegram promo post in Arabic (3–5 lines). Friendly, honest, no exaggeration, no fake claims, no hashtags spam (max 2), at most 3 emojis. Include the given link exactly once and no other link or @mention. Output only the post.",
      instructions.trim() ? "Follow the owner's instructions below for tone, content and limits. Do not violate them." : "",
    ].filter(Boolean).join("\n");
    const user = `Project: ${p.title}\nWhat it does: ${p.pitch || "-"}\nLink: ${p.link}\nGroup: ${t.title || "a public Telegram group"}${instructions.trim() ? `\nOwner's instructions:\n${instructions.trim()}` : ""}\nWrite a fresh variation.`;
    const o = await coderChat([{ role: "system", content: system }, { role: "user", content: user }] as never, { tools: [], maxTokens: 260, think: false, temperature: 0.9, waitS: 15, timeoutMs: 35000, model: "coder", tag: "promo" }).catch(() => null);
    const text = String((o as any)?.reply?.type === "done" ? (o as any).reply.text || "" : "").trim();
    return text || null;
  };
}
export const novaCompose: Compose = novaComposeFor("");

export async function composeFor(p: Project, t: Target, logs: PromoLog[], compose: Compose | null, seed: number, writer: "nova" | "sham" = "nova"): Promise<{ text: string; composer: string; why?: string }> {
  const used = new Set(sentRows(logs).filter((l) => l.chatId === t.chatId).map((l) => l.hash));
  let why = "no composer";
  if (compose) {
    const raw = await compose(p, t).catch(() => null);
    const m = acceptComposed(raw, p);
    if (m && !used.has(textHash(m))) return { text: m, composer: writer };
    why = !raw ? "the model gave no text (no answer or timeout)" : !m ? "its text failed the checks (link / mention / length)" : "its text was already posted here";
  }
  return { text: templateText(p, used, seed), composer: "template", why };
}


/** A Telegram error that means the message is gone (as opposed to "too old to edit" or "no rights"). */
export const looksDeleted = (err: string): boolean => /message to (edit|forward|copy) not found|message can't be found|MESSAGE_ID_INVALID|message not found/i.test(String(err || ""));

/**
 * Re-check recent sent posts. The Bot API has no getMessage, so we try a no-op edit of the reply markup.
 * A "message to edit not found" means the group deleted our post. Three such deletions in 7 days pauses the group.
 * Messages older than 48 hours are not checked (edits are refused for other reasons). Never throws.
 */
export async function checkDeletions(api: RawApi, store: Store, now = new Date()): Promise<number> {
  const cut = now.getTime() - LIMITS.deleteWindowH * 3600_000;
  const week = now.getTime() - 7 * 86400_000;
  let found = 0;
  for (const l of sentRows(await store.logs(200))) {
    if (!l.messageId || Date.parse(l.at) < cut) continue;
    const key = `seen:${l.chatId}:${l.messageId}`;
    if (await store.getState(key)) continue;
    try {
      await api.raw.editMessageReplyMarkup({ chat_id: Number(l.chatId) || l.chatId, message_id: l.messageId, reply_markup: { inline_keyboard: [] } });
      await store.setState(key, "alive");
    } catch (e) {
      const msg = String((e as Error)?.message || e);
      if (!looksDeleted(msg)) { await store.setState(key, "alive"); continue; }
      await store.setState(key, "deleted");
      await store.log({ at: now.toISOString(), chatId: l.chatId, projectId: l.projectId, status: "info", text: "", note: `post ${l.messageId} was deleted in the group`, composer: "", hash: "", messageId: l.messageId });
      found += 1;
      const dels = (await store.logs(200, l.chatId)).filter((x) => /was deleted in the group/.test(x.note) && Date.parse(x.at) >= week).length;
      const t = await store.target(l.chatId);
      if (t) {
        const n = { ...t, deletions: dels };
        if (t.enabled && dels >= LIMITS.deletePauseAt) {
          n.enabled = false;
          n.note = "paused: several promo posts were deleted in this group";
          await notifyOwner(api, `⚠️ أُوقف الترويج في «${t.title || l.chatId}»: حُذف أكثر من منشور ترويج هناك.`);
        }
        await store.putTarget(n);
      }
    }
  }
  return found;
}

// ---------------------------------------------------------------- the tick
export type TickDeps = {
  store?: Store; now?: Date; on?: () => Promise<boolean>; compose?: Compose | null; random?: () => number;
  /** the model that decides what to promote where (default: Nova's strategist when `compose` is not overridden; null = off, the plain rotation) */
  strategist?: import("@/lib/promoStrategy").Strategist | null;
  apiFor?: (botId: string) => Promise<{ api: RawApi; botUserId: number } | null>;
  /** click tracking; omitted in tests (no wrapping); production tick (no store passed) uses our /p/<code> counter */
  clicks?: import("@/lib/promoTrack").ClickStore | null;
  /** which model's supervisor this is (default coder = Nova). Sham Pro uses sham_v2 with its own store, switch and composer. */
  model?: PromoModel;
  /** our YouTube channel's newest videos, put first in the strategist's portfolio (default: the public feed; tests that inject a strategist get none) */
  videos?: () => Promise<Project[]>;
};
export type TickResult = { result: "off" | "backoff" | "gap" | "cap" | "idle" | "sent" | "skipped" | "failed" | "draft"; chatId?: string; projectId?: number; note?: string };

const defaultVideos = async (): Promise<Project[]> => (await import("@/lib/channelVideos")).channelVideoProjects();

async function defaultOn(model: PromoModel = "coder"): Promise<boolean> {
  const F = await import("@/lib/tgFeatures");
  const aud = model === "sham_v2" ? await F.promoShamAudience() : await F.promoAudience();
  return aud !== "off";
}
async function defaultApiFor(botId: string): Promise<{ api: RawApi; botUserId: number } | null> {
  const { prisma } = await import("@/lib/prisma");
  const row = await prisma.bot.findUnique({ where: { id: botId } }).catch(() => null);
  if (!row?.isActive || row.template !== "NOVA_BOT") return null;
  const { Bot } = await import("grammy");
  return { api: new Bot(row.token).api as unknown as RawApi, botUserId: Number(String(row.token).split(":")[0]) };
}

/** One step of the supervisor: at most ONE post, after every check. Called every minute from the coder tick. Never throws. */
export async function runPromoTick(deps: TickDeps = {}): Promise<TickResult> {
  const model: PromoModel = deps.model || (defaultModelId() as PromoModel);
  const store = deps.store || sqlStore(prismaDb, model);
  const now = deps.now || new Date();
  const rnd = deps.random || Math.random;
  const log = (r: Omit<PromoLog, "at">) => store.log({ ...r, at: now.toISOString() });
  let checkedDel = false;
  try {
    if (!(await (deps.on || (() => defaultOn(model)))().catch(() => false))) return { result: "off" };
    if (!(await store.claimTick(now.getTime(), 50000))) return { result: "gap", note: "another tick is running" };
    // once a day the supervisor reads which projects the owner has (only with the real store: tests pass their own)
    if (!deps.store) await import("@/lib/promoDiscover").then((m) => m.discoverOwnBots(store, now)).catch((e) => console.warn("[promo] discovery failed:", String((e as Error)?.message || e).slice(0, 160)));
    const backoff = Number(await store.getState("backoff_until")) || 0;
    if (backoff > now.getTime()) return { result: "backoff" };
    const logs = await store.logs(1000);
    const sent = sentRows(logs);
    if (sent[0] && now.getTime() - Date.parse(sent[0].at) < LIMITS.globalGapMin * 60000) return { result: "gap" };
    if (sent.filter((l) => now.getTime() - Date.parse(l.at) < 86400_000).length >= LIMITS.globalDailyCap) return { result: "cap" };
    const registered = await store.projects();
    const instructions = normInstructions(await store.getState("instructions"));
    const S = await import("@/lib/promoStrategy");
    const strat = deps.strategist !== undefined ? deps.strategist : deps.compose === undefined ? (model === "sham_v2" ? S.shamStrategistFor(instructions) : S.novaStrategistFor(instructions)) : null;
    const videos = strat ? await (deps.videos || (deps.strategist !== undefined ? async () => [] : defaultVideos))().catch(() => []) : [];
    const portfolio = strat ? S.fullPortfolio([...videos, ...registered.filter((p) => p.enabled)]) : registered;
    const projects = portfolio;
    let clickRows: { projectId: number; chatId: string; clicks: number }[] | null = null; // read once per tick, only when the strategist runs
    for (const t of dueTargets(await store.targets(), logs, now)) {
      let p = strat ? (portfolio[0] || null) : pickProject(projects, t.chatId, logs, now, dedupFor(model));
      if (!p) continue;
      const a = await (deps.apiFor || defaultApiFor)(t.botId).catch(() => null);
      if (!a) continue;
      const v = await verifyTarget(a.api, t, a.botUserId);
      if (!v.ok) {
        await store.putTarget(v.t);
        await log({ chatId: t.chatId, projectId: strat ? null : p.id, status: "skip", text: "", note: v.note, composer: "", hash: "" });
        if (!v.t.enabled && t.enabled) await notifyOwner(a.api, `⚠️ أُوقف الترويج في «${v.t.title || t.chatId}»: ${v.note}`);
        return { result: "skipped", chatId: t.chatId, note: v.note };
      }
      let planned: { text: string; composer: string; why?: string } | null = null;
      if (strat) {
        const here = logs.filter((l) => l.chatId === t.chatId);
        if (clickRows === null) {
          const cs = deps.clicks !== undefined ? deps.clicks : (deps.store ? null : (await import("@/lib/promoTrack")).sqlClicks());
          clickRows = cs ? await cs.list({ model: deps.model || defaultModelId(), limit: 400 }).catch(() => []) : [];
        }
        const performance = S.performanceSummary(clickRows, t.chatId, portfolio);
        const plan = await strat({ portfolio, target: v.t, recent: here, performance }).catch(() => null);
        if (plan) {
          const chosen = plan.projectId === null ? null : portfolio.find((x) => x.id === plan.projectId) || null;
          const sentHere = sentRows(here).filter((l) => l.projectId === (chosen?.id ?? null) && now.getTime() - Date.parse(l.at) < dedupFor(model) * 86400_000);
          if (!chosen) {
            // no project fits this group: a good skip. The group is looked at again in a few hours.
            await store.putTarget({ ...v.t, nextAt: new Date(now.getTime() + 4 * 3600_000).toISOString() });
            await log({ chatId: t.chatId, projectId: null, status: "skip", text: "", note: `strategist: no fit${plan.reason ? ` — ${plan.reason}` : ""}`, composer: "strategist", hash: "" });
            continue;
          }
          if (sentHere.length) { await log({ chatId: t.chatId, projectId: chosen.id, status: "skip", text: "", note: "strategist chose a project already posted here within the window", composer: "strategist", hash: "" }); continue; }
          const accepted = acceptComposed(plan.text, chosen);
          const used = new Set(sentRows(here).map((l) => l.hash));
          if (accepted && !used.has(textHash(accepted))) { p = chosen; planned = { text: accepted, composer: "strategist" }; }
          else await log({ chatId: t.chatId, projectId: chosen.id, status: "skip", text: "", note: "strategist text failed the checks", composer: "strategist", hash: "" });
        }
        if (!planned) { p = pickProject(projects, t.chatId, logs, now, dedupFor(model)); if (!p) continue; }       // the model did not answer (or its post failed the checks): the plain rotation below
      }
      if (!checkedDel) { await checkDeletions(a.api, store, now).catch(() => 0); checkedDel = true; }
      const { text: rawText, composer, why } = planned || await composeFor(p, v.t, logs, deps.compose === undefined ? (model === "sham_v2" ? (await import("@/lib/promoStrategy")).shamComposeFor(instructions) : novaComposeFor(instructions)) : deps.compose, Math.floor(rnd() * 1000), model === "sham_v2" ? "sham" : "nova");
      if (!rawText) { await log({ chatId: t.chatId, projectId: p.id, status: "skip", text: "", note: "no fresh text left for this group", composer, hash: "" }); continue; }
      let text = rawText;
      const clicks = deps.clicks !== undefined ? deps.clicks : (deps.store ? null : (await import("@/lib/promoTrack")).sqlClicks());
      if (clicks) {
        const row = await clicks.issue({ model: deps.model || defaultModelId(), projectId: p.id, chatId: t.chatId, targetUrl: p.link }).catch(() => null);
        if (row) text = (await import("@/lib/promoTrack")).applyTrackedLink(text, p.link, (await import("@/lib/promoTrack")).trackUrl(row.code));
      }
      try {
        var sentRes: any = await a.api.raw.sendMessage({ chat_id: Number(t.chatId) || t.chatId, text, link_preview_options: { url: p.link, prefer_small_media: true } });
      } catch (e) {
        const msg = String((e as Error)?.message || e).slice(0, 200);
        const retry = Number((e as any)?.parameters?.retry_after ?? (msg.match(/retry after (\d+)/i) || [])[1]);
        if (retry > 0) await store.setState("backoff_until", String(now.getTime() + retry * 1000));
        const n = { ...v.t, nextAt: new Date(now.getTime() + 3600_000).toISOString() };
        if (PERMANENT_SEND_ERROR.test(msg)) { n.enabled = false; n.note = msg; await notifyOwner(a.api, `⚠️ أُوقف الترويج في «${n.title || t.chatId}»: ${msg}`); }
        await store.putTarget(n);
        await log({ chatId: t.chatId, projectId: p.id, status: "fail", text, note: msg, composer, hash: textHash(text) });
        return { result: "failed", chatId: t.chatId, projectId: p.id, note: msg };
      }
      const next = new Date(now.getTime() + t.cadenceH * 3600_000 * (1 + LIMITS.jitter * rnd()));
      await store.putTarget({ ...v.t, lastPostAt: now.toISOString(), nextAt: next.toISOString(), note: "" });
      const messageId = Number(sentRes?.message_id) || 0;
      await log({ chatId: t.chatId, projectId: p.id, status: "sent", text, note: composer === "template" && why ? `${p.title} · template: ${why}` : p.title, composer, hash: textHash(text), messageId });
      return { result: "sent", chatId: t.chatId, projectId: p.id, note: messageId ? `message_id=${messageId}` : undefined };
    }
    const O = await import("@/lib/promoOutlets");
    const extra = deps as TickDeps & { outlets?: import("@/lib/promoOutlets").OutletStore | null; postOutlet?: import("@/lib/promoOutlets").PostFn };
    const outlets = extra.outlets !== undefined ? extra.outlets : (deps.store ? null : O.sqlOutlets(prismaDb, model));
    if (outlets) {
      const p = pickProject(projects, "outlet", logs, now, dedupFor(model));
      if (p) {
        const due = O.dueOutlets(await outlets.list(), logs, now).filter((o) => !inQuiet(now, 23, 9));
        if (due[0]) {
          const fake = newTarget(`outlet:${due[0].id}`, "outlet");
          const { text, composer } = await composeFor(p, fake, logs, deps.compose === undefined ? (model === "sham_v2" ? (await import("@/lib/promoStrategy")).shamComposeFor(instructions) : novaComposeFor(instructions)) : deps.compose, Math.floor(rnd() * 1000), model === "sham_v2" ? "sham" : "nova");
          if (text) {
            const r = await O.postOutlet({ outlet: due[0], project: p, text, composer, now, store: outlets, log, random: rnd, model, post: extra.postOutlet });
            return { result: r, chatId: `outlet:${due[0].id}`, projectId: p.id, note: "outlet" };
          }
        }
      }
    }
    const C = await import("@/lib/promoConnectors");
    const extraC = deps as TickDeps & { connectors?: import("@/lib/promoConnectors").ConnectorStore | null; sendConnector?: import("@/lib/promoConnectors").SendFn };
    const connectors = extraC.connectors !== undefined ? extraC.connectors : (deps.store ? null : C.sqlConnectors(prismaDb, model));
    if (connectors) {
      const p = pickProject(projects, "conn", logs, now, dedupFor(model));
      if (p) {
        const due = C.dueConnectors(await connectors.list(), logs, now).filter(() => !inQuiet(now, 23, 9));
        if (due[0]) {
          const fake = newTarget(`conn:${due[0].id}`, "outlet");
          const { text, composer } = await composeFor(p, fake, logs, deps.compose === undefined ? (model === "sham_v2" ? (await import("@/lib/promoStrategy")).shamComposeFor(instructions) : novaComposeFor(instructions)) : deps.compose, Math.floor(rnd() * 1000), model === "sham_v2" ? "sham" : "nova");
          if (text) {
            const r = await C.applyConnector({ connector: due[0], project: p, text, composer, now, store: connectors, log, random: rnd, model, send: extraC.sendConnector });
            return { result: r, chatId: `conn:${due[0].id}`, projectId: p.id, note: r === "draft" ? "draft pending approval" : due[0].kind };
          }
        }
      }
    }
    return { result: "idle" };
  } catch (e) { return { result: "failed", note: String((e as Error)?.message || e).slice(0, 200) }; }
}

async function notifyOwner(api: RawApi, text: string): Promise<void> {
  for (const id of ownerIds().slice(0, 1)) await api.raw.sendMessage({ chat_id: Number(id), text }).catch(() => null);
}


/**
 * Owner-triggered "post now" for one already-approved group. Still requires the switch on, the group enabled
 * with links confirmed, a passing rules/membership check, and a short flood gap. Skips quiet hours and cadence
 * (the owner asked for this post). Never posts as the user's account. Never throws past a TickResult.
 */
export async function postNow(deps: TickDeps & { chatId: string; projectId?: number }): Promise<TickResult> {
  const model: PromoModel = deps.model || (defaultModelId() as PromoModel);
  const store = deps.store || sqlStore(prismaDb, model);
  const now = deps.now || new Date();
  const rnd = deps.random || Math.random;
  const log = (r: Omit<PromoLog, "at">) => store.log({ ...r, at: now.toISOString() });
  try {
    if (!(await (deps.on || (() => defaultOn(model)))().catch(() => false))) return { result: "off" };
    const backoff = Number(await store.getState("backoff_until")) || 0;
    if (backoff > now.getTime()) return { result: "backoff" };
    const logs = await store.logs(200);
    const last = sentRows(logs)[0];
    if (last && now.getTime() - Date.parse(last.at) < LIMITS.postNowGapMin * 60000) return { result: "gap", note: "too soon after the last post" };
    const t = await store.target(deps.chatId);
    if (!t) return { result: "idle", note: "unknown group" };
    if (!t.enabled || !t.allowLinks) return { result: "skipped", note: "group is not enabled or links are not confirmed" };
    const registered = await store.projects();
    const useStrat = deps.strategist !== undefined || deps.compose === undefined;
    const videos = useStrat ? await (deps.videos || (deps.strategist !== undefined ? async () => [] : defaultVideos))().catch(() => []) : [];
    const portfolio = useStrat ? (await import("@/lib/promoStrategy")).fullPortfolio([...videos, ...registered.filter((p) => p.enabled)]) : registered.filter((p) => p.enabled);
    const p = deps.projectId != null ? (portfolio.find((x) => x.id === deps.projectId) || registered.find((x) => x.id === deps.projectId) || null) : pickProject(portfolio.length ? portfolio : registered, t.chatId, logs, now, dedupFor(model));
    if (!p || !p.enabled && deps.projectId == null) return { result: "idle", note: "no project to post" };
    const a = await (deps.apiFor || defaultApiFor)(t.botId).catch(() => null);
    if (!a) return { result: "failed", note: "bot unavailable" };
    const v = await verifyTarget(a.api, t, a.botUserId);
    await store.putTarget(v.t);
    if (!v.ok) return { result: "skipped", note: v.note };
    const instructions = normInstructions(await store.getState("instructions"));
    const { text: rawText, composer, why } = await composeFor(p, v.t, logs, deps.compose === undefined ? (model === "sham_v2" ? (await import("@/lib/promoStrategy")).shamComposeFor(instructions) : novaComposeFor(instructions)) : deps.compose, Math.floor(rnd() * 1000), model === "sham_v2" ? "sham" : "nova");
    if (!rawText) return { result: "skipped", note: "no fresh text left for this group" };
    let text = rawText;
    const clicks = deps.clicks !== undefined ? deps.clicks : (deps.store ? null : (await import("@/lib/promoTrack")).sqlClicks());
    if (clicks) {
      const row = await clicks.issue({ model: deps.model || defaultModelId(), projectId: p.id, chatId: t.chatId, targetUrl: p.link }).catch(() => null);
      if (row) text = (await import("@/lib/promoTrack")).applyTrackedLink(text, p.link, (await import("@/lib/promoTrack")).trackUrl(row.code));
    }
    try {
      const sentRes: any = await a.api.raw.sendMessage({ chat_id: Number(t.chatId) || t.chatId, text, link_preview_options: { url: p.link, prefer_small_media: true } });
      const messageId = Number(sentRes?.message_id) || 0;
      const next = new Date(now.getTime() + t.cadenceH * 3600_000 * (1 + LIMITS.jitter * rnd()));
      await store.putTarget({ ...v.t, lastPostAt: now.toISOString(), nextAt: next.toISOString(), note: "" });
      await log({ chatId: t.chatId, projectId: p.id, status: "sent", text, note: `post-now · ${p.title}${composer === "template" && why ? ` · template: ${why}` : ""}`, composer, hash: textHash(text), messageId });
      return { result: "sent", chatId: t.chatId, projectId: p.id, note: "post-now" };
    } catch (e) {
      const msg = String((e as Error)?.message || e).slice(0, 200);
      const retry = Number((e as any)?.parameters?.retry_after ?? (msg.match(/retry after (\d+)/i) || [])[1]);
      if (retry > 0) await store.setState("backoff_until", String(now.getTime() + retry * 1000));
      await log({ chatId: t.chatId, projectId: p.id, status: "fail", text, note: msg, composer, hash: textHash(text) });
      return { result: "failed", chatId: t.chatId, projectId: p.id, note: msg };
    }
  } catch (e) { return { result: "failed", note: String((e as Error)?.message || e).slice(0, 200) }; }
}

/** A preview for the panel: what the next post for this project in this group would look like. Sends nothing. */
export async function preview(store: Store, chatId: string, projectId: number, compose?: Compose | null): Promise<{ text: string; composer: string }> {
  const t = await store.target(chatId);
  const p = (await store.projects()).find((x) => x.id === projectId);
  if (!t || !p) throw new Error("unknown group or project");
  const used = compose === undefined ? (await import("@/lib/promoStrategy")).shamComposeFor(normInstructions(await store.getState("instructions"))) : compose;      // Sham Pro writes the preview (Nova is retired)
  return composeFor(p, t, await store.logs(200, chatId), used, Math.floor(Math.random() * 1000));
}

export const _resetPromo = (): void => { for (const k of Object.keys(readyFor)) delete readyFor[k]; };
