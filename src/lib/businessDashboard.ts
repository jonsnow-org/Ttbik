import { prisma } from "@/lib/prisma";

type NumericAgg = { _sum?: any; _count?: any };
const num = (value: unknown): number => {
  const parsed = Number(value ?? 0);
  return Number.isFinite(parsed) ? parsed : 0;
};
const usd = (value: number): string =>
  "$" + num(value).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const count = (value: number): string => Math.max(0, Math.trunc(num(value))).toLocaleString("en-US");
const safe = async <T>(work: () => Promise<T>, fallback: T): Promise<T> => {
  try { return await work(); } catch { return fallback; }
};
const sumOf = (agg: NumericAgg | null | undefined, key: string): number => num(agg?._sum?.[key]);

export type BusinessDashboardMetrics = {
  asOf: string;
  bots: { total: number; active: number };
  people: { total: number; new30d: number };
  revenue: { adsPlatform: number; jobsFees: number; channelFees: number; channelBadges: number; bannersPaidGross: number };
  wallets: { prepaidDeposits: number; currentBalances: number; creatorBalances: number; creatorPending: number; matchFeatureSpend: number; confessionFeatureSpend: number };
  obligations: { adBudgetRemaining: number; storeEscrow: number; pendingStoreFees: number; pendingWithdrawals: number };
  activity: { activeAds: number; storeListings: number; openJobs: number; jobsUsers: number; matchUsers: number; activeVip: number; confessionUsers: number; confessions: number; medicalFacilities: number; medicalAppointments: number };
  palmyra: { coins: number; graduated: number; curveRaisedTon: number; reports: number; updatedAt: number | null };
  zenobia: { members: number; passports: number; silkMinted: number; silkGrossGram: number };
  athar: { paidStars: number; minted: number; awaitingMint: number };
};

const EMPTY: BusinessDashboardMetrics = {
  asOf: "",
  bots: { total: 0, active: 0 },
  people: { total: 0, new30d: 0 },
  revenue: { adsPlatform: 0, jobsFees: 0, channelFees: 0, channelBadges: 0, bannersPaidGross: 0 },
  wallets: { prepaidDeposits: 0, currentBalances: 0, creatorBalances: 0, creatorPending: 0, matchFeatureSpend: 0, confessionFeatureSpend: 0 },
  obligations: { adBudgetRemaining: 0, storeEscrow: 0, pendingStoreFees: 0, pendingWithdrawals: 0 },
  activity: { activeAds: 0, storeListings: 0, openJobs: 0, jobsUsers: 0, matchUsers: 0, activeVip: 0, confessionUsers: 0, confessions: 0, medicalFacilities: 0, medicalAppointments: 0 },
  palmyra: { coins: 0, graduated: 0, curveRaisedTon: 0, reports: 0, updatedAt: null },
  zenobia: { members: 0, passports: 0, silkMinted: 0, silkGrossGram: 0 },
  athar: { paidStars: 0, minted: 0, awaitingMint: 0 },
};

/** Revenue we can attribute to completed platform services. Deposits, wallet balances,
 * escrow, ad budgets and coin-curve capital are deliberately excluded. */
export function trackedIncomeTotal(revenue: BusinessDashboardMetrics["revenue"]): number {
  return Math.round((
    num(revenue.adsPlatform) +
    num(revenue.jobsFees) +
    num(revenue.channelFees) +
    num(revenue.channelBadges) +
    num(revenue.bannersPaidGross)
  ) * 100) / 100;
}

function snapshotFromJson(raw: string | null | undefined): { coins: any[]; updatedAt: number | null } {
  if (!raw) return { coins: [], updatedAt: null };
  try {
    const value = JSON.parse(raw) as { coins?: unknown; updatedAt?: unknown };
    const coins = Array.isArray(value.coins) ? value.coins : [];
    const updatedAt = Number(value.updatedAt);
    return { coins, updatedAt: Number.isFinite(updatedAt) && updatedAt > 0 ? updatedAt : null };
  } catch {
    return { coins: [], updatedAt: null };
  }
}

async function readPalmyra(): Promise<BusinessDashboardMetrics["palmyra"]> {
  const [rows, reportRows] = await Promise.all([
    safe(async () => await prisma.$queryRawUnsafe("SELECT snapshot FROM znbt_index WHERE id=1") as Array<{ snapshot: string }>, []),
    safe(async () => await prisma.$queryRawUnsafe("SELECT COUNT(DISTINCT curve)::int AS n FROM znbt_reports") as Array<{ n: unknown }>, []),
  ]);
  const snapshot = snapshotFromJson(rows[0]?.snapshot);
  const coins = snapshot.coins;
  let raisedNano = 0n;
  let graduated = 0;
  for (const coin of coins) {
    try { raisedNano += BigInt(String(coin.raisedNano ?? "0")); } catch {}
    if (Number(coin.state ?? 1) >= 2) graduated++;
  }
  return {
    coins: coins.length,
    graduated,
    curveRaisedTon: Number(raisedNano) / 1_000_000_000,
    reports: num(reportRows[0]?.n),
    updatedAt: snapshot.updatedAt,
  };
}

async function readZenobia(): Promise<BusinessDashboardMetrics["zenobia"]> {
  const [members, passports, silk] = await Promise.all([
    safe(async () => await prisma.$queryRawUnsafe("SELECT COUNT(DISTINCT tg_user_id)::int AS n FROM zenobia_user") as Array<{ n: unknown }>, []),
    safe(async () => await prisma.$queryRawUnsafe("SELECT COUNT(*)::int AS n FROM zenobia_passport WHERE status='minted'") as Array<{ n: unknown }>, []),
    safe(async () => await prisma.$queryRawUnsafe(
      "SELECT COUNT(*) FILTER (WHERE status='minted')::int AS minted, COALESCE(SUM(CASE WHEN idx < 500 THEN 1 WHEN idx < 1500 THEN 2 ELSE 3 END) FILTER (WHERE status='minted' AND idx IS NOT NULL),0) AS gross_gram FROM zenobia_silk"
    ) as Array<{ minted: unknown; gross_gram: unknown }>, []),
  ]);
  return {
    members: num(members[0]?.n),
    passports: num(passports[0]?.n),
    silkMinted: num(silk[0]?.minted),
    silkGrossGram: num(silk[0]?.gross_gram),
  };
}

async function readAthar(): Promise<BusinessDashboardMetrics["athar"]> {
  const rows = await safe(async () => await prisma.$queryRawUnsafe(
    "SELECT COALESCE(SUM(stars_amount) FILTER (WHERE status IN ('paid','minting','minted')),0) AS paid_stars, COUNT(*) FILTER (WHERE status='minted')::int AS minted, COUNT(*) FILTER (WHERE status IN ('paid','minting'))::int AS awaiting_mint FROM athar_star_orders"
  ) as Array<{ paid_stars: unknown; minted: unknown; awaiting_mint: unknown }>, []);
  return {
    paidStars: num(rows[0]?.paid_stars),
    minted: num(rows[0]?.minted),
    awaitingMint: num(rows[0]?.awaiting_mint),
  };
}

async function readChannelRevenue(): Promise<{ fees: number; badges: number }> {
  const rows = await safe(async () => await prisma.$queryRawUnsafe(
    "SELECT COALESCE(SUM(commission) FILTER (WHERE kind IN ('AD','ASSET_SALE') AND status='RELEASED'),0) AS fees, COALESCE(SUM(price) FILTER (WHERE kind='BADGE' AND status='RELEASED'),0) AS badges FROM channel_deals"
  ) as Array<{ fees: unknown; badges: unknown }>, []);
  return { fees: num(rows[0]?.fees), badges: num(rows[0]?.badges) };
}

export async function readBusinessDashboardMetrics(ownerTelegramId?: string): Promise<BusinessDashboardMetrics> {
  const fallbackAgg = { _sum: { amount: 0, totalRevenue: 0, remaining: 0, balance: 0 } } as NumericAgg;
  const since = new Date(Date.now() - 30 * 86400_000);
  const ownerId = ownerTelegramId || "__no_owner__";

  const [
    botsTotal, botsActive, visits, newVisits, adsRevenue, pendingWithdrawals,
    adAgg, creatorAgg, adUserBalance, jobsFees, pendingJobsFees, storeEscrow, storeListings, openJobs, jobsUsers,
    jobsDeposits, jobsBalance, matchUsers, activeVip, matchDeposits, matchSpend, matchBalance,
    confessionUsers, confessions, confessionDeposits, confessionSpend, confessionBalance,
    medicalFacilities, medicalAppointments, banners, palmyra, zenobia, athar, channel,
  ] = await Promise.all([
    safe(() => prisma.bot.count(), 0),
    safe(() => prisma.bot.count({ where: { isActive: true } }), 0),
    safe(async () => (await prisma.botVisit.findMany({ where: { tgUserId: { not: ownerId } }, distinct: ["tgUserId"], select: { tgUserId: true } })).length, 0),
    safe(async () => (await prisma.botVisit.findMany({ where: { tgUserId: { not: ownerId }, firstSeenAt: { gte: since } }, distinct: ["tgUserId"], select: { tgUserId: true } })).length, 0),
    safe(() => prisma.bot.aggregate({ _sum: { totalRevenue: true } }), fallbackAgg),
    safe(() => prisma.transaction.aggregate({ where: { type: { in: ["WITHDRAWAL", "OWNER_WITHDRAWAL"] }, status: { in: ["PENDING", "PENDING_AUDIT"] } }, _sum: { amount: true } }), fallbackAgg),
    safe(() => prisma.ad.aggregate({ where: { status: "ACTIVE" }, _sum: { remaining: true }, _count: { _all: true } }), { _sum: { remaining: 0 }, _count: { _all: 0 } }),
    safe(() => prisma.bot.aggregate({ _sum: { ownerBalance: true, pendingBalance: true } }), fallbackAgg),
    safe(() => prisma.user.aggregate({ _sum: { balance: true } }), fallbackAgg),
    safe(() => prisma.jobsTransaction.aggregate({ where: { type: "PLATFORM_FEE", status: "COMPLETED" }, _sum: { amount: true } }), fallbackAgg),
    safe(() => prisma.jobsTransaction.aggregate({ where: { type: "PLATFORM_FEE_PENDING", status: "PENDING" }, _sum: { amount: true } }), fallbackAgg),
    safe(() => prisma.storeOrder.aggregate({ where: { status: "ESCROWED" }, _sum: { amount: true }, _count: { _all: true } }), { _sum: { amount: 0 }, _count: { _all: 0 } }),
    safe(() => prisma.storeListing.count({ where: { status: "ACTIVE" } }), 0),
    safe(() => prisma.jobPosting.count({ where: { status: "ACTIVE" } }), 0),
    safe(() => prisma.jobsUser.count(), 0),
    safe(() => prisma.jobsTransaction.aggregate({ where: { type: "DEPOSIT", status: "COMPLETED" }, _sum: { amount: true } }), fallbackAgg),
    safe(() => prisma.jobsUser.aggregate({ _sum: { balance: true } }), fallbackAgg),
    safe(() => prisma.matchUser.count(), 0),
    safe(() => prisma.matchUser.count({ where: { vipUntil: { gt: new Date() } } }), 0),
    safe(() => prisma.matchTransaction.aggregate({ where: { type: "DEPOSIT", status: "COMPLETED" }, _sum: { amount: true } }), fallbackAgg),
    safe(() => prisma.matchTransaction.aggregate({ where: { type: { in: ["BOOST", "VIP_MEMBERSHIP", "VIP_TRIAL", "PROFILE_VISITORS", "ADVANCED_FILTERS", "EXTRA_PHOTOS", "ANON_FILTERS", "CARD_GENDER_FILTER", "VERIFIED_BADGE", "SUPER_LIKE", "REWIND", "DM_UNLOCK"] }, status: "COMPLETED" }, _sum: { amount: true } }), fallbackAgg),
    safe(() => prisma.matchUser.aggregate({ _sum: { balance: true } }), fallbackAgg),
    safe(() => prisma.confessionUser.count(), 0),
    safe(() => prisma.confessionMessage.count(), 0),
    safe(() => prisma.confessionTransaction.aggregate({ where: { type: "DEPOSIT", status: "COMPLETED" }, _sum: { amount: true } }), fallbackAgg),
    safe(() => prisma.confessionTransaction.aggregate({ where: { type: { in: ["REVEAL_SENDER", "UNLIMITED_REPLIES"] }, status: "COMPLETED" }, _sum: { amount: true } }), fallbackAgg),
    safe(() => prisma.confessionUser.aggregate({ _sum: { balance: true } }), fallbackAgg),
    safe(() => prisma.medFacility.count(), 0),
    safe(() => prisma.medAppointment.count(), 0),
    safe(() => prisma.siteBannerAd.aggregate({ where: { paymentStatus: "PAID" }, _sum: { totalPrice: true }, _count: { _all: true } }), { _sum: { totalPrice: 0 }, _count: { _all: 0 } }),
    readPalmyra(),
    readZenobia(),
    readAthar(),
    readChannelRevenue(),
  ]);

  const metrics: BusinessDashboardMetrics = {
    asOf: new Date().toISOString(),
    bots: { total: botsTotal, active: botsActive },
    people: { total: visits, new30d: newVisits },
    revenue: {
      adsPlatform: sumOf(adsRevenue, "totalRevenue"),
      jobsFees: sumOf(jobsFees, "amount"),
      channelFees: channel.fees,
      channelBadges: channel.badges,
      bannersPaidGross: sumOf(banners, "totalPrice"),
    },
    wallets: {
      prepaidDeposits: sumOf(jobsDeposits, "amount") + sumOf(matchDeposits, "amount") + sumOf(confessionDeposits, "amount"),
      currentBalances: sumOf(adUserBalance, "balance") + sumOf(jobsBalance, "balance") + sumOf(matchBalance, "balance") + sumOf(confessionBalance, "balance"),
      creatorBalances: sumOf(creatorAgg, "ownerBalance"),
      creatorPending: sumOf(creatorAgg, "pendingBalance"),
      matchFeatureSpend: sumOf(matchSpend, "amount"),
      confessionFeatureSpend: sumOf(confessionSpend, "amount"),
    },
    obligations: {
      adBudgetRemaining: sumOf(adAgg, "remaining"),
      storeEscrow: sumOf(storeEscrow, "amount"),
      pendingStoreFees: sumOf(pendingJobsFees, "amount"),
      pendingWithdrawals: sumOf(pendingWithdrawals, "amount"),
    },
    activity: {
      activeAds: num((adAgg as any)?._count?._all),
      storeListings,
      openJobs,
      jobsUsers,
      matchUsers,
      activeVip,
      confessionUsers,
      confessions,
      medicalFacilities,
      medicalAppointments,
    },
    palmyra,
    zenobia,
    athar,
  };
  return metrics;
}

export function formatBusinessDashboard(metrics: BusinessDashboardMetrics, origin: string): string {
  const income = trackedIncomeTotal(metrics.revenue);
  const asOf = metrics.asOf ? new Date(metrics.asOf).toLocaleString("ar", { timeZone: "Europe/Istanbul" }) : "—";
  const lines = [
    "📊 لوحة الأعمال الشاملة · شام AI",
    "آخر تحديث: " + asOf + " · قراءة فقط",
    "",
    "💰 الدخل التشغيلي المسجّل: " + usd(income),
    "• حصة منصة الإعلانات: " + usd(metrics.revenue.adsPlatform),
    "• عمولة متجر الوظائف (مكتملة): " + usd(metrics.revenue.jobsFees),
    "• عمولة بورصة القنوات: " + usd(metrics.revenue.channelFees),
    "• توثيق القنوات: " + usd(metrics.revenue.channelBadges),
    "• بانرات الموقع (إجمالي مدفوع): " + usd(metrics.revenue.bannersPaidGross),
    "",
    "💳 تمويل وأرصدة — لا تُحسب كربح:",
    "• إيداعات المحافظ المتراكمة: " + usd(metrics.wallets.prepaidDeposits),
    "• الأرصدة الداخلية الحالية: " + usd(metrics.wallets.currentBalances),
    "• مستحقات منشئي البوتات: " + usd(metrics.wallets.creatorBalances) + " · معلّق 48 ساعة: " + usd(metrics.wallets.creatorPending),
    "• إنفاق مزايا التعارف: " + usd(metrics.wallets.matchFeatureSpend) + " · الاعترافات: " + usd(metrics.wallets.confessionFeatureSpend),
    "• ميزانيات «شاهد واربح» المتبقية: " + usd(metrics.obligations.adBudgetRemaining),
    "• مبالغ المتجر المحجوزة: " + usd(metrics.obligations.storeEscrow),
    "• عمولات متجر تنتظر التسوية: " + usd(metrics.obligations.pendingStoreFees),
    "• طلبات سحب معلّقة: " + usd(metrics.obligations.pendingWithdrawals),
    "",
    "👥 الجذب والاستخدام:",
    "• مستخدمون فريدون: " + count(metrics.people.total) + " · جدد آخر 30 يوماً: " + count(metrics.people.new30d),
    "• البوتات: " + count(metrics.bots.active) + " نشطة من " + count(metrics.bots.total),
    "• الإعلانات النشطة: " + count(metrics.activity.activeAds),
    "• المتاجر: " + count(metrics.activity.storeListings) + " · الوظائف: " + count(metrics.activity.openJobs),
    "• مستخدمو الوظائف: " + count(metrics.activity.jobsUsers) + " · التعارف: " + count(metrics.activity.matchUsers) + " (ذهبية " + count(metrics.activity.activeVip) + ")",
    "• الاعترافات: " + count(metrics.activity.confessions) + " · أصحاب الصناديق: " + count(metrics.activity.confessionUsers),
    "• الخدمات الطبية: " + count(metrics.activity.medicalFacilities) + " منشأة · " + count(metrics.activity.medicalAppointments) + " حجزاً",
    "",
    "🪙 Palmyra Launch / ZNBt:",
    "• العملات المفهرسة: " + count(metrics.palmyra.coins) + " · المتخرّجة: " + count(metrics.palmyra.graduated) + " · البلاغات: " + count(metrics.palmyra.reports),
    "• الموجود حالياً على منحنيات الإطلاق: " + metrics.palmyra.curveRaisedTon.toLocaleString("en-US", { maximumFractionDigits: 2 }) + " TON (نشاط سوق، ليس إيراداً للمنصة)",
    "• رسوم السلسلة لا تدخل إجمالي الدخل أعلاه؛ مراجعتها وسحبها من: " + origin.replace(/\\/$/, "") + "/zenobia/earnings.html",
    "",
    "🏛 زنوبيا:",
    "• أعضاء القافلة: " + count(metrics.zenobia.members) + " · جوازات القافلة: " + count(metrics.zenobia.passports),
    "• جوازات طريق الحرير المباعة/المصكوكة: " + count(metrics.zenobia.silkMinted) + " · إجماليها المسجل: " + metrics.zenobia.silkGrossGram.toLocaleString("en-US") + " GRAM",
    "",
    "📅 أثر · مدفوعات Stars فقط:",
    "• Stars مدفوعة: " + count(metrics.athar.paidStars) + "⭐ · مُسكوك: " + count(metrics.athar.minted) + " · ينتظر توقيع السك: " + count(metrics.athar.awaitingMint),
    "",
    "تنبيه محاسبي: الدخل أعلاه مجموع مصادر الإيراد المسجّلة فقط. لا يشمل الإيداعات غير المستهلكة، أرصدة العملاء، الأموال المحجوزة، المبالغ على منحنيات العملات أو رسوماً لم تُسحب من السلسلة."
  ];
  return lines.join("\\n").slice(0, 3900);
}

export async function buildBusinessDashboardMessage(origin: string, ownerTelegramId?: string): Promise<string> {
  const metrics = await readBusinessDashboardMetrics(ownerTelegramId);
  return formatBusinessDashboard(metrics, origin);
}
