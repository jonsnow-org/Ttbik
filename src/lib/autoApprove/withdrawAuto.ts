/**
 * Withdrawals decided without the owner (owner 2026-12-17). Before, every request waited for «موافقة <id>» / «رفض <id>».
 * Now a deterministic rule set decides right after the request (and the cron re-runs it for anything waiting):
 *   reject  (balance refunded at once, the member is told why): an address that is neither TON nor TRON, a multi-account flag.
 *   wait    (automatic, no person): above the audit threshold the request rests 24 h first; per-member and platform 24 h caps.
 *   pay     TON address + configured hot wallet: sent automatically; a send with an uncertain result is settled from the wallet's own
 *           history (never paid twice) and otherwise retried.
 *   approve TRC20 address: approved by the rules, but there is no TRON signing wallet on the platform, so the transfer itself is the
 *           one step left to the owner (he gets the exact amount/address; «موافقة <id>» then marks it paid).
 */
import { prisma } from "@/lib/prisma";
import { logDecision } from "@/lib/autoApprove/audit";
import { claimWithdrawal, rejectWithdrawal } from "@/lib/ledgerGuards";

export const AUTO_AUDIT_THRESHOLD = 20;
export const AUDIT_HOLD_MS = 24 * 3600_000;
export const USER_DAILY_CAP = Number(process.env.AUTO_PAYOUT_USER_DAILY_USD || 100);
export const PLATFORM_DAILY_CAP = Number(process.env.AUTO_PAYOUT_DAILY_USD || 300);

export type WithdrawFacts = {
  amount: number;
  destination: string;
  isTon: boolean;
  multiAccountFlag: boolean;
  requestAgeMs: number;
  userPaid24h: number;
  platformPaid24h: number;
  tonConfigured: boolean;
};
export type WithdrawDecision = { action: "reject" | "wait" | "pay_ton" | "approve_manual_trc20"; reasons: string[] };

const TRON_RE = /^T[1-9A-HJ-NP-Za-km-z]{33}$/;

/** Pure rules (unit-tested). */
export function decideWithdrawal(f: WithdrawFacts): WithdrawDecision {
  const dest = String(f.destination || "").trim();
  const isTron = TRON_RE.test(dest);
  if (!f.isTon && !isTron) return { action: "reject", reasons: ["عنوان المحفظة غير صالح: أرسل عنوان TON أو USDT-TRC20 صحيحاً"] };
  if (!(f.amount > 0)) return { action: "reject", reasons: ["مبلغ غير صالح"] };
  if (f.multiAccountFlag) return { action: "reject", reasons: ["الحساب مرتبط بجهاز تستخدمه حسابات متعددة؛ السحب غير متاح لهذا الحساب"] };
  if (f.amount > AUTO_AUDIT_THRESHOLD && f.requestAgeMs < AUDIT_HOLD_MS) return { action: "wait", reasons: [`مبلغ أكبر من ${AUTO_AUDIT_THRESHOLD}$: فترة تدقيق آلية 24 ساعة`] };
  if (f.userPaid24h + f.amount > USER_DAILY_CAP) return { action: "wait", reasons: [`تجاوز الحد اليومي للعضو (${USER_DAILY_CAP}$)؛ يُنفَّذ تلقائياً عند توفر الحد`] };
  if (f.platformPaid24h + f.amount > PLATFORM_DAILY_CAP) return { action: "wait", reasons: ["تجاوز سقف السحب اليومي للمنصة؛ يُنفَّذ تلقائياً في الدورة التالية"] };
  if (f.isTon && f.tonConfigured) return { action: "pay_ton", reasons: [] };
  if (f.isTon) return { action: "wait", reasons: ["محفظة الإرسال الآلي على TON غير مهيأة بعد"] };
  return { action: "approve_manual_trc20", reasons: ["مقبول آلياً؛ التحويل على TRC20 يتطلب محفظة إرسال TRON غير متوفرة في المنصة"] };
}

let payoutsReady: Promise<unknown> | null = null;
function ensurePayouts() {
  if (!payoutsReady) {
    payoutsReady = (async () => {
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS auto_payouts (tx_id TEXT PRIMARY KEY, dest TEXT NOT NULL, amount_ton DOUBLE PRECISION NOT NULL, open_status TEXT NOT NULL, started_at TIMESTAMPTZ NOT NULL DEFAULT now(), done_at TIMESTAMPTZ)`);
      await prisma.$executeRawUnsafe(`ALTER TABLE auto_payouts ENABLE ROW LEVEL SECURITY`).catch(() => null);
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS auto_withdraw_notes (tx_id TEXT PRIMARY KEY, action TEXT NOT NULL, at TIMESTAMPTZ NOT NULL DEFAULT now())`);
      await prisma.$executeRawUnsafe(`ALTER TABLE auto_withdraw_notes ENABLE ROW LEVEL SECURITY`).catch(() => null);
    })().catch((e) => { payoutsReady = null; throw e; });
  }
  return payoutsReady;
}

export type Notify = { user?: (userId: string, text: string) => Promise<unknown>; owner?: (text: string) => Promise<unknown> };
const OPEN = ["PENDING", "PENDING_AUDIT"];
const short = (id: string) => id.slice(-6);

/** true the first time this action is noted for this request (so a member/owner message is sent once, not every cron run). */
async function firstNote(txId: string, action: string): Promise<boolean> {
  await ensurePayouts();
  const n = await prisma.$executeRawUnsafe(`INSERT INTO auto_withdraw_notes (tx_id, action) VALUES ($1, $2) ON CONFLICT (tx_id) DO UPDATE SET action = $2, at = now() WHERE auto_withdraw_notes.action <> $2`, txId, action);
  return Number(n) > 0;
}

export async function autoProcessWithdrawal(txId: string, notify: Notify = {}): Promise<WithdrawDecision["action"] | "skipped" | "paid" | "retry"> {
  const tx = await prisma.transaction.findUnique({ where: { id: txId } });
  if (!tx || !OPEN.includes(tx.status) || !["WITHDRAWAL", "OWNER_WITHDRAWAL"].includes(tx.type)) return "skipped";
  const ton = await import("@/services/ton-service");
  const since = new Date(Date.now() - 24 * 3600_000);
  const [user, userPaid, platformPaid] = await Promise.all([
    prisma.user.findUnique({ where: { id: tx.userId }, select: { multiAccountFlag: true } }).catch(() => null),
    prisma.transaction.aggregate({ where: { userId: tx.userId, type: { in: ["WITHDRAWAL", "OWNER_WITHDRAWAL"] }, status: "COMPLETED", created_at: { gte: since } }, _sum: { amount: true } }),
    prisma.transaction.aggregate({ where: { type: { in: ["WITHDRAWAL", "OWNER_WITHDRAWAL"] }, status: { in: ["COMPLETED", "PROCESSING"] }, created_at: { gte: since } }, _sum: { amount: true } }),
  ]);
  const amount = Number(tx.amount);
  const destination = String(tx.destination || "");
  const d = decideWithdrawal({
    amount, destination, isTon: !!destination && ton.isTonAddress(destination), multiAccountFlag: !!user?.multiAccountFlag,
    requestAgeMs: Date.now() - new Date(tx.created_at).getTime(), userPaid24h: Number(userPaid._sum.amount || 0), platformPaid24h: Number(platformPaid._sum.amount || 0),
    tonConfigured: ton.isNativeTonConfigured(),
  });
  const ref = tx.id;
  if (d.action === "reject") {
    const done = await rejectWithdrawal({ id: tx.id, userId: tx.userId, botId: tx.botId, type: tx.type, amount });
    if (!done) return "skipped";
    await logDecision({ bot: "ads", kind: "withdrawal", ref, verdict: "reject", reasons: d.reasons, meta: { amount, destination } });
    await notify.user?.(tx.userId, `❌ رُفض طلب السحب (${amount}$) تلقائياً: ${d.reasons.join("، ")}\nأُعيد المبلغ إلى رصيدك.`).catch(() => null);
    return "reject";
  }
  if (d.action === "wait") {
    if (await firstNote(tx.id, "wait:" + d.reasons[0])) await logDecision({ bot: "ads", kind: "withdrawal", ref, verdict: "retry", reasons: d.reasons, meta: { amount } });
    return "wait";
  }
  if (d.action === "approve_manual_trc20") {
    if (await firstNote(tx.id, "approve_manual")) {
      await logDecision({ bot: "ads", kind: "withdrawal", ref, verdict: "approve", reasons: d.reasons, meta: { amount, destination, network: "TRC20" } });
      await notify.owner?.(`✅ سحب مقبول آلياً (قواعد السحب) — يلزم التحويل فقط:\nحوّل ${amount} USDT (TRC20) إلى:\n${destination}\nثم افتح «🏦 الخزينة» ← «💸 السحوبات» واضغط «✅ حوّلتُ #${short(tx.id)}»`).catch(() => null);
    }
    return "approve_manual_trc20";
  }
  // pay_ton: claim first (only one caller can move it out of its open status), remember the attempt, then send.
  await ensurePayouts();
  if (!(await claimWithdrawal(tx.id, tx.status, "PROCESSING"))) return "skipped";
  let amountTon: number;
  try { amountTon = await ton.usdToTon(amount); } catch {
    await prisma.transaction.updateMany({ where: { id: tx.id, status: "PROCESSING" }, data: { status: tx.status } });
    await logDecision({ bot: "ads", kind: "withdrawal", ref, verdict: "retry", reasons: ["تعذّر جلب سعر TON الآن"] });
    return "retry";
  }
  await prisma.$executeRawUnsafe(`INSERT INTO auto_payouts (tx_id, dest, amount_ton, open_status) VALUES ($1,$2,$3,$4) ON CONFLICT (tx_id) DO NOTHING`, tx.id, destination, amountTon, tx.status);
  try {
    await ton.sendTonWithdrawal(destination, amountTon);
  } catch (e) {
    // Uncertain: the transfer may have left. The request stays locked in PROCESSING; sweepWithdrawals settles it from the wallet history.
    await logDecision({ bot: "ads", kind: "withdrawal", ref, verdict: "retry", reasons: [`إرسال TON غير مؤكد: ${e instanceof Error ? e.message : e}`], meta: { amountTon } });
    return "retry";
  }
  await completeTonPayout(tx, amountTon, destination, notify);
  return "paid";
}

async function completeTonPayout(tx: { id: string; userId: string; amount: unknown }, amountTon: number, destination: string, notify: Notify) {
  await prisma.$transaction([
    prisma.transaction.updateMany({ where: { id: tx.id, status: "PROCESSING" }, data: { status: "COMPLETED" } }),
    prisma.tonTransaction.create({ data: { userId: tx.userId, type: "WITHDRAWAL", amountTon, usdValue: Number(tx.amount), txHash: `withdraw_${tx.id}`, toAddress: destination, status: "COMPLETED" } }),
  ]).catch((e) => console.error("[auto withdrawal] sent but not recorded", tx.id, e));
  await prisma.$executeRawUnsafe(`UPDATE auto_payouts SET done_at = now() WHERE tx_id = $1`, tx.id).catch(() => null);
  await logDecision({ bot: "ads", kind: "withdrawal", ref: tx.id, verdict: "approve", reasons: ["أُرسل آلياً على TON"], meta: { amountTon, destination } });
  await notify.user?.(tx.userId, `✅ تم تحويل سحبك تلقائياً: ${amountTon.toFixed(4)} TON (≈ ${Number(tx.amount)}$) إلى ${destination}`).catch(() => null);
}

/** Cron: every open request is (re)decided; uncertain TON sends are settled from the wallet history, never paid twice. */
export async function sweepWithdrawals(notify: Notify = {}): Promise<{ decided: number; settled: number; released: number }> {
  const out = { decided: 0, settled: 0, released: 0 };
  await ensurePayouts();
  const ton = await import("@/services/ton-service");
  const uncertain = await prisma.$queryRawUnsafe<{ tx_id: string; dest: string; amount_ton: number; open_status: string; started_at: Date }[]>(
    `SELECT p.tx_id, p.dest, p.amount_ton, p.open_status, p.started_at FROM auto_payouts p JOIN "Transaction" t ON t.id = p.tx_id WHERE p.done_at IS NULL AND t.status = 'PROCESSING' AND p.started_at < now() - interval '3 minutes' LIMIT 10`,
  ).catch(() => []);
  for (const u of uncertain) {
    const sent = await ton.findHotWalletTransfer(u.dest, Number(u.amount_ton), new Date(u.started_at).getTime());
    if (sent === true) {
      const tx = await prisma.transaction.findUnique({ where: { id: u.tx_id } });
      if (tx) { await completeTonPayout(tx, Number(u.amount_ton), u.dest, notify); out.settled++; }
    } else if (sent === false && Date.now() - new Date(u.started_at).getTime() > 10 * 60_000) {
      // Not in the wallet's history 10 minutes later: it never left. Reopen it so the next run pays it.
      await prisma.$executeRawUnsafe(`DELETE FROM auto_payouts WHERE tx_id = $1 AND done_at IS NULL`, u.tx_id);
      await prisma.transaction.updateMany({ where: { id: u.tx_id, status: "PROCESSING" }, data: { status: u.open_status } });
      out.released++;
    }
  }
  const open = await prisma.transaction.findMany({ where: { status: { in: OPEN }, type: { in: ["WITHDRAWAL", "OWNER_WITHDRAWAL"] } }, orderBy: { created_at: "asc" }, take: 20, select: { id: true } });
  for (const o of open) {
    const r = await autoProcessWithdrawal(o.id, notify).catch(() => "retry" as const);
    if (r !== "skipped" && r !== "wait" && r !== "approve_manual_trc20") out.decided++;
  }
  return out;
}
