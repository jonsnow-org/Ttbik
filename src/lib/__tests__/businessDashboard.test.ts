jest.mock("@/lib/prisma", () => ({ prisma: {} }));

import { formatBusinessDashboard, trackedIncomeTotal, type BusinessDashboardMetrics } from "@/lib/businessDashboard";

const sample: BusinessDashboardMetrics = {
  asOf: "2026-12-17T10:00:00.000Z",
  bots: { total: 14, active: 12 },
  people: { total: 1200, new30d: 140 },
  revenue: { adsPlatform: 100, jobsFees: 25, channelFees: 5, channelBadges: 10, bannersPaidGross: 40 },
  wallets: { prepaidDeposits: 500, currentBalances: 150, creatorBalances: 25, creatorPending: 5, matchFeatureSpend: 20, confessionFeatureSpend: 8 },
  obligations: { adBudgetRemaining: 35, storeEscrow: 80, pendingStoreFees: 4, pendingWithdrawals: 12 },
  activity: { activeAds: 8, storeListings: 24, openJobs: 16, jobsUsers: 300, matchUsers: 500, activeVip: 12, confessionUsers: 100, confessions: 800, medicalFacilities: 4, medicalAppointments: 20 },
  palmyra: { coins: 6, graduated: 1, curveRaisedTon: 1234.5, reports: 0, znbtLaunched: false, launchesOpen: false, referrals: 45, linkedWallets: 20, referralBuys: 12, referralFeesTon: 2.5, referralRewardsTon: 0.5, referralPaidTon: 0.25, referralReservedTon: 0.1, referralAvailableTon: 0.15, referralPayoutsEnabled: false, unresolvedPayouts: 1, alertSubscribers: 14, reactionVotes: 30, updatedAt: 1797500000 },
  zenobia: { members: 75, new30d: 12, verifiedWallets: 30, invitees: 9, checkinsToday: 6, streaks7d: 4, seasons: 8, znbConfigured: true, znbtConfigured: false, passports: 1, silkMinted: 3, silkGrossGram: 3 },
  athar: { paidStars: 500, minted: 2, awaitingMint: 1 },
};

describe("business dashboard accounting", () => {
  it("adds only booked platform income streams", () => {
    expect(trackedIncomeTotal(sample.revenue)).toBe(180);
  });

  it("keeps wallet deposits, escrow and curve capital out of reported income", () => {
    const text = formatBusinessDashboard(sample, "https://example.test/");
    expect(text).toContain("الدخل التشغيلي المسجّل: $180.00");
    expect(text).toContain("تمويل وأرصدة — لا تُحسب كربح");
    expect(text).toContain("نشاط سوق، ليس إيراداً للمنصة");
    expect(text).toContain("رسوم السلسلة لا تدخل إجمالي الدخل");
  });

  it("shows the actual existing coin and bot projects rather than inventing products", () => {
    const text = formatBusinessDashboard(sample, "https://example.test");
    expect(text).toContain("Palmyra Launch / ZNBt");
    expect(text).toContain("ZNBt: لم تُطلق بعد · إنشاء العملات العامة: مغلق");
    expect(text).toContain("مشتريات الإحالة: 12");
    expect(text).toContain("متاح: 0.150");
    expect(text).toContain("صرف الإحالات: متوقف");
    expect(text).toContain("حضور اليوم: 6");
    expect(text).toContain("ربط ZNB: موجود");
    expect(text).toContain("زنوبيا");
    expect(text).toContain("أثر");
    expect(text).not.toContain("بيع نسخ البوتات");
    expect(text).not.toContain("منصة إعلانات موحدة");
  });
});
