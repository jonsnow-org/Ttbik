/**
 * What went through each bot's wallet, in exact numbers, read from that bot's own ledger (owner order 2026-12-23: «know the details and the size of the
 * payments in the bot precisely, without anything getting lost»). Read-only. Used by the marriage bot's «💰 المدفوعات» button and by the treasury of the
 * platform bot («💳 محافظ البوتات»).
 */
import { prisma } from "@/lib/prisma";

export type Ledger = "match" | "jobs" | "confession" | "adbot";
export const LEDGER_LABEL: Record<Ledger, string> = { match: "بوت الزواج", jobs: "بوت الوظائف والمتجر", confession: "بوت الاعترافات", adbot: "بوت الإعلانات والربح" };
/** Types that put money INTO a member's balance in each ledger; everything else in a ledger is a charge/purchase/hold/withdrawal. */
const CREDIT_TYPES: Record<Ledger, string[]> = { match: ["DEPOSIT", "MATCHMAKER_REFUND"], jobs: ["DEPOSIT", "ESCROW_RELEASE", "ESCROW_REFUND"], confession: ["DEPOSIT"], adbot: ["DEPOSIT", "TASK_REWARD", "AD_REFUND"] };

type Row = { type: string; currency: string; status: string; n: number; usd: number };
type Delegates = { tx: { groupBy: (a: unknown) => Promise<unknown[]> }; user: { aggregate: (a: unknown) => Promise<{ _sum: { balance: number | null }; _count: { _all: number } }>; count: (a: unknown) => Promise<number> } };
function delegates(l: Ledger): Delegates {
  const p = prisma as unknown as Record<string, Delegates["tx"] & Delegates["user"]>;
  return l === "match" ? { tx: p.matchTransaction, user: p.matchUser } : l === "jobs" ? { tx: p.jobsTransaction, user: p.jobsUser } : l === "confession" ? { tx: p.confessionTransaction, user: p.confessionUser } : { tx: p.transaction, user: p.user };
}
async function rows(l: Ledger, since?: Date): Promise<Row[]> {
  const g = (await delegates(l).tx.groupBy({ by: ["type", "currency", "status"], where: since ? { created_at: { gte: since } } : {}, _count: { _all: true }, _sum: { amount: true } })) as { type: string; currency: string; status: string; _count: { _all: number }; _sum: { amount: number | null } }[];
  return g.map((r) => ({ type: r.type, currency: r.currency, status: r.status, n: r._count._all, usd: Number(r._sum.amount || 0) }));
}
const usd = (n: number) => `$${(Math.round(n * 100) / 100).toFixed(2)}`;
const isCredit = (l: Ledger, type: string) => CREDIT_TYPES[l].includes(type);
const done = (r: Row) => r.status === "COMPLETED" || r.status === "RELEASED";

/** Pure summary of ledger rows (exported for tests). */
export function summarize(l: Ledger, all: Row[], d30: Row[], d7: Row[], d1: Row[], balance: { sum: number; holders: number; users: number }) {
  const dep = (rs: Row[]) => rs.filter((r) => r.type === "DEPOSIT" && done(r));
  const sum = (rs: Row[]) => rs.reduce((a, r) => a + r.usd, 0);
  const cnt = (rs: Row[]) => rs.reduce((a, r) => a + r.n, 0);
  const spent = all.filter((r) => !isCredit(l, r.type) && done(r));
  const byType = new Map<string, { n: number; usd: number }>();
  for (const r of spent) { const c = byType.get(r.type) || { n: 0, usd: 0 }; c.n += r.n; c.usd += r.usd; byType.set(r.type, c); }
  const credits = all.filter((r) => isCredit(l, r.type) && done(r));
  const expected = sum(credits) - sum(spent);
  return {
    deposits: { all: { n: cnt(dep(all)), usd: sum(dep(all)) }, d30: { n: cnt(dep(d30)), usd: sum(dep(d30)) }, d7: { n: cnt(dep(d7)), usd: sum(dep(d7)) }, d1: { n: cnt(dep(d1)), usd: sum(dep(d1)) } },
    byCurrency: [...new Set(dep(all).map((r) => r.currency))].map((c) => ({ currency: c, ...dep(all).filter((r) => r.currency === c).reduce((a, r) => ({ n: a.n + r.n, usd: a.usd + r.usd }), { n: 0, usd: 0 }) })),
    spent: [...byType.entries()].map(([type, v]) => ({ type, ...v })).sort((a, b) => b.usd - a.usd),
    spentTotal: sum(spent),
    notDone: all.filter((r) => !done(r)).map((r) => ({ type: r.type, status: r.status, n: r.n, usd: r.usd })),
    balance,
    expectedBalance: expected,
    gap: balance.sum - expected,
  };
}

export async function walletReport(l: Ledger): Promise<string> {
  const now = Date.now();
  const [all, d30, d7, d1, agg, holders] = await Promise.all([
    rows(l), rows(l, new Date(now - 30 * 86400000)), rows(l, new Date(now - 7 * 86400000)), rows(l, new Date(now - 86400000)),
    delegates(l).user.aggregate({ _sum: { balance: true }, _count: { _all: true } }),
    delegates(l).user.count({ where: { balance: { gt: 0 } } }),
  ]);
  const s = summarize(l, all, d30, d7, d1, { sum: Number(agg._sum.balance || 0), holders, users: agg._count._all });
  const L = [`💰 مدفوعات ${LEDGER_LABEL[l]}`, ""];
  L.push("الإيداعات (شحن الرصيد):");
  L.push(`• كل المدة: ${s.deposits.all.n} عملية · ${usd(s.deposits.all.usd)}`);
  L.push(`• آخر 30 يومًا: ${s.deposits.d30.n} · ${usd(s.deposits.d30.usd)}   • آخر 7 أيام: ${s.deposits.d7.n} · ${usd(s.deposits.d7.usd)}   • اليوم: ${s.deposits.d1.n} · ${usd(s.deposits.d1.usd)}`);
  if (s.byCurrency.length) L.push(`• حسب الوسيلة: ${s.byCurrency.map((c) => `${c.currency} ${c.n} (${usd(c.usd)})`).join("، ")}`);
  L.push("", `ما أُنفق من الأرصدة: ${usd(s.spentTotal)}`);
  L.push(...(s.spent.length ? s.spent.slice(0, 12).map((t) => `• ${t.type}: ${t.n} · ${usd(t.usd)}`) : ["• لا مشتريات بعد"]));
  if (s.notDone.length) L.push("", "غير مكتمل:", ...s.notDone.slice(0, 6).map((t) => `• ${t.type} (${t.status}): ${t.n} · ${usd(t.usd)}`));
  L.push("", `أرصدة الأعضاء الآن: ${usd(s.balance.sum)} عند ${s.balance.holders} عضوًا من ${s.balance.users}`);
  if (l === "match") {
    L.push(Math.abs(s.gap) < 0.01 ? "✅ الحساب يتطابق: الإيداعات − المشتريات + الاستردادات = الأرصدة" : `⚠️ فرق ${usd(s.gap)} بين الأرصدة (${usd(s.balance.sum)}) والمتوقَّع من السجل (${usd(s.expectedBalance)}): قد يعود إلى مكافآت أو تعديل يدوي، وإلا فراجع السجل.`);
  }
  L.push("", "للتحقق من وصول النجوم نفسها: @BotFather ← هذا البوت ← Balance، وقارنه بمجموع الإيداعات أعلاه (100 نجمة = 1$).");
  return L.join("\n");
}

/** One compact line per ledger for the treasury. */
export async function walletsOverview(): Promise<string> {
  const out: string[] = ["💳 محافظ البوتات (من سجل كل بوت)", ""];
  for (const l of ["match", "jobs", "confession", "adbot"] as Ledger[]) {
    try {
      const all = await rows(l);
      const [agg, holders] = await Promise.all([delegates(l).user.aggregate({ _sum: { balance: true }, _count: { _all: true } }), delegates(l).user.count({ where: { balance: { gt: 0 } } })]);
      const s = summarize(l, all, [], [], [], { sum: Number(agg._sum.balance || 0), holders, users: agg._count._all });
      out.push(`• ${LEDGER_LABEL[l]}: إيداعات ${s.deposits.all.n} (${usd(s.deposits.all.usd)}) · مشتريات ${usd(s.spentTotal)} · أرصدة ${usd(s.balance.sum)} عند ${holders}`);
    } catch { out.push(`• ${LEDGER_LABEL[l]}: تعذّرت القراءة`); }
  }
  out.push("", "تفاصيل بوت الزواج: زر «💰 المدفوعات» في لوحة مالكه. الأرصدة داخلية؛ لا تعني مالًا على السلسلة.");
  return out.join("\n");
}
