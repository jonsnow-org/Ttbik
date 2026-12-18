/**
 * Selling and renewing bots from our templates (owner, 2026-12-15: "anyone can buy a standalone bot or activate a bot on our templates for $100 or less, for periods").
 *
 *   catalog  : every template that may be sold, in two tiers (basic / pro) with plain Arabic names
 *   plans    : monthly, quarterly, yearly, and — for pro templates only — lifetime ("لمدة غير محدودة"); the highest price is $99 (under the owner's $100 ceiling)
 *   order    : tpl_orders row (PENDING → PAID); paid by USDT (exact amount, matched on-chain), Telegram Stars or NOWPayments, like every other product here
 *   code     : minted when the order is paid, redeemed once on /bots with the buyer's Telegram id (src/app/api/bots/deploy/route.ts), which creates the bot
 *   license  : bot_license row (bot_id, template, plan, expires_at). Only bots WITH a license row can expire; the owner's own bots have none and never do.
 *   renewal  : a PAID order that carries a bot_id extends that license (from the later of now and the current end) instead of minting a code.
 *   expiry   : reminders 7/3/1 days before, then a 3-day grace; after it the bot answers with a renewal message only (src/app/api/telegram/[botId]/route.ts).
 * Tables are created on first use (prisma/migration_template_sales.sql creates them ahead of time).
 */
import crypto from "crypto";
import { prisma } from "@/lib/prisma";
import { logPayment, viaOf } from "@/lib/moneyLog";

import { CATALOG, GRACE_DAYS, MAX_PRICE_USD, PLAN_DAYS, PLAN_LABEL, TPL_ORDER_PREFIX, TPL_STARS_PREFIX, TPL_USDT_PREFIX, catalogItem, catalogText, isSellable, licenseState, nextExpiry, planPrice, plansFor, type LicenseState, type PlanKey } from "@/lib/templateCatalog";
export * from "@/lib/templateCatalog";

let ready: Promise<void> | null = null;
export function ensureTplTables(): Promise<void> {
  if (!ready) ready = (async () => {
    await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS tpl_orders (id TEXT PRIMARY KEY, buyer_id TEXT NOT NULL, template TEXT NOT NULL, plan TEXT NOT NULL, usd DOUBLE PRECISION NOT NULL, bot_id TEXT, status TEXT NOT NULL DEFAULT 'PENDING', code TEXT UNIQUE, via TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), paid_at TIMESTAMPTZ, redeemed_bot TEXT)`);
    await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS bot_license (bot_id TEXT PRIMARY KEY, template TEXT NOT NULL, plan TEXT NOT NULL, owner_id TEXT NOT NULL, expires_at TIMESTAMPTZ, reminded INT NOT NULL DEFAULT 0, notified_expired BOOLEAN NOT NULL DEFAULT false, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    await prisma.$executeRawUnsafe(`ALTER TABLE tpl_orders ENABLE ROW LEVEL SECURITY`).catch(() => null);
    await prisma.$executeRawUnsafe(`ALTER TABLE bot_license ENABLE ROW LEVEL SECURITY`).catch(() => null);
  })().catch((e) => { ready = null; throw e; });
  return ready;
}

export type OrderRow = { id: string; buyer_id: string; template: string; plan: string; usd: number; bot_id: string | null; status: string; code: string | null };
export async function createOrder(buyerId: string, template: string, plan: string, botId: string | null = null): Promise<OrderRow | null> {
  const usd = planPrice(template, plan);
  if (usd === null || usd > MAX_PRICE_USD) return null;
  await ensureTplTables();
  const open = await prisma.$queryRaw<OrderRow[]>`SELECT * FROM tpl_orders WHERE buyer_id = ${buyerId} AND template = ${template} AND plan = ${plan} AND status = 'PENDING' AND COALESCE(bot_id,'') = ${botId || ""} ORDER BY created_at DESC LIMIT 1`;
  if (open[0]) return open[0];
  const id = crypto.randomUUID();
  await prisma.$executeRaw`INSERT INTO tpl_orders (id, buyer_id, template, plan, usd, bot_id) VALUES (${id}, ${buyerId}, ${template}, ${plan}, ${usd}, ${botId})`;
  return { id, buyer_id: buyerId, template, plan, usd, bot_id: botId, status: "PENDING", code: null };
}
export async function orderById(id: string): Promise<OrderRow | null> {
  await ensureTplTables();
  const r = await prisma.$queryRaw<OrderRow[]>`SELECT * FROM tpl_orders WHERE id = ${id}`.catch(() => []);
  return r[0] || null;
}
const newCode = () => "T" + crypto.randomBytes(6).toString("hex").toUpperCase();

/** The one "paid" transition. A new-bot order mints a code; a renewal order extends the license. `first` is true exactly once. */
export async function markOrderPaid(id: string, via: string, db: any = prisma): Promise<{ first: boolean; order: OrderRow | null; code: string | null; expiresAt: Date | null }> {
  await ensureTplTables();
  const o = (await db.$queryRaw`SELECT * FROM tpl_orders WHERE id = ${id}`)[0] as OrderRow | undefined;
  if (!o) return { first: false, order: null, code: null, expiresAt: null };
  const code = o.bot_id ? null : newCode();
  const moved = Number(await db.$executeRaw`UPDATE tpl_orders SET status = 'PAID', paid_at = now(), via = ${via.slice(0, 160)}, code = ${code} WHERE id = ${id} AND status = 'PENDING'`);
  if (moved !== 1) return { first: false, order: o, code: o.code, expiresAt: null };
  let expiresAt: Date | null = null;
  if (o.bot_id) {
    const cur = (await db.$queryRaw`SELECT expires_at FROM bot_license WHERE bot_id = ${o.bot_id}`)[0] as { expires_at: Date | null } | undefined;
    expiresAt = nextExpiry(o.plan as PlanKey, new Date(), cur?.expires_at ?? null);
    await db.$executeRaw`UPDATE bot_license SET plan = ${o.plan}, expires_at = ${expiresAt}, reminded = 0, notified_expired = false, updated_at = now() WHERE bot_id = ${o.bot_id}`;
  }
  await logPayment("template", id, o.usd, viaOf(via), via);
  return { first: true, order: { ...o, status: "PAID", code }, code, expiresAt };
}

export function tplCodeMessage(code: string, buyerId: string, site: string, o: { template: string; plan: string }): string {
  const c = catalogItem(o.template);
  return [
    `✅ كود تفعيل «${c?.title || o.template}» (${PLAN_LABEL[o.plan as PlanKey] || o.plan}):`, code, "",
    "خطوات التفعيل:", "1. أنشئ بوتًا جديدًا عبر @BotFather وانسخ التوكن.",
    `2. افتح: ${site.replace(/\/$/, "")}/bots واختر هذا القالب.`, `3. ضع التوكن وآيديك (${buyerId}) وكود التفعيل، ثم «تفعيل البوت».`,
    "", `الكود يُستعمل مرة واحدة. للتجديد لاحقًا اكتب /renew هنا.`,
  ].join("\n");
}

/** Redeems a template code on /bots: valid only for the buyer, the same template, once. Returns the order to grant after the bot row exists. */
export async function checkCode(code: string, ownerId: string, template: string): Promise<{ ok: true; order: OrderRow } | { ok: false; error: string }> {
  await ensureTplTables();
  const r = await prisma.$queryRaw<OrderRow[]>`SELECT * FROM tpl_orders WHERE code = ${code}`.catch(() => []);
  const o = r[0];
  if (!o || o.status !== "PAID") return { ok: false, error: "كود التفعيل غير صالح." };
  if (o.buyer_id !== ownerId) return { ok: false, error: "كود التفعيل غير مطابق لآيدي المالك المُدخل." };
  if (o.template !== template) return { ok: false, error: `هذا الكود مخصّص لقالب آخر (${catalogItem(o.template)?.title || o.template}).` };
  return { ok: true, order: o };
}
/** After the bot row is created: mark the code used and open the license. */
export async function grantLicense(order: OrderRow, botId: string): Promise<{ ok: boolean; expiresAt: Date | null }> {
  const expiresAt = nextExpiry(order.plan as PlanKey, new Date(), null);
  const used = Number(await prisma.$executeRaw`UPDATE tpl_orders SET status = 'REDEEMED', redeemed_bot = ${botId} WHERE id = ${order.id} AND status = 'PAID'`);
  if (used !== 1) return { ok: false, expiresAt: null };
  await prisma.$executeRaw`INSERT INTO bot_license (bot_id, template, plan, owner_id, expires_at) VALUES (${botId}, ${order.template}, ${order.plan}, ${order.buyer_id}, ${expiresAt}) ON CONFLICT (bot_id) DO NOTHING`;
  return { ok: true, expiresAt };
}

const stateCache = new Map<string, { at: number; state: LicenseState; end: Date | null }>();
/** Used by the webhook on every update: 60 s cache, never throws, `none` for bots without a license (the owner's own bots). */
export async function botLicense(botId: string): Promise<{ state: LicenseState; end: Date | null }> {
  const hit = stateCache.get(botId);
  if (hit && Date.now() - hit.at < 60_000) return hit;
  try {
    await ensureTplTables();
    const r = await prisma.$queryRaw<{ expires_at: Date | null }[]>`SELECT expires_at FROM bot_license WHERE bot_id = ${botId}`;
    const v = { at: Date.now(), state: licenseState(r[0] || null), end: r[0]?.expires_at ?? null };
    stateCache.set(botId, v);
    return v;
  } catch { return { state: "none", end: null }; }
}
export const renewalMessage = (site: string) => `⏳ انتهى اشتراك هذا البوت. لتجديده افتح بوت الموقع واكتب /renew، أو ادخل ${site.replace(/\/$/, "")}/bots. بياناتك محفوظة وسيعود البوت فور التجديد.`;

// ---------- USDT (TRC20) ----------
export async function orderUsdtQuote(id: string) {
  const o = await orderById(id);
  if (!o) return null;
  const { usdtQuote } = await import("@/lib/payments/usdtOrders");
  return usdtQuote(`${TPL_USDT_PREFIX}${id}`, o.usd);
}
export async function checkOrderUsdt(id: string): Promise<{ first: boolean; order: OrderRow | null; code: string | null; expiresAt: Date | null }> {
  const o = await orderById(id);
  if (!o || o.status !== "PENDING") return { first: false, order: o, code: o?.code || null, expiresAt: null };
  const { usdtCheck } = await import("@/lib/payments/usdtOrders");
  let out: { first: boolean; order: OrderRow | null; code: string | null; expiresAt: Date | null } = { first: false, order: o, code: null, expiresAt: null };
  await usdtCheck(`${TPL_USDT_PREFIX}${id}`, async (tx: any, p: { hash: string }) => {
    out = await markOrderPaid(id, `USDT TRC20 ${p.hash.slice(0, 16)}`, tx);
    if (!out.first) throw new Error("not pending");
  });
  return out;
}

/** Cron: send the code / renewal notice for newly matched USDT orders, remind before expiry, tell the owner once after the grace. */
export async function sweepTemplateSales(notify: (chatId: string, text: string) => Promise<unknown>, site: string): Promise<{ paid: number; reminded: number; expired: number }> {
  await ensureTplTables();
  const out = { paid: 0, reminded: 0, expired: 0 };
  const { openPayers } = await import("@/lib/payments/usdtOrders");
  for (const ref of await openPayers(TPL_USDT_PREFIX).catch(() => [] as string[])) {
    const r = await checkOrderUsdt(ref.slice(TPL_USDT_PREFIX.length)).catch(() => null);
    if (r?.first && r.order) { out.paid++; await notify(r.order.buyer_id, r.code ? tplCodeMessage(r.code, r.order.buyer_id, site, r.order) : renewedMessage(r.order, r.expiresAt)).catch(() => null); }
  }
  const rows = await prisma.$queryRaw<{ bot_id: string; template: string; owner_id: string; expires_at: Date; reminded: number; notified_expired: boolean }[]>`SELECT bot_id, template, owner_id, expires_at, reminded, notified_expired FROM bot_license WHERE expires_at IS NOT NULL AND expires_at < now() + interval '8 days'`;
  for (const l of rows) {
    const days = (l.expires_at.getTime() - Date.now()) / 86400000;
    const title = catalogItem(l.template)?.title || l.template;
    const stage = days <= 1 && days > 0 ? 3 : days <= 3 && days > 1 ? 2 : days <= 7 && days > 3 ? 1 : 0;
    if (stage > l.reminded) {
      await prisma.$executeRaw`UPDATE bot_license SET reminded = ${stage} WHERE bot_id = ${l.bot_id}`;
      await notify(l.owner_id, `⏳ اشتراك بوتك «${title}» ينتهي خلال ${Math.max(1, Math.ceil(days))} يوم. للتجديد اكتب /renew هنا.`).catch(() => null);
      out.reminded++;
    } else if (days <= -GRACE_DAYS && !l.notified_expired) {
      await prisma.$executeRaw`UPDATE bot_license SET notified_expired = true WHERE bot_id = ${l.bot_id}`;
      await notify(l.owner_id, `⛔ انتهى اشتراك بوتك «${title}» وتوقف عن الرد. اكتب /renew لإعادته فورًا، وبياناتك محفوظة.`).catch(() => null);
      out.expired++;
    }
  }
  return out;
}
export const renewedMessage = (o: { template: string; plan: string }, end: Date | null) => `✅ تم تجديد «${catalogItem(o.template)?.title || o.template}» (${PLAN_LABEL[o.plan as PlanKey] || o.plan})${end ? ` حتى ${end.toISOString().slice(0, 10)}` : " بلا انتهاء"}.`;
