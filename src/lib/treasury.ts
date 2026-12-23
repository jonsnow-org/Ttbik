/**
 * «الخزينة»: the owner's control of all money, inside the platform bot's chat (@Admen10bot). A message with buttons that edits itself:
 * home, proven payments by method, the fixed addresses, open payment requests, banners, automation rules. Read-only: no keys, no transfers.
 * Pure text + keyboard builders here; the bot route only sends them (src/app/api/ads/telegram/route.ts).
 */
import { prisma } from "@/lib/prisma";
import { moneySummary } from "@/lib/moneyLog";
import { OWNER_DOGE, OWNER_TON_RECEIVE, OWNER_USDT_TRC20 } from "@/lib/usdtWallet";
import { claimWithdrawal, rejectWithdrawal } from "@/lib/ledgerGuards";
import { AUTO_AUDIT_THRESHOLD, PLATFORM_DAILY_CAP, USER_DAILY_CAP } from "@/lib/autoApprove/withdrawAuto";

export const TREASURY_BUTTON = "🏦 الخزينة";
export const TREASURY_SECTIONS = ["home", "paid", "addr", "open", "banners", "auto", "wd", "proj"] as const;
export type TreasurySection = (typeof TREASURY_SECTIONS)[number];
export type TgKeyboard = { inline_keyboard: { text: string; callback_data: string }[][] };
export const WITHDRAWAL_CALLBACK = /^tw:(ok|no):[A-Za-z0-9]{4,12}$/;
const OPEN_WD = ["PENDING", "PENDING_AUDIT", "PROCESSING"];
const shortId = (id: string) => id.slice(-6);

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
      [b("💸 السحوبات", "wd"), b("🌐 المشاريع", "proj")],
      [b("⚙️ الأتمتة", "auto")],
      [b("🔄 تحديث", current)],
      ...(current === "home" ? [] : [[b("⬅️ الرئيسية", "home")]]),
    ],
  };
}

type OpenRow = { chain: string; usd: number; expires_at: Date };

// ---- the projects that keep their money on-chain (Athar, Zenobia): read-only balances, cached for a minute ----
export const PROJECT_WALLETS = [
  { key: "owner", label: "محفظتك (مدير أثر ومالك زنوبيا)", address: "UQBt3hzFFJ11GjBjzD523m3NnyhqRNyfKCmzVq9_zVfjQJSz" },
  { key: "athar_seller", label: "عقد بيع أثر (المبيعات تتجمع فيه)", address: "EQC_vX-C0nzHUj-C_KNywG-STBK-bBPLhjHat_orVgFPPvJ3" },
  { key: "athar_collection", label: "مجموعة أثر", address: "EQAeT5hxl1yyBLNjl56enA_CS_Ofb-nRArcJuF2V5mVtVjfv" },
  { key: "zenobia_ledger", label: "دفتر زنوبيا (محفظة بمفتاح على خادم أوراكل)", address: "UQCesJTjOaVC_crovSgAvTrbT6n77OqktpSrRse_TP6skQHV" },
] as const;
let projCache: { at: number; text: string } | null = null;

async function tonBalance(address: string): Promise<number | null> {
  try {
    const r = await fetch(`https://tonapi.io/v2/accounts/${address}`, { signal: AbortSignal.timeout(8000), cache: "no-store" });
    if (!r.ok) return null;
    const j = (await r.json()) as { balance?: number | string };
    return j.balance === undefined ? null : Number(j.balance) / 1e9;
  } catch { return null; }
}

export async function projectsText(): Promise<string> {
  if (projCache && Date.now() - projCache.at < 60_000) return projCache.text;
  const bal = await Promise.all(PROJECT_WALLETS.map((w) => tonBalance(w.address)));
  const lines = PROJECT_WALLETS.map((w, i) => `• ${w.label}\n  ${bal[i] === null ? "تعذّرت القراءة" : `${bal[i]!.toFixed(3)} TON`}`);
  const text = [
    "🌐 مشاريع السلسلة (قراءة فقط من الشبكة)",
    "",
    ...lines,
    "",
    "أثر: المبيعات تتجمع في عقد البيع، وسحبها (Sweep) يلزمه توقيع محفظتك بصفتك مدير العقد. لا نظام عندنا يحمل مفتاحك، فلا تحويل آلي لها، وهذا بالتصميم لحماية المال.",
    "زنوبيا: أرباح المنحنى تُحوَّل يوميًا لعنوان الأرباح فقط عند تشغيل دفتر زنوبيا بمفتاحه؛ مفتاحه على قرص أوراكل المحذوف، ويُستعاد مع إعادة البناء.",
    "ما يصلك آليًا بلا توقيع: دفع الموقع والبوتات (عناوينك الأربعة).",
  ].join("\n");
  projCache = { at: Date.now(), text };
  return text;
}

type WdRow = { id: string; userId: string; botId: string | null; amount: unknown; destination: string | null; status: string; type: string; created_at: Date };
async function openWithdrawals(): Promise<WdRow[]> {
  return (await prisma.transaction.findMany({ where: { status: { in: OPEN_WD }, type: { in: ["WITHDRAWAL", "OWNER_WITHDRAWAL"] } }, orderBy: { created_at: "asc" }, take: 30 }).catch(() => [])) as unknown as WdRow[];
}

/** Text + buttons of a section. The withdrawals section carries one confirm/refuse pair per request (at most 6 shown at once). */
export async function treasuryView(section: TreasurySection): Promise<{ text: string; keyboard: TgKeyboard }> {
  const keyboard = treasuryKeyboard(section);
  if (section === "proj") return { text: await projectsText(), keyboard };
  if (section === "wd") {
    const rows = await openWithdrawals();
    const shown = rows.slice(0, 6);
    const lines = shown.map((r) => `• #${shortId(r.id)} · ${usd(Number(r.amount))} · ${r.status}${r.type === "OWNER_WITHDRAWAL" ? " · مشرف" : ""}\n  ${r.destination || "—"}`);
    for (const r of shown) keyboard.inline_keyboard.unshift([{ text: `✅ حوّلتُ #${shortId(r.id)}`, callback_data: `tw:ok:${shortId(r.id)}` }, { text: `❌ رفض #${shortId(r.id)}`, callback_data: `tw:no:${shortId(r.id)}` }]);
    return {
      text: ["💸 السحوبات التي تنتظر", "", ...(lines.length ? lines : ["لا سحوبات معلّقة."]), ...(rows.length > shown.length ? ["", `و${rows.length - shown.length} أخرى…`] : []), "", "«حوّلتُ» بعد أن ترسل المبلغ بنفسك من محفظتك إلى العنوان المذكور. «رفض» يعيد المبلغ لرصيد صاحبه. TON يُرسَل آليًا إن كانت المحفظة الساخنة مموّلة."].join("\n"),
      keyboard,
    };
  }
  return { text: await treasuryText(section), keyboard };
}

/** A «✅ حوّلتُ» / «❌ رفض» button: claims the request first so a double tap or a second device cannot settle it twice. */
export async function handleWithdrawalButton(data: string): Promise<string> {
  const m = WITHDRAWAL_CALLBACK.exec(String(data || ""));
  if (!m) return "زر غير صالح";
  const rows = await openWithdrawals();
  const tx = rows.find((r) => shortId(r.id) === data.split(":")[2]);
  if (!tx) return "الطلب غير موجود أو عولج مسبقًا";
  if (m[1] === "ok") {
    if (!(await claimWithdrawal(tx.id, tx.status, "COMPLETED"))) return "عولج مسبقًا أو قيد التنفيذ";
    return `✅ سُجّل التحويل #${shortId(tx.id)}`;
  }
  const done = await rejectWithdrawal({ id: tx.id, userId: tx.userId, botId: tx.botId ?? null, type: tx.type, amount: Number(tx.amount) });
  return done ? `❌ رُفض وأُعيد المبلغ #${shortId(tx.id)}` : "عولج مسبقًا";
}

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
  const wdCount = (await openWithdrawals()).length;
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
    wdCount ? `💸 سحوبات تنتظر قرارك: ${wdCount}` : "💸 لا سحوبات معلّقة",
    warn ? `⚠️ بانرات مدفوعة بلا سجل إثبات: ${warn}` : "✅ لا بانر مدفوع بلا إثبات",
    "",
    "اختر قسمًا من الأزرار.",
  ].join("\n");
}
