/**
 * Visitor reports (2026-12-25), one table for both local boards:
 * - kind "syp": the lira's market price for one US dollar in a Syrian city (buy and sell), shown as the median of recent reports.
 * - kind "power" | "water" | "internet": is that service on in a neighbourhood right now («حيّي»).
 * Own table, created on first use (no prisma schema change). A voter is a one-way hash of the visitor's address and browser,
 * never the address itself. One voter's repeat report for the same thing within 20 minutes replaces the earlier one, and a voter
 * sends at most 40 reports a day, so one person cannot move a median or flip a neighbourhood alone.
 */
import crypto from "crypto";
import { prisma } from "@/lib/prisma";
import { areaStatuses, isServiceKind, median, normalizeArea, validSypRate, type AreaStatus, type ServiceKind, type ServiceState } from "@/lib/local/crowdRules";
import { syriaCity, SYRIA_CITIES } from "@/lib/local/syriaCities";

let ready: Promise<void> | null = null;
export function ensureCrowdTables(): Promise<void> {
  if (!ready) {
    ready = (async () => {
      const ddl = [
        `CREATE TABLE IF NOT EXISTS local_reports (id BIGSERIAL PRIMARY KEY, kind TEXT NOT NULL, city TEXT NOT NULL, area TEXT NOT NULL DEFAULT '', state TEXT, value NUMERIC, value2 NUMERIC, voter TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())`,
        `CREATE INDEX IF NOT EXISTS local_reports_lookup_idx ON local_reports (kind, city, created_at DESC)`,
        `CREATE INDEX IF NOT EXISTS local_reports_voter_idx ON local_reports (voter, created_at DESC)`,
      ];
      for (const q of ddl) await prisma.$executeRawUnsafe(q);
      // Server-side access only (Prisma owner connection); PostgREST roles stay denied.
      for (const q of [`ALTER TABLE local_reports ENABLE ROW LEVEL SECURITY`, `REVOKE ALL ON TABLE local_reports FROM anon, authenticated`]) {
        await prisma.$executeRawUnsafe(q).catch(() => null);
      }
    })().catch((e) => { ready = null; throw e; });
  }
  return ready;
}

/** One-way voter id from request headers (address + browser), rotated daily. */
export function voterOf(headers: Headers): string {
  const ip = (headers.get("cf-connecting-ip") || headers.get("x-real-ip") || (headers.get("x-forwarded-for") || "").split(",")[0] || "").trim();
  const ua = (headers.get("user-agent") || "").slice(0, 200);
  const day = new Date().toISOString().slice(0, 10);
  return crypto.createHash("sha256").update(`local|${day}|${ip}|${ua}`).digest("hex").slice(0, 32);
}

const DAILY_CAP = 40;
const REPEAT_MIN = 20;

async function admit(voter: string, kind: string, city: string, area: string): Promise<string | null> {
  const n = await prisma.$queryRaw<{ n: bigint }[]>`SELECT count(*) AS n FROM local_reports WHERE voter = ${voter} AND created_at > now() - interval '24 hours'`;
  if (Number(n[0]?.n || 0) >= DAILY_CAP) return "وصلت إلى حد البلاغات لليوم. شكراً لمساعدتك.";
  await prisma.$executeRaw`DELETE FROM local_reports WHERE voter = ${voter} AND kind = ${kind} AND city = ${city} AND area = ${area} AND created_at > now() - make_interval(mins => ${REPEAT_MIN})`;
  return null;
}

export type SypCity = { slug: string; nameAr: string; buy: number | null; sell: number | null; reports: number; lastAt: string | null; window: "24h" | "72h" | null };

/** Median market price per city from the last 24 hours (or 72 hours when the day has fewer than 3 reports). */
export async function sypBoard(): Promise<SypCity[]> {
  await ensureCrowdTables();
  const rows = await prisma.$queryRaw<{ city: string; value: unknown; value2: unknown; created_at: Date }[]>`
    SELECT city, value, value2, created_at FROM local_reports WHERE kind = 'syp' AND created_at > now() - interval '72 hours' ORDER BY created_at DESC LIMIT 5000`;
  const dayAgo = Date.now() - 24 * 3600_000;
  return SYRIA_CITIES.map((c) => {
    const all = rows.filter((r) => r.city === c.slug);
    const day = all.filter((r) => r.created_at.getTime() >= dayAgo);
    const use = day.length >= 3 ? day : all;
    const buy = median(use.map((r) => Number(r.value)).filter((x) => x > 0));
    const sell = median(use.map((r) => Number(r.value2)).filter((x) => x > 0));
    return {
      slug: c.slug, nameAr: c.nameAr, buy, sell, reports: use.length, lastAt: use[0]?.created_at.toISOString() || null,
      window: use.length ? (use === day ? "24h" : "72h") : null,
    };
  });
}

export async function reportSyp(headers: Headers, input: { city: unknown; buy: unknown; sell: unknown }, official: number | null) {
  const c = syriaCity(String(input.city || ""));
  if (!c) return { ok: false as const, error: "اختر المدينة." };
  const buy = validSypRate(input.buy, official);
  const sell = input.sell === "" || input.sell == null ? null : validSypRate(input.sell, official);
  if (!buy) return { ok: false as const, error: "اكتب سعر الدولار بالليرة الجديدة كما سمعته اليوم." };
  if (input.sell !== "" && input.sell != null && !sell) return { ok: false as const, error: "سعر البيع غير منطقي." };
  await ensureCrowdTables();
  const voter = voterOf(headers);
  const stop = await admit(voter, "syp", c.slug, "");
  if (stop) return { ok: false as const, error: stop };
  await prisma.$executeRaw`INSERT INTO local_reports (kind, city, area, value, value2, voter) VALUES ('syp', ${c.slug}, '', ${buy}, ${sell}, ${voter})`;
  return { ok: true as const };
}

/** Neighbourhood service states for one city from the last 12 hours. */
export async function cityServices(slug: string): Promise<AreaStatus[]> {
  await ensureCrowdTables();
  const rows = await prisma.$queryRaw<{ area: string; kind: string; state: string; created_at: Date }[]>`
    SELECT area, kind, state, created_at FROM local_reports WHERE city = ${slug} AND kind IN ('power', 'water', 'internet') AND created_at > now() - interval '12 hours'
    ORDER BY created_at DESC LIMIT 3000`;
  return areaStatuses(rows.filter((r) => isServiceKind(r.kind) && (r.state === "on" || r.state === "off")).map((r) => ({ area: r.area, kind: r.kind as ServiceKind, state: r.state as ServiceState, at: r.created_at })));
}

/** Count of fresh neighbourhood reports per city (last 12 hours), for the index page. */
export async function servicesActivity(): Promise<Record<string, number>> {
  await ensureCrowdTables();
  const rows = await prisma.$queryRaw<{ city: string; n: bigint }[]>`
    SELECT city, count(*) AS n FROM local_reports WHERE kind IN ('power', 'water', 'internet') AND created_at > now() - interval '12 hours' GROUP BY city`;
  return Object.fromEntries(rows.map((r) => [r.city, Number(r.n)]));
}

export async function reportService(headers: Headers, input: { city: unknown; area: unknown; kind: unknown; state: unknown }) {
  const c = syriaCity(String(input.city || ""));
  if (!c) return { ok: false as const, error: "اختر المدينة." };
  const area = normalizeArea(input.area);
  if (!area) return { ok: false as const, error: "اكتب اسم الحي فقط، بالحروف (هذه اللوحة للخدمات فقط)." };
  if (!isServiceKind(input.kind)) return { ok: false as const, error: "اختر الخدمة." };
  const state = input.state === "on" ? "on" : input.state === "off" ? "off" : null;
  if (!state) return { ok: false as const, error: "اختر: تعمل أو مقطوعة." };
  await ensureCrowdTables();
  const voter = voterOf(headers);
  const stop = await admit(voter, input.kind, c.slug, area);
  if (stop) return { ok: false as const, error: stop };
  await prisma.$executeRaw`INSERT INTO local_reports (kind, city, area, state, voter) VALUES (${input.kind}, ${c.slug}, ${area}, ${state}, ${voter})`;
  return { ok: true as const, area };
}
