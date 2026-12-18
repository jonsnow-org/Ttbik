/**
 * Proof-of-payment ledger for the site's own products (owner, 2026-12-15: «راجع كيف دفع المستخدم وأين ذهبت الأموال»).
 * Finding that started it: a paid banner (ADV-2026-ULUWQXUB, $15) was marked PAID but the database kept NO record of HOW it was paid (the payment method only went into a
 * Telegram message to the owner), the on-chain request for it was still OPEN with no transaction, and the owner's TRON wallet has never received a transfer.
 * From now on every «paid» transition writes one row here: which method, which proof (transaction hash / NOWPayments payment id / Telegram charge id) and where the money sits.
 *
 *   usdt_chain  : straight to the owner's own wallet (non-custodial) — proof = transaction hash, verified on-chain by chainDeposits
 *   nowpayments : settles in the owner's NOWPayments account; reaches a wallet only if "outcome wallet / auto-withdrawal" is set in its dashboard — proof = payment id
 *   stars       : Telegram Stars on the site bot's balance (withdrawn by hand from Telegram, after Telegram's hold) — proof = charge id
 *   admin_manual: a person pressed «confirm paid»: NO proof, shown as unproven
 */
import { prisma } from "@/lib/prisma";

export type PayVia = "usdt_chain" | "nowpayments" | "stars" | "admin_manual";
export const WHERE_MONEY_SITS: Record<PayVia, string> = {
  usdt_chain: "محفظتك USDT مباشرة (غير مُودَعة عند طرف ثالث)",
  nowpayments: "حساب NOWPayments؛ يصل محفظتك فقط إن فعّلت «محفظة الإخراج / السحب التلقائي» في لوحة NOWPayments",
  stars: "رصيد نجوم بوت الموقع في تيليجرام؛ يُسحب يدويًا من تيليجرام بعد فترة الاحتجاز",
  admin_manual: "غير معروف: ضغط شخص «تأكيد الدفع» دون إثبات",
};
export function viaOf(label: string): PayVia {
  const l = String(label || "").toLowerCase();
  if (/usdt|trc20|chain/.test(l)) return "usdt_chain";
  if (/now ?payments|ipn/.test(l)) return "nowpayments";
  if (/stars|⭐/.test(l)) return "stars";
  return "admin_manual";
}

let ready: Promise<void> | null = null;
function ensure(): Promise<void> {
  if (!ready) ready = (async () => {
    await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS payment_log (id BIGSERIAL PRIMARY KEY, product TEXT NOT NULL, ref TEXT NOT NULL, usd DOUBLE PRECISION NOT NULL, via TEXT NOT NULL, proof TEXT, at TIMESTAMPTZ NOT NULL DEFAULT now())`);
    await prisma.$executeRawUnsafe(`CREATE UNIQUE INDEX IF NOT EXISTS payment_log_ref ON payment_log (product, ref)`);
    await prisma.$executeRawUnsafe(`ALTER TABLE payment_log ENABLE ROW LEVEL SECURITY`).catch(() => null);
  })().catch((e) => { ready = null; throw e; });
  return ready;
}
/** One row per (product, ref); a repeated delivery changes nothing. Never throws: the payment flow must not break because the log failed. */
export async function logPayment(product: string, ref: string, usd: number, via: PayVia, proof?: string | null): Promise<void> {
  try {
    await ensure();
    await prisma.$executeRaw`INSERT INTO payment_log (product, ref, usd, via, proof) VALUES (${product}, ${ref}, ${usd}, ${via}, ${proof ? String(proof).slice(0, 120) : null}) ON CONFLICT (product, ref) DO NOTHING`;
  } catch { /* best effort */ }
}

export type MoneySummary = { days: number; byVia: { via: PayVia; count: number; usd: number; unproven: number; whereItSits: string }[]; unprovenRefs: { product: string; ref: string; usd: number }[]; paidWithoutRecord: { code: string; usd: number }[] };
/** What came in, by method, and which «PAID» banners have no proof row (the gap found on 2026-12-15). */
export async function moneySummary(days = 30): Promise<MoneySummary> {
  await ensure();
  const since = new Date(Date.now() - days * 86400000);
  const rows = await prisma.$queryRaw<{ via: PayVia; n: bigint; usd: number; unproven: bigint }[]>`SELECT via, count(*) n, coalesce(sum(usd),0) usd, count(*) FILTER (WHERE proof IS NULL) unproven FROM payment_log WHERE at >= ${since} GROUP BY via`;
  const unprovenRefs = await prisma.$queryRaw<{ product: string; ref: string; usd: number }[]>`SELECT product, ref, usd FROM payment_log WHERE at >= ${since} AND proof IS NULL ORDER BY at DESC LIMIT 20`;
  const banners = await prisma.siteBannerAd.findMany({ where: { paymentStatus: "PAID", createdAt: { gte: since } }, select: { reservationCode: true, totalPrice: true } });
  const logged = new Set((await prisma.$queryRaw<{ ref: string }[]>`SELECT ref FROM payment_log WHERE product = 'banner'`).map((r) => r.ref));
  return {
    days,
    byVia: rows.map((r) => ({ via: r.via, count: Number(r.n), usd: Math.round(Number(r.usd) * 100) / 100, unproven: Number(r.unproven), whereItSits: WHERE_MONEY_SITS[r.via] })),
    unprovenRefs,
    paidWithoutRecord: banners.filter((b) => !logged.has(b.reservationCode)).map((b) => ({ code: b.reservationCode, usd: b.totalPrice })),
  };
}
