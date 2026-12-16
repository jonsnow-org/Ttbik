/**
 * Audit trail of every automatic decision (owner, 2026-12-17: «اجعل كل الموافقات آلية دون تدخلي»).
 * Each bot that used to ask the owner (profiles, verification badges, ads, job posts, media posts, withdrawals, bot purchases)
 * now decides by itself and writes one row here: what was decided, why, and by which rule. The owner reads it in the admin
 * dashboard (/admin/auto-decisions) — a monitoring view only, nothing waits there for him.
 * Never throws: a failed audit write must never block the decision itself.
 */
import { prisma } from "@/lib/prisma";

export type Verdict = "approve" | "reject" | "retry" | "error";
export type AutoDecision = { bot: string; kind: string; ref: string; verdict: Verdict; reasons?: string[]; meta?: Record<string, unknown> };
export type DecisionRow = { id: number; at: string; bot: string; kind: string; ref: string; verdict: string; reasons: string[]; meta: Record<string, unknown> | null };

let ready: Promise<unknown> | null = null;
export function ensureAuditTable(): Promise<unknown> {
  if (!ready) {
    ready = (async () => {
      await prisma.$executeRawUnsafe(
        `CREATE TABLE IF NOT EXISTS auto_decisions (id BIGSERIAL PRIMARY KEY, at TIMESTAMPTZ NOT NULL DEFAULT now(), bot TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, verdict TEXT NOT NULL, reasons TEXT NOT NULL DEFAULT '', meta TEXT)`,
      );
      await prisma.$executeRawUnsafe(`CREATE INDEX IF NOT EXISTS auto_decisions_at_idx ON auto_decisions (at DESC)`).catch(() => null);
      await prisma.$executeRawUnsafe(`CREATE INDEX IF NOT EXISTS auto_decisions_ref_idx ON auto_decisions (kind, ref)`).catch(() => null);
      await prisma.$executeRawUnsafe(`ALTER TABLE auto_decisions ENABLE ROW LEVEL SECURITY`).catch(() => null);
    })().catch((e) => { ready = null; throw e; });
  }
  return ready;
}

export async function logDecision(d: AutoDecision): Promise<void> {
  try {
    await ensureAuditTable();
    const reasons = (d.reasons || []).map((r) => String(r).slice(0, 300)).join(" | ");
    const meta = d.meta ? JSON.stringify(d.meta).slice(0, 4000) : null;
    await prisma.$executeRawUnsafe(
      `INSERT INTO auto_decisions (bot, kind, ref, verdict, reasons, meta) VALUES ($1, $2, $3, $4, $5, $6)`,
      d.bot.slice(0, 40), d.kind.slice(0, 60), String(d.ref).slice(0, 200), d.verdict, reasons, meta,
    );
  } catch (e) {
    console.error("[auto-decisions] audit write failed", e instanceof Error ? e.message : e);
  }
}

export async function listDecisions(opts: { limit?: number; bot?: string; verdict?: string } = {}): Promise<DecisionRow[]> {
  await ensureAuditTable();
  const limit = Math.max(1, Math.min(500, Number(opts.limit) || 100));
  const where: string[] = [];
  const args: unknown[] = [];
  if (opts.bot) { args.push(opts.bot); where.push(`bot = $${args.length}`); }
  if (opts.verdict) { args.push(opts.verdict); where.push(`verdict = $${args.length}`); }
  args.push(limit);
  const rows = await prisma.$queryRawUnsafe<any[]>(
    `SELECT id, at, bot, kind, ref, verdict, reasons, meta FROM auto_decisions ${where.length ? "WHERE " + where.join(" AND ") : ""} ORDER BY at DESC LIMIT $${args.length}`,
    ...args,
  );
  return rows.map((r) => ({
    id: Number(r.id), at: new Date(r.at).toISOString(), bot: r.bot, kind: r.kind, ref: r.ref, verdict: r.verdict,
    reasons: String(r.reasons || "").split(" | ").filter(Boolean),
    meta: (() => { try { return r.meta ? JSON.parse(r.meta) : null; } catch { return null; } })(),
  }));
}

export async function decisionStats(days = 7): Promise<{ bot: string; verdict: string; n: number }[]> {
  await ensureAuditTable();
  const rows = await prisma.$queryRawUnsafe<any[]>(
    `SELECT bot, verdict, count(*)::int AS n FROM auto_decisions WHERE at > now() - make_interval(days => $1::int) GROUP BY bot, verdict ORDER BY bot, verdict`,
    Math.max(1, Math.min(90, days)),
  );
  return rows.map((r) => ({ bot: r.bot, verdict: r.verdict, n: Number(r.n) }));
}
