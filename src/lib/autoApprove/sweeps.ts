/**
 * One cron step that finishes every automatic decision left open (owner 2026-12-17): USDT orders (the media bot's premium and the
 * other paid services) whose transfer was still confirming, legacy bot purchases, withdrawals waiting for their automatic hold,
 * and the dating bot's photo re-checks. Called by /api/cron/auto-money (several times a day). Every step is idempotent.
 */
import { logDecision } from "@/lib/autoApprove/audit";
import { checkTrc20Transfer, claimChainTx } from "@/lib/usdtVerify";

/** Pending USDT orders: approve once the chain confirms; refuse with the reason when the transfer can never match. */
export async function sweepPendingUsdtOrders(): Promise<{ approved: number; rejected: number; pending: number }> {
  const out = { approved: 0, rejected: 0, pending: 0 };
  const { supabaseAdmin } = await import("@/lib/supabase");
  const { decideOrder, usdtHashAlreadyUsed } = await import("@/lib/orders");
  const { usdtAddress, usdtNetwork } = await import("@/lib/usdtWallet");
  const { usdtAutoVerifySupported } = await import("@/lib/usdtVerify");
  const to = usdtAddress();
  if (!to || !usdtAutoVerifySupported(usdtNetwork())) return out;
  const db = supabaseAdmin();
  const since = new Date(Date.now() - 14 * 24 * 3600_000).toISOString();
  const { data } = await db.from("orders").select("id, order_code, transfer_reference, amount_usd, created_at").eq("status", "pending").eq("payment_method", "usdt").gte("created_at", since).order("created_at", { ascending: true }).limit(15);
  for (const o of (data || []) as { id: string; order_code: string; transfer_reference: string | null; amount_usd: number; created_at: string }[]) {
    const hash = String(o.transfer_reference || "").trim().toLowerCase().replace(/^0x/, "");
    const ageMs = Date.now() - new Date(o.created_at).getTime();
    const reject = async (reason: string) => {
      await decideOrder(o.id, "rejected", `رُفض تلقائياً: ${reason}. يمكنك إنشاء طلب جديد برقم العملية الصحيح.`).catch(() => null);
      await logDecision({ bot: "orders", kind: "usdt_order", ref: o.order_code, verdict: "reject", reasons: [reason] });
      out.rejected++;
    };
    if (!/^[0-9a-f]{64}$/.test(hash)) { await reject("المرجع ليس رقم عملية USDT-TRC20 صالحاً"); continue; }
    if (await usdtHashAlreadyUsed(hash, o.id)) { await reject("رقم العملية استُخدم لطلب آخر"); continue; }
    let c;
    try { c = await checkTrc20Transfer(hash, to, Number(o.amount_usd)); } catch { out.pending++; continue; }
    if (c.status === "pending") {
      if (!c.found && ageMs > 72 * 3600_000) await reject("لم يُعثر على التحويل على الشبكة خلال 72 ساعة");
      else out.pending++;
      continue;
    }
    if (c.status === "invalid") { await reject(c.reason); continue; }
    if (!(await claimChainTx(hash, "order", o.id))) { await reject("رقم العملية استُخدم لدفعة أخرى"); continue; }
    await decideOrder(o.id, "approved").catch(() => null);
    await logDecision({ bot: "orders", kind: "usdt_order", ref: o.order_code, verdict: "approve", reasons: ["تحقق على الشبكة"], meta: { amount: c.amount, confirmations: c.confirmations } });
    out.approved++;
  }
  return out;
}

async function sendVia(token: string, chatId: string, text: string) {
  const r = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ chat_id: chatId, text }), signal: AbortSignal.timeout(10000) });
  const j = await r.json().catch(() => null);
  if (!j?.ok) throw new Error("telegram send failed");
}

/**
 * Row-level security on every table of the public schema, by itself (owner 2026-12-23). Parts of the code create their tables the first time they run
 * (CREATE TABLE IF NOT EXISTS) and not all of them switch RLS on; 37 tables were found open on 2026-12-23. The app reaches the database as the table owner
 * (which bypasses RLS) and the REST roles (anon, authenticated) have no rights on these tables, so switching it on changes nothing for the app and adds the
 * second lock. Idempotent; at most once every 30 minutes per server instance.
 */
let lastRlsSweep = 0;
export async function sweepRowSecurity(force = false): Promise<{ enabled: number }> {
  if (!force && Date.now() - lastRlsSweep < 30 * 60_000) return { enabled: 0 };
  lastRlsSweep = Date.now();
  const { prisma } = await import("@/lib/prisma");
  const open = await prisma.$queryRaw<{ relname: string }[]>`SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r' AND NOT c.relrowsecurity`;
  let enabled = 0;
  for (const r of open) {
    if (!/^[A-Za-z0-9_]{1,63}$/.test(r.relname)) continue;   // only plain names (never interpolate anything else)
    try { await prisma.$executeRawUnsafe(`ALTER TABLE public."${r.relname}" ENABLE ROW LEVEL SECURITY`); enabled++; } catch { /* a table we do not own: leave it */ }
  }
  return { enabled };
}

export async function runAutoApprovalSweeps() {
  const step = async <T,>(f: () => Promise<T>) => f().catch((e) => ({ error: String(e?.message || e).slice(0, 120) }));
  const { prisma } = await import("@/lib/prisma");
  const { deliverBotCode } = await import("@/lib/botSalesChat");
  const { sendAdminNotice } = await import("@/lib/telegram");
  const orders = await step(sweepPendingUsdtOrders);
  const purchases = await step(async () => (await import("@/lib/adBotLogic")).sweepBotPurchases((buyer, text) => deliverBotCode(buyer, text)));
  const withdrawals = await step(async () => (await import("@/lib/autoApprove/withdrawAuto")).sweepWithdrawals({
    user: async (userId, text) => {
      const u = await prisma.user.findUnique({ where: { id: userId }, select: { botId: true } });
      const b = u?.botId ? await prisma.bot.findUnique({ where: { id: u.botId }, select: { token: true } }) : null;
      if (b?.token) return sendVia(b.token, userId, text);
      return deliverBotCode(userId, text);
    },
    owner: async (text) => (await import("@/lib/siteAds")).notifyAdminText(text, "withdrawal", "withdrawals"),
  }));
  const match = await step(async () => (await import("@/lib/autoApprove/matchAuto")).sweepMatchAuto());
  const rls = await step(() => sweepRowSecurity());
  return { orders, purchases, withdrawals, match, rls };
}
