/**
 * «الخزينة»: the owner's control of all money, inside the platform bot's chat (@Admen10bot). A message with buttons that edits itself:
 * home, proven payments by method, the fixed addresses, open payment requests, banners, automation rules. Read-only: no keys, no transfers.
 * Pure text + keyboard builders here; the bot route only sends them (src/app/api/ads/telegram/route.ts).
 */
import { prisma } from "@/lib/prisma";
import { moneySummary } from "@/lib/moneyLog";
import { OWNER_DOGE, OWNER_TON_RECEIVE, OWNER_USDT_TRC20 } from "@/lib/usdtWallet";
import { AUTO_AUDIT_THRESHOLD, PLATFORM_DAILY_CAP, USER_DAILY_CAP } from "@/lib/autoApprove/withdrawAuto";

export const TREASURY_BUTTON = "🏦 الخزينة";
export const TREASURY_SECTIONS = ["home", "paid", "addr", "open", "banners", "auto"] as const;
export type TreasurySection = (typeof TREASURY_SECTIONS)[number];
export type TgKeyboard = { inline_keyboard: { text: string; callback_data: string }[][] };

export const ADDRESSES = [
  { coin: "USDT (TRC20)", address: OWNER_USDT_TRC20 },
  { coin: "TRX", address: OWNER_USDT_TRC20 },
  { coin: "DOGE", address: OWNER_DOGE },
  { coin: "TON", address: OWNER_TON_RECEIVE },
] as const;

export const isTreasurySection = (s: string): s is TreasurySection => (TREASURY_SECTIONS as readonly string[]).includes(s);
const usd = (n: number) => `$${(Math.round(Number(n || 0) * 100) / 100).toFixed(2)}`;

export function treasuryKeyboard(current: TreasurySection): TgKeyboard {
  const b = (text: string, s: TreasurySection) => ({ text: (current === s ? "• " : "") + text, callback_data: `tr:${s}` });
  return {
    inline_keyboard: [
      [b("🧾 المدفوعات", "paid"), b("🏷 العناوين", "addr")],
      [b("⏳ الطلبات المفتوحة", "open"), b("🖼 البانرات", "banners")],
      [b("⚙️ الأتمتة", "auto"), b("🔄 تحديث", current)],
      ...(current === "home" ? [] : [[b("⬅️ الرئيسية", "home")]]),
    ],
  };
}

type OpenRow = { chain: string; usd: number; expires_at: Date };

export async function treasuryText(section: TreasurySection): Promise<string> {
  if (section === "addr") {
    return ["🏷 العناوين الثابتة لاستلام كل المبيعات", "", ...ADDRESSES.map((a) => `${a.coin}\n${a.address}`), "", "كلها في محفظتك NC wallet. لا عنوان آخر يُعرض لأي عميل."].join("\n");
  }
  if (section === "auto") {
    return [
      "⚙️ ما يعمل آليًا (بلا تدخلك)",
      "",
      "• استلام USDT/TRX/DOGE/TON: مطابقة المبلغ الفريد على السلسلة.",
      "• البانر: فحص آلي بعد الدفع (الرابط، الاحتيال، صورة البانر)؛ يُفعَّل أو يُرفض مع استرداد، أو يُمهَل 24 ساعة.",
      "• السحوبات: تُقبل آليًا حتى " + usd(USER_DAILY_CAP) + " للمستخدم و" + usd(PLATFORM_DAILY_CAP) + " في اليوم؛ ما فوق " + usd(AUTO_AUDIT_THRESHOLD) + " ينتظر 24 ساعة.",
      "• لا تُحسب دفعة إيرادًا بلا إثبات في السجل.",
    ].join("\n");
  }
  if (section === "paid") {
    const [m30, m365] = await Promise.all([moneySummary(30).catch(() => null), moneySummary(365).catch(() => null)]);
    const sum = (x: typeof m30) => (x?.byVia || []).reduce((a, v) => a + v.usd, 0);
    const lines = (m30?.byVia || []).map((v) => `• ${v.via}: ${v.count} دفعة · ${usd(v.usd)}${v.unproven ? ` · بلا إثبات ${v.unproven}` : ""}\n  ${v.whereItSits}`);
    const bad = (m30?.paidWithoutRecord || []).map((b) => `⚠️ بانر مدفوع بلا سجل: ${b.code} · ${usd(b.usd)}`);
    return [`🧾 المدفوعات المثبتة`, `آخر 30 يومًا: ${usd(sum(m30))} · آخر سنة: ${usd(sum(m365))}`, "", ...(lines.length ? lines : ["لا دفعات مثبتة بعد."]), ...(bad.length ? ["", ...bad] : [])].join("\n");
  }
  if (section === "open") {
    const rows = await prisma.$queryRaw<OpenRow[]>`SELECT chain, usd, expires_at FROM chain_deposit_requests WHERE status = 'OPEN' AND expires_at > now() ORDER BY created_at DESC LIMIT 15`.catch(() => [] as OpenRow[]);
    return ["⏳ طلبات الدفع المفتوحة (تنتظر وصول المبلغ)", "", ...(rows.length ? rows.map((r) => `• ${r.chain} · ${usd(Number(r.usd))} · حتى ${new Date(r.expires_at).toISOString().slice(0, 16).replace("T", " ")} UTC`) : ["لا طلبات مفتوحة."])].join("\n");
  }
  if (section === "banners") {
    const g = await prisma.siteBannerAd.groupBy({ by: ["paymentStatus", "adStatus"] as const, _count: { id: true } }).catch(() => []);
    return ["🖼 حالات البانرات", "", ...(g.length ? g.map((r) => `• ${r.paymentStatus} / ${r.adStatus}: ${(r._count as { id: number }).id}`) : ["لا بانرات."])].join("\n");
  }
  // home
  const [m30, open, pend] = await Promise.all([
    moneySummary(30).catch(() => null),
    prisma.$queryRaw<{ n: bigint }[]>`SELECT count(*) n FROM chain_deposit_requests WHERE status = 'OPEN' AND expires_at > now()`.catch(() => [{ n: BigInt(0) }]),
    prisma.siteBannerAd.count({ where: { paymentStatus: "PENDING" } }).catch(() => 0),
  ]);
  const total = (m30?.byVia || []).reduce((a, v) => a + v.usd, 0);
  const warn = (m30?.paidWithoutRecord || []).length;
  return [
    "🏦 الخزينة · كل المال في مكان واحد",
    "",
    `المثبت آخر 30 يومًا: ${usd(total)}`,
    `طلبات دفع مفتوحة: ${Number(open[0]?.n ?? 0)}`,
    `بانرات تنتظر الدفع: ${pend}`,
    warn ? `⚠️ بانرات مدفوعة بلا سجل إثبات: ${warn}` : "✅ لا بانر مدفوع بلا إثبات",
    "",
    "اختر قسمًا من الأزرار.",
  ].join("\n");
}
