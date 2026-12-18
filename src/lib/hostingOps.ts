// Hosting operations behind the owner's «الاستضافة» panel (docs/HOSTING.md): switching the gate, moving the bots' webhooks, moving the settings to
// Oracle, and the owner alert when the standby takes over. No secret is shared with Cloudflare: the gate trusts a one-time nonce that only this
// database can have created (the owner's bot creates it; the gate asks the servers to confirm and consume it).
import crypto from "crypto";
import { Bot } from "grammy";
import { prisma } from "@/lib/prisma";
import site from "../../deploy/hosting/site.json";
import { ENV_NAMES } from "@/lib/hostingEnvNames";

export const HOSTING = site as { gateUrl: string; vercelUrl: string; oracleUrl: string; oracleIp: string; engineUrl: string; canonicalUrl: string };
const trim = (u: string) => String(u || "").replace(/\/$/, "");
export const gateUrl = () => trim(HOSTING.gateUrl);
export type Mode = "auto" | "oracle" | "vercel";
export const MODES: readonly Mode[] = ["auto", "oracle", "vercel"];

let ready: Promise<void> | null = null;
export function ensureHostingTables(): Promise<void> {
  if (!ready) {
    ready = (async () => {
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS hosting_nonce (nonce TEXT PRIMARY KEY, action TEXT NOT NULL, expires_at TIMESTAMPTZ NOT NULL)`);
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS hosting_flags (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    })().catch((e) => { ready = null; throw e; });
  }
  return ready;
}

// ---------- one-time nonces ----------
export async function createNonce(action: string, ttlSeconds = 120): Promise<string> {
  await ensureHostingTables();
  const nonce = crypto.randomBytes(16).toString("hex");
  await prisma.$executeRawUnsafe(`DELETE FROM hosting_nonce WHERE expires_at < now()`);
  await prisma.$executeRawUnsafe(`INSERT INTO hosting_nonce (nonce, action, expires_at) VALUES ($1,$2, now() + make_interval(secs => $3))`, nonce, action, ttlSeconds);
  return nonce;
}
/** Atomic: a nonce works once, and only before it expires. Returns what it allows, or null. */
export async function consumeNonce(nonce: string): Promise<string | null> {
  if (!/^[0-9a-f]{32,64}$/.test(nonce)) return null;
  await ensureHostingTables();
  const rows = (await prisma.$queryRawUnsafe(`DELETE FROM hosting_nonce WHERE nonce=$1 AND expires_at > now() RETURNING action`, nonce)) as { action: string }[];
  return rows[0]?.action ?? null;
}

// ---------- the gate ----------
export type GateState = { mode: Mode; until: number; effective: string[]; downUntil: number; kv: boolean };
export async function gateState(): Promise<GateState | null> {
  try {
    const r = await fetch(`${gateUrl()}/__gate/state`, { cache: "no-store", signal: AbortSignal.timeout(6000) });
    return r.ok ? ((await r.json()) as GateState) : null;
  } catch { return null; }
}
export async function setGateMode(mode: Mode): Promise<{ ok: boolean; error?: string; until?: number }> {
  if (!MODES.includes(mode)) return { ok: false, error: "bad mode" };
  try {
    const nonce = await createNonce(`mode:${mode}`);
    const r = await fetch(`${gateUrl()}/__gate/apply`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ nonce }), signal: AbortSignal.timeout(15000) });
    const j: any = await r.json().catch(() => ({}));
    return r.ok && j.ok ? { ok: true, until: j.until } : { ok: false, error: String(j.error || r.status) };
  } catch (e: any) { return { ok: false, error: String(e?.message || e).slice(0, 100) }; }
}
export async function probeOrigin(base: string): Promise<{ ok: boolean; status: number; ms: number }> {
  const t0 = Date.now();
  try {
    const r = await fetch(`${trim(base)}/api/health`, { cache: "no-store", signal: AbortSignal.timeout(5000), headers: { "x-gate": "probe" } });
    return { ok: r.status < 500, status: r.status, ms: Date.now() - t0 };
  } catch { return { ok: false, status: 0, ms: Date.now() - t0 }; }
}

// ---------- the settings window (Oracle asks for the site's environment; open only after the owner taps) ----------
export async function openEnvWindow(minutes = 15): Promise<Date> {
  await ensureHostingTables();
  const until = new Date(Date.now() + minutes * 60_000);
  await prisma.$executeRawUnsafe(`INSERT INTO hosting_flags (key, value) VALUES ('env_window_until',$1) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()`, until.toISOString());
  return until;
}
export async function envWindowOpen(now = Date.now()): Promise<boolean> {
  await ensureHostingTables();
  const rows = (await prisma.$queryRawUnsafe(`SELECT value FROM hosting_flags WHERE key='env_window_until'`)) as { value: string }[];
  return !!rows[0] && Date.parse(rows[0].value) > now;
}
export async function closeEnvWindow(): Promise<void> {
  await ensureHostingTables();
  await prisma.$executeRawUnsafe(`DELETE FROM hosting_flags WHERE key='env_window_until'`);
}
/** The Lightning Studio's one-time settings delivery (src/app/api/ops/host-env) closes on this date, and never carries these names. */
export const HOST_ENV_CLOSES = Date.parse("2026-12-25T00:00:00Z");
export const HOST_ENV_NEVER: readonly string[] = ["MASTER_TON_MNEMONIC"];
/** One delivery of the site's settings to a named backup host (owner 2026-12-18: the Lightning Studio). True only for the first caller: the row is the lock. */
export async function claimHostEnv(host: string): Promise<boolean> {
  await ensureHostingTables();
  const n = await prisma.$executeRawUnsafe(`INSERT INTO hosting_flags (key, value) VALUES ($1,$2) ON CONFLICT (key) DO NOTHING`, `host_env_taken_${host}`, new Date().toISOString());
  return Number(n) === 1;
}
/** Only the names the site code reads, only the ones that have a value. */
export function exportEnv(env: Record<string, string | undefined> = process.env): Record<string, string> {
  const out: Record<string, string> = {};
  for (const n of ENV_NAMES) { const v = env[n]; if (typeof v === "string" && v !== "") out[n] = v; }
  return out;
}
export function sameSecret(a: string, b: string): boolean {
  const x = Buffer.from(a), y = Buffer.from(b);
  return x.length > 0 && x.length === y.length && crypto.timingSafeEqual(x, y);
}
/** The caller's address as the platform saw it (Vercel overwrites x-forwarded-for with the real peer). */
export function callerIp(h: { get(n: string): string | null }): string {
  return (h.get("x-forwarded-for") || "").split(",")[0].trim() || (h.get("x-real-ip") || "").trim();
}

// ---------- telling the owner ----------
async function ownerBot(): Promise<{ api: Bot["api"]; chat: string } | null> {
  // the platform's own bot first; the Athar bot only as a fallback until the platform bot is activated
  const pick = (template: string) => prisma.bot.findFirst({ where: { template, isActive: true }, select: { token: true, ownerId: true } }).catch(() => null);
  const row = (await pick("ZNBT_PLATFORM_BOT")) ?? (await pick("ATHAR_BOT"));
  return row ? { api: new Bot(row.token).api, chat: row.ownerId } : null;
}
export async function notifyOwner(text: string): Promise<void> {
  try { const b = await ownerBot(); if (b) await b.api.sendMessage(b.chat, text); } catch { /* telling the owner must never break a request */ }
}
/** A deploy on Oracle (the site container is replaced) or a one-minute network blip makes the gate fail over for a few seconds; that is not an outage worth a message.
 *  Failover requests that keep coming for FAILOVER_MIN_MS (gaps of up to FAILOVER_GAP_MS between them) are one continuous outage. Pure, tested. */
export const FAILOVER_MIN_MS = 3 * 60_000;
export const FAILOVER_GAP_MS = 10 * 60_000;
export function failoverRun(prev: string | null, now: number): { start: number; alert: boolean } {
  const [s, l] = (prev || "").split(",").map(Number);
  const continuing = Number.isFinite(s) && Number.isFinite(l) && now - l <= FAILOVER_GAP_MS && now >= l;
  const start = continuing ? s : now;
  return { start, alert: now - start >= FAILOVER_MIN_MS };
}
/** The standby was asked to serve because Oracle is down (the gate marks those requests): tell the owner only when the outage lasts 3+ minutes, at most once in 15 minutes. */
export async function noteFailover(h: { get(n: string): string | null }): Promise<void> {
  if (h.get("x-gate-failover") !== "1" || h.get("x-gate") !== "1") return;
  try {
    await ensureHostingTables();
    const now = Date.now();
    const rows = (await prisma.$queryRawUnsafe(`SELECT value FROM hosting_flags WHERE key='failover_run'`)) as { value: string }[];
    const run = failoverRun(rows[0]?.value ?? null, now);
    await prisma.$executeRawUnsafe(`INSERT INTO hosting_flags (key, value) VALUES ('failover_run',$1) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()`, `${run.start},${now}`);
    if (!run.alert) return;
    const n = Number(await prisma.$executeRawUnsafe(`INSERT INTO hosting_flags (key, value) VALUES ('failover_alert_at', now()::text) ON CONFLICT (key) DO UPDATE SET value=now()::text, updated_at=now() WHERE hosting_flags.updated_at < now() - interval '15 minutes'`));
    if (n > 0) await notifyOwner("⚠️ الخادم الأساسي (Oracle) لا يرد منذ أكثر من 3 دقائق، والبوابة تخدم الآن من Vercel الاحتياطي.\nOracle has not answered for 3+ minutes; the gate is serving from the Vercel standby.\n\n/admin ← 🌐 الاستضافة");
  } catch { /* best effort */ }
}

// ---------- the bots' webhooks ----------
export type RehookRow = { id: string; template: string; from: string; to: string; ok: boolean; note?: string; menu?: string };

/** A Mini App link that still names a Vercel address (a menu button saved when Vercel was the front) is moved to the gate, keeping its path: a link to *.vercel.app
 *  cannot fail over when Vercel is paused (HTTP 402/503 "deployment is temporarily paused"), a link to the gate can. Anything else is left alone. */
// Owner order 2026-12-15: the Athar mini app lives behind its permanent front door (Cloudflare Worker athar-meta, which serves it from
// whichever of our servers is up). A menu still pointing at the old single-server address is moved there, keeping path and query.
export const ATHAR_FRONT = "https://athar-meta.jonsnowx1r.workers.dev";
const OLD_ATHAR_HOSTS = new Set(["athar.89-168-89-15.sslip.io"]);
export function gateMenuUrl(url: string, gateBase: string): string | null {
  try {
    const u = new URL(url), g = new URL(gateBase);
    if (OLD_ATHAR_HOSTS.has(u.hostname)) return `${ATHAR_FRONT}${u.pathname === "/" ? "" : u.pathname}${u.search}${u.hash}`;
    if (!u.hostname.endsWith(".vercel.app") || u.hostname === g.hostname) return null;
    return `${g.origin}${u.pathname}${u.search}${u.hash}`;
  } catch { return null; }
}
export async function rehookBots(base: string, dry: boolean): Promise<RehookRow[]> {
  const bots = await prisma.bot.findMany({ where: { isActive: true }, select: { id: true, token: true, template: true, webhookSecret: true } });
  const out: RehookRow[] = [];
  for (const row of bots) {
    const to = `${trim(base)}/api/telegram/${row.id}`;
    const api = new Bot(row.token).api;
    try {
      const from = (await api.getWebhookInfo()).url || "";
      let menu = "";
      try {   // the bot's default menu button (the Mini App opened from the chat): move it off a Vercel address
        const mb = (await api.getChatMenuButton()) as { type?: string; text?: string; web_app?: { url?: string } };
        const nu = mb?.type === "web_app" && mb.web_app?.url ? gateMenuUrl(mb.web_app.url, base) : null;
        if (nu) { if (!dry) await api.setChatMenuButton({ menu_button: { type: "web_app", text: mb.text || "App", web_app: { url: nu } } }); menu = dry ? "menu would change" : "menu changed"; }
      } catch { /* a bot without a menu button, or the call failed: the webhook part below still counts */ }
      if (from === to) { out.push({ id: row.id, template: row.template, from, to, ok: true, note: menu ? (dry ? "would change" : "changed") : "already there", menu }); continue; }
      if (!dry) await api.setWebhook(to, { secret_token: row.webhookSecret });
      out.push({ id: row.id, template: row.template, from, to, ok: true, note: dry ? "would change" : "changed", menu });
    } catch (e: any) {
      out.push({ id: row.id, template: row.template, from: "", to, ok: false, note: String(e?.description || e?.message || e).slice(0, 120) });
    }
    if (!dry) await new Promise((r) => setTimeout(r, 60));
  }
  return out;
}
