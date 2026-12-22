/**
 * Proof-of-payment ledger for the site's own products.
 * Each «paid» transition records the method and proof where the provider exposes one.
 * The payment provider wallet itself is queried separately; this ledger is not a wallet balance.
 */
import { prisma } from "@/lib/prisma";

export type PayVia = "usdt_chain" | "nowpayments" | "stars" | "admin_manual";
export const WHERE_MONEY_SITS: Record<PayVia, string> = {
  usdt_chain: "محفظتك USDT مباشرة على شبكة TRC20؛ إثباتها رقم المعاملة على السلسلة.",
  nowpayments: "افتراضياً تُوجَّه المدفوعات إلى محفظة Payout Wallet المحددة في إعداد NOWPayments؛ أما خدمة Custody الاختيارية فتُبقي الرصيد داخل حساب NOWPayments ويحتاج سحبها إلى إجراء من لوحة الحساب.",
  stars: "رصيد نجوم بوت الموقع داخل تيليجرام؛ يستطيع مالك البوت طلب رابط سحب عبر Fragment إلى محفظة TON عند إتاحة السحب واستيفاء الحد الأدنى.",
  admin_manual: "غير مثبت في سجل الدفع: تم تأكيده إدارياً دون مرجع معاملة أو إثبات مرفق.",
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
    await prisma.$executeRawUnsafe(\`CREATE TABLE IF NOT EXISTS payment_log (id BIGSERIAL PRIMARY KEY, product TEXT NOT NULL, ref TEXT NOT NULL, usd DOUBLE PRECISION NOT NULL, via TEXT NOT NULL, proof TEXT, at TIMESTAMPTZ NOT NULL DEFAULT now())\`);
    await prisma.$executeRawUnsafe(\`CREATE UNIQUE INDEX IF NOT EXISTS payment_log_ref ON payment_log (product, ref)\`);
    await prisma.$executeRawUnsafe(\`ALTER TABLE payment_log ENABLE ROW LEVEL SECURITY\`).catch(() => null);
  })().catch((e) => { ready = null; throw e; });
  return ready;
}
/** One row per (product, ref); a repeated delivery changes nothing. */
export async function logPayment(product: string, ref: string, usd: number, via: PayVia, proof?: string | null): Promise<void> {
  try {
    await ensure();
    await prisma.$executeRaw\`INSERT INTO payment_log (product, ref, usd, via, proof) VALUES (\${product}, \${ref}, \${usd}, \${via}, \${proof ? String(proof).slice(0, 120) : null}) ON CONFLICT (product, ref) DO NOTHING\`;
  } catch { /* the payment flow must not break because its side ledger failed */ }
}

export type MoneySummary = {
  days: number;
  byVia: { via: PayVia; count: number; usd: number; unproven: number; whereItSits: string }[];
  unprovenRefs: { product: string; ref: string; usd: number }[];
  paidWithoutRecord: { code: string; usd: number }[];
};
/** Collected payment records by method, plus paid banners with no matching proof row. */
export async function moneySummary(days = 30): Promise<MoneySummary> {
  await ensure();
  const since = new Date(Date.now() - days * 86400000);
  const rows = await prisma.$queryRaw<{ via: PayVia; n: bigint; usd: number; unproven: bigint }[]>\`SELECT via, count(*) n, coalesce(sum(usd),0) usd, count(*) FILTER (WHERE proof IS NULL) unproven FROM payment_log WHERE at >= \${since} GROUP BY via\`;
  const unprovenRefs = await prisma.$queryRaw<{ product: string; ref: string; usd: number }[]>\`SELECT product, ref, usd FROM payment_log WHERE at >= \${since} AND proof IS NULL ORDER BY at DESC LIMIT 20\`;
  const banners = await prisma.siteBannerAd.findMany({ where: { paymentStatus: "PAID", createdAt: { gte: since } }, select: { reservationCode: true, totalPrice: true } });
  const logged = new Set((await prisma.$queryRaw<{ ref: string }[]>\`SELECT ref FROM payment_log WHERE product = 'banner'\`).map((r) => r.ref));
  return {
    days,
    byVia: rows.map((r) => ({ via: r.via, count: Number(r.n), usd: Math.round(Number(r.usd) * 100) / 100, unproven: Number(r.unproven), whereItSits: WHERE_MONEY_SITS[r.via] })),
    unprovenRefs,
    paidWithoutRecord: banners.filter((b) => !logged.has(b.reservationCode)).map((b) => ({ code: b.reservationCode, usd: b.totalPrice })),
  };
}
