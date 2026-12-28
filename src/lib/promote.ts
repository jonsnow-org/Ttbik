/**
 * «🚀 روّج إعلانك» with DIRECT payment (owner, 2026-12-15: «غايتنا الربح من الإعلان والترويج بكل الطرق»). Until now featuring a store listing needed a balance topped up first;
 * now the seller pays the promotion itself, no balance: USDT (exact amount matched on-chain) or NOWPayments, and it is live the moment the payment is confirmed.
 *
 *   kinds : listing (a store listing, ⭐ shown first in browse/search and on the shop page), posting (a job posting, shown first in search)
 *   plans : day $1 · week $4 · month $12 (a repeat payment extends from the current end)
 *   order : promo_orders (PENDING → PAID once); promo_active(kind, ref_id, until) is what the lists read
 * Tables are created on first use (prisma/migration_promote.sql creates them ahead of time).
 */
import crypto from "crypto";
import { prisma } from "@/lib/prisma";
import { logPayment, viaOf } from "@/lib/moneyLog";

export type PromoKind = "listing" | "posting";
export type PromoPlan = "day" | "week" | "month";
export const PROMO_PLANS: Record<PromoPlan, { days: number; usd: number; label: string }> = {
  day: { days: 1, usd: 1, label: "يوم" },
  week: { days: 7, usd: 4, label: "أسبوع" },
  month: { days: 30, usd: 12, label: "شهر" },
};
export const KIND_CODE: Record<string, PromoKind> = { s: "listing", j: "posting" };
export const CODE_OF: Record<PromoKind, string> = { listing: "s", posting: "j" };
export const PROMO_USDT_PREFIX = "promo:";
export const PROMO_STARS_PREFIX = "PRM:";
export const PROMO_ORDER_PREFIX = "PRM-";
export const PROMO_CALLBACK = /^pm:[A-Za-z0-9_:.-]{1,60}$/;

export function promoUntil(current: Date | null, plan: PromoPlan, now = new Date()): Date {
  const from = current && current.getTime() > now.getTime() ? current : now;
  return new Date(from.getTime() + PROMO_PLANS[plan].days * 86400000);
}

let ready: Promise<void> | null = null;
export function ensurePromoTables(): Promise<void> {
  if (!ready) ready = (async () => {
    await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS promo_orders (id TEXT PRIMARY KEY, kind TEXT NOT NULL, ref_id TEXT NOT NULL, owner_id TEXT NOT NULL, bot_id TEXT, plan TEXT NOT NULL, usd DOUBLE PRECISION NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING', via TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), paid_at TIMESTAMPTZ)`);
    await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS promo_active (kind TEXT NOT NULL, ref_id TEXT NOT NULL, until TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (kind, ref_id))`);
    await prisma.$executeRawUnsafe(`ALTER TABLE promo_orders ENABLE ROW LEVEL SECURITY`).catch(() => null);
    await prisma.$executeRawUnsafe(`ALTER TABLE promo_active ENABLE ROW LEVEL SECURITY`).catch(() => null);
  })().catch((e) => { ready = null; throw e; });
  return ready;
}

/** Ids promoted right now (newest first), for the lists. Never throws: a database hiccup means "no promotion", not a broken list. */
export async function promotedIds(kind: PromoKind): Promise<string[]> {
  try {
    await ensurePromoTables();
    const r = await prisma.$queryRaw<{ ref_id: string }[]>`SELECT ref_id FROM promo_active WHERE kind = ${kind} AND until > now() ORDER BY updated_at DESC LIMIT 50`;
    return r.map((x) => x.ref_id);
  } catch { return []; }
}
export async function promotedUntil(kind: PromoKind, refId: string): Promise<Date | null> {
  try {
    await ensurePromoTables();
    const r = await prisma.$queryRaw<{ until: Date }[]>`SELECT until FROM promo_active WHERE kind = ${kind} AND ref_id = ${refId}`;
    return r[0]?.until && r[0].until > new Date() ? r[0].until : null;
  } catch { return null; }
}

/** Who owns the thing being promoted (null = does not exist). */
export async function promoOwner(kind: PromoKind, refId: string): Promise<{ ownerId: string; active: boolean; title: string } | null> {
  if (!/^[0-9a-f-]{36}$/.test(refId)) return null;
  if (kind === "listing") {
    const l = await prisma.storeListing.findUnique({ where: { id: refId }, select: { sellerId: true, status: true, title: true } }).catch(() => null);
    return l ? { ownerId: l.sellerId, active: l.status === "ACTIVE", title: l.title } : null;
  }
  const p = await prisma.jobPosting.findUnique({ where: { id: refId }, select: { posterId: true, status: true, title: true } }).catch(() => null);
  return p ? { ownerId: p.posterId, active: p.status === "OPEN", title: p.title } : null;
}

export type PromoOrder = { id: string; kind: PromoKind; ref_id: string; owner_id: string; bot_id: string | null; plan: PromoPlan; usd: number; status: string };
export async function createPromoOrder(ownerId: string, kind: PromoKind, refId: string, plan: string, botId: string | null): Promise<{ ok: true; order: PromoOrder } | { ok: false; error: string }> {
  if (!(plan in PROMO_PLANS)) return { ok: false, error: "مدة غير معروفة." };
  const o = await promoOwner(kind, refId);
  if (!o) return { ok: false, error: "العنصر غير موجود." };
  if (o.ownerId !== ownerId) return { ok: false, error: "هذا ليس إعلانك." };
  if (!o.active) return { ok: false, error: "فعّل الإعلان أولًا ثم روّجه." };
  await ensurePromoTables();
  const p = plan as PromoPlan;
  const open = await prisma.$queryRaw<PromoOrder[]>`SELECT * FROM promo_orders WHERE owner_id = ${ownerId} AND kind = ${kind} AND ref_id = ${refId} AND plan = ${p} AND status = 'PENDING' ORDER BY created_at DESC LIMIT 1`;
  if (open[0]) return { ok: true, order: open[0] };
  const id = crypto.randomUUID();
  await prisma.$executeRaw`INSERT INTO promo_orders (id, kind, ref_id, owner_id, bot_id, plan, usd) VALUES (${id}, ${kind}, ${refId}, ${ownerId}, ${botId}, ${p}, ${PROMO_PLANS[p].usd})`;
  return { ok: true, order: { id, kind, ref_id: refId, owner_id: ownerId, bot_id: botId, plan: p, usd: PROMO_PLANS[p].usd, status: "PENDING" } };
}
export async function promoOrder(id: string): Promise<PromoOrder | null> {
  await ensurePromoTables();
  return (await prisma.$queryRaw<PromoOrder[]>`SELECT * FROM promo_orders WHERE id = ${id}`.catch(() => []))[0] || null;
}

/** The one «paid» transition: PENDING → PAID once, and the promotion is live. `first` is true exactly once. */
export async function markPromoPaid(id: string, via: string, db: any = prisma): Promise<{ first: boolean; order: PromoOrder | null; until: Date | null }> {
  await ensurePromoTables();
  // «PAID» and the promotion itself must land together: a failure between them would leave a paid order with nothing live and no retry.
  if (db === prisma && typeof (prisma as any).$transaction === "function") return (prisma as any).$transaction((tx: unknown) => markPromoPaid(id, via, tx));
  const o = (await db.$queryRaw`SELECT * FROM promo_orders WHERE id = ${id}`)[0] as PromoOrder | undefined;
  if (!o) return { first: false, order: null, until: null };
  const moved = Number(await db.$executeRaw`UPDATE promo_orders SET status = 'PAID', paid_at = now(), via = ${via.slice(0, 160)} WHERE id = ${id} AND status = 'PENDING'`);
  if (moved !== 1) return { first: false, order: o, until: null };
  const cur = (await db.$queryRaw`SELECT until FROM promo_active WHERE kind = ${o.kind} AND ref_id = ${o.ref_id}`)[0] as { until: Date } | undefined;
  const until = promoUntil(cur?.until ?? null, o.plan);
  await db.$executeRaw`INSERT INTO promo_active (kind, ref_id, until) VALUES (${o.kind}, ${o.ref_id}, ${until}) ON CONFLICT (kind, ref_id) DO UPDATE SET until = ${until}, updated_at = now()`;
  await logPayment("promo", id, o.usd, viaOf(via), via);
  return { first: true, order: { ...o, status: "PAID" }, until };
}
export const promoPaidMessage = (o: { kind: PromoKind; plan: PromoPlan }, until: Date | null) =>
  `🚀 تم تفعيل الترويج (${PROMO_PLANS[o.plan].label}) حتى ${until ? until.toISOString().slice(0, 16).replace("T", " ") : "—"} UTC: ${o.kind === "listing" ? "منتجك يظهر أولًا في التصفح والبحث وصفحة متجرك" : "وظيفتك تظهر أولًا في نتائج البحث"}.`;

export async function promoUsdtQuote(id: string) {
  const o = await promoOrder(id);
  if (!o) return null;
  const { usdtQuote } = await import("@/lib/payments/usdtOrders");
  return usdtQuote(`${PROMO_USDT_PREFIX}${id}`, o.usd);
}
export async function checkPromoUsdt(id: string): Promise<{ first: boolean; order: PromoOrder | null; until: Date | null }> {
  const o = await promoOrder(id);
  if (!o || o.status !== "PENDING") return { first: false, order: o, until: null };
  const { usdtCheck } = await import("@/lib/payments/usdtOrders");
  let out: { first: boolean; order: PromoOrder | null; until: Date | null } = { first: false, order: o, until: null };
  await usdtCheck(`${PROMO_USDT_PREFIX}${id}`, async (tx: any, p: { hash: string }) => {
    out = await markPromoPaid(id, `USDT TRC20 ${p.hash.slice(0, 16)}`, tx);
    if (!out.first) throw new Error("not pending");
  });
  return out;
}

/** Tells the seller through the bot the order was made from (falls back to nothing: the promotion is live either way). */
export async function notifyPromoOwner(order: PromoOrder, text: string): Promise<void> {
  try {
    const bot = order.bot_id ? await prisma.bot.findUnique({ where: { id: order.bot_id }, select: { token: true } }) : await prisma.bot.findFirst({ where: { template: "JOBS_BOT", isActive: true }, select: { token: true } });
    if (!bot) return;
    await fetch(`https://api.telegram.org/bot${bot.token}/sendMessage`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ chat_id: order.owner_id, text }) });
  } catch { /* the promotion is live anyway */ }
}
/** Cron: promotions paid by USDT whose buyer did not press «تحقّق». */
export async function sweepPromoUsdt(): Promise<number> {
  const { openPayers } = await import("@/lib/payments/usdtOrders");
  let n = 0;
  for (const ref of await openPayers(PROMO_USDT_PREFIX).catch(() => [] as string[])) {
    const r = await checkPromoUsdt(ref.slice(PROMO_USDT_PREFIX.length)).catch(() => null);
    if (r?.first && r.order) { n++; await notifyPromoOwner(r.order, promoPaidMessage(r.order, r.until)); }
  }
  return n;
}
