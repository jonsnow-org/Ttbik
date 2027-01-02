// The coin index of the open ZNBt platform: one snapshot in our database, refreshed by a cron, served to every visitor.
// (Reading the chain from each visitor's browser through a keyless endpoint cannot carry real traffic.) Also the abuse reports.
import { prisma } from "@/lib/prisma";
import { BASE as cfg, adoptZnbt } from "@/lib/znbtConfig";
import type { Snapshot, Trade } from "./vendor/znbtIndexer.cjs";

export type { Snapshot, IndexedCoin, Trade } from "./vendor/znbtIndexer.cjs";
export const STALE_SECONDS = 15 * 60;
/** A page asks for a new read when the index is older than this (the scheduled job runs only every few hours in practice). */
export const REFRESH_AFTER_SECONDS = 3 * 60;
const LEASE_SECONDS = 90;

let ready: Promise<void> | null = null;
export function ensureIndexTables(): Promise<void> {
  if (!ready) {
    ready = (async () => {
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS znbt_index (id INT PRIMARY KEY, snapshot TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS znbt_reports (id BIGSERIAL PRIMARY KEY, curve TEXT NOT NULL, reason TEXT NOT NULL, details TEXT, ip_hash TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
      await prisma.$executeRawUnsafe(`CREATE INDEX IF NOT EXISTS znbt_reports_curve ON znbt_reports(curve)`);
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS znbt_ticks (curve TEXT NOT NULL, ts INT NOT NULL, raised TEXT NOT NULL, tpt TEXT NOT NULL, PRIMARY KEY (curve, ts))`);
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS znbt_trades (curve TEXT NOT NULL, lt BIGINT NOT NULL, ts INT NOT NULL, side TEXT NOT NULL, wallet TEXT NOT NULL, ton NUMERIC NOT NULL, base NUMERIC NOT NULL, tokens NUMERIC NOT NULL, PRIMARY KEY (curve, lt))`);
      await prisma.$executeRawUnsafe(`CREATE INDEX IF NOT EXISTS znbt_trades_ts ON znbt_trades(ts DESC)`);
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS znbt_lease (name TEXT PRIMARY KEY, until TIMESTAMPTZ NOT NULL)`);
    })().catch((e) => { ready = null; throw e; });
  }
  return ready;
}

export async function readSnapshot(): Promise<Snapshot | null> {
  await ensureIndexTables();
  const rows = (await prisma.$queryRawUnsafe(`SELECT snapshot FROM znbt_index WHERE id=1`)) as { snapshot: string }[];
  try { return rows[0] ? (JSON.parse(rows[0].snapshot) as Snapshot) : null; } catch { return null; }
}
export const isStale = (s: Snapshot | null, now = Date.now()) => !s || now / 1000 - s.updatedAt > STALE_SECONDS;

/** Several servers share this database (Vercel and the backups): only one of them refreshes at a time, so alerts go out once. */
async function takeLease(): Promise<boolean> {
  const rows = (await prisma.$queryRawUnsafe(
    `INSERT INTO znbt_lease (name, until) VALUES ('refresh', now() + make_interval(secs => $1::int))
     ON CONFLICT (name) DO UPDATE SET until=EXCLUDED.until WHERE znbt_lease.until < now() RETURNING name`, LEASE_SECONDS)) as unknown[];
  return rows.length > 0;
}

/** One refresh run (called by the cron): new launches first, then the oldest statistics, inside the time budget. */
export async function refreshSnapshot(budgetMs = 45_000): Promise<Snapshot> {
  await ensureIndexTables();
  if (!(await takeLease())) return (await readSnapshot()) ?? { coins: [], updatedAt: 0 };
  try {
    const { refreshIndex } = await import("./vendor/znbtIndexer.cjs");
    const prev = await readSnapshot();
    const { newTrades = [], ...next } = await refreshIndex({ master: cfg.master, prev, apiKey: process.env.TONCENTER_API_KEY || undefined, budgetMs });
    await recordTrades(newTrades);   // before the snapshot: if this fails, the snapshot keeps the old cursor and they are read again
    await prisma.$executeRawUnsafe(`INSERT INTO znbt_index (id, snapshot, updated_at) VALUES (1,$1,now()) ON CONFLICT (id) DO UPDATE SET snapshot=EXCLUDED.snapshot, updated_at=now()`, JSON.stringify(next));
    await recordTicks(next.coins).catch(() => null);   // price history for the charts and the 24h change
    await import("@/lib/znbtEngage").then((m) => m.runAlerts(next)).catch((e) => console.error("[znbt-alerts]", e));   // opt-in coin alerts via the platform bot
    await adoptZnbt(next.coins).catch(() => null);   // ZNBt's own address and launch time are picked up from the chain, no human step
    return next;
  } finally {
    await prisma.$executeRawUnsafe(`UPDATE znbt_lease SET until=now() WHERE name='refresh'`).catch(() => null);
  }
}

// ---- trade history ----
export async function recordTrades(trades: Trade[]): Promise<void> {
  for (const t of trades) {
    await prisma.$executeRawUnsafe(
      `INSERT INTO znbt_trades (curve, lt, ts, side, wallet, ton, base, tokens) VALUES ($1,$2::bigint,$3,$4,$5,$6::numeric,$7::numeric,$8::numeric) ON CONFLICT DO NOTHING`,
      t.curve, t.lt, t.ts, t.side, t.wallet, t.ton, t.base, t.tokens,
    );
  }
}
export type TradeRow = { curve: string; ts: number; side: string; wallet: string; ton: string; base: string; tokens: string };
/** Newest trades of one coin, or of the whole platform (hidden coins left out). */
export async function recentTrades(curve: string | null, limit = 30): Promise<TradeRow[]> {
  await ensureIndexTables();
  const n = Math.min(500, Math.max(1, Math.floor(limit) || 30));
  const cols = `curve, ts, side, wallet, ton::text AS ton, base::text AS base, tokens::text AS tokens`;
  return (curve
    ? await prisma.$queryRawUnsafe(`SELECT ${cols} FROM znbt_trades WHERE curve=$1 ORDER BY ts DESC, lt DESC LIMIT ${n}`, curve)
    : await prisma.$queryRawUnsafe(`SELECT ${cols} FROM znbt_trades t WHERE NOT EXISTS (SELECT 1 FROM znbt_hidden h WHERE h.curve=t.curve) ORDER BY ts DESC, lt DESC LIMIT ${n}`)) as TradeRow[];
}
export type Volume = { vol: string; trades: number; traders: number };
export async function volumes24h(): Promise<Record<string, Volume>> {
  await ensureIndexTables();
  const rows = (await prisma.$queryRawUnsafe(`SELECT curve, SUM(ton)::text AS vol, COUNT(*)::int AS trades, COUNT(DISTINCT wallet)::int AS traders FROM znbt_trades WHERE ts > $1 GROUP BY curve`, Math.floor(Date.now() / 1000) - 86400)) as (Volume & { curve: string })[];
  return Object.fromEntries(rows.map(({ curve, ...v }) => [curve, v]));
}

// ---- abuse reports ----
export const REPORT_REASONS = ["scam", "impersonation", "illegal", "copyright", "spam", "other"] as const;
export type ReportReason = (typeof REPORT_REASONS)[number];
export const isReason = (x: unknown): x is ReportReason => typeof x === "string" && (REPORT_REASONS as readonly string[]).includes(x);


// ---- price history: one tick per coin each time its live numbers were refreshed (at most one per 10 minutes), kept 30 days ----
export async function recordTicks(coins: Snapshot["coins"]): Promise<void> {
  const now = Math.floor(Date.now() / 1000);
  for (const c of coins) {
    if (!c.statsAt || c.raisedNano === undefined || !c.tokensPerTon) continue;
    await prisma.$executeRawUnsafe(
      `INSERT INTO znbt_ticks (curve, ts, raised, tpt) SELECT $1,$2,$3,$4 WHERE NOT EXISTS (SELECT 1 FROM znbt_ticks WHERE curve=$1 AND ts > $2 - 600)`,
      c.curve, c.statsAt, c.raisedNano, c.tokensPerTon,
    );
  }
  await prisma.$executeRawUnsafe(`DELETE FROM znbt_ticks WHERE ts < $1`, now - 30 * 86400);
}
export type Tick = { ts: number; raised: string; tpt: string };
export async function ticksOf(curve: string, days = 7, max = 240): Promise<Tick[]> {
  await ensureIndexTables();
  const rows = (await prisma.$queryRawUnsafe(`SELECT ts, raised, tpt FROM znbt_ticks WHERE curve=$1 AND ts > $2 ORDER BY ts`, curve, Math.floor(Date.now() / 1000) - days * 86400)) as Tick[];
  if (rows.length <= max) return rows;
  const step = rows.length / max;
  return Array.from({ length: max }, (_, i) => rows[Math.min(rows.length - 1, Math.floor(i * step))]).concat(rows[rows.length - 1]);
}
/** Per coin: the numbers 24 hours ago (the oldest tick inside that window), to compute the 24h change next to the live numbers. */
export async function baselines24h(): Promise<Record<string, { raised: string; tpt: string }>> {
  await ensureIndexTables();
  const rows = (await prisma.$queryRawUnsafe(`SELECT DISTINCT ON (curve) curve, raised, tpt FROM znbt_ticks WHERE ts > $1 ORDER BY curve, ts ASC`, Math.floor(Date.now() / 1000) - 86400)) as { curve: string; raised: string; tpt: string }[];
  return Object.fromEntries(rows.map((r) => [r.curve, { raised: r.raised, tpt: r.tpt }]));
}
