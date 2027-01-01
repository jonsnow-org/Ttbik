import fs from "fs";

const rd = (p: string) => fs.readFileSync(require.resolve(p), "utf8");
describe("a banner never goes live paid by a button (found 2026-12-22)", () => {
  it("no route sets PAID without a verified payment", () => {
    for (const f of ["../../app/api/ads/telegram/route.ts", "../../app/api/ads/approve/route.ts"]) {
      const src = rd(f);
      expect(src).not.toMatch(/data:\s*\{\s*paymentStatus:\s*"PAID"\s*\}/);
      expect(src).toContain("checkSiteAdUsdt");
    }
  });
  it("the advertiser's «I paid» keeps an unpaid banner unpaid and sends the owner no approve button", () => {
    const src = rd("../../app/api/ads/confirm/route.ts");
    expect(src).not.toMatch(/adStatus:\s*"PENDING_APPROVAL"/);
    expect(src).not.toContain("notifyAdmin(");
    expect(src).toContain('"none"');
    expect(src).toContain("checkSiteAdUsdt");
  });
  it("tracks each site-ad funnel transition from an order through verified payment and first activation", () => {
    const create = rd("../../app/api/ads/create/route.ts");
    const pay = rd("../../app/api/ads/pay/route.ts");
    const siteAds = rd("../siteAds.ts");

    expect(create).toContain('recordSiteAdConversion("site_ad_order_created")');
    expect(pay).toContain('recordSiteAdConversion("site_ad_payment_started")');
    expect(pay).toContain('recordSiteAdConversion("site_ad_payment_instructions_shown")');
    expect(siteAds).toContain('recordSiteAdConversion("site_ad_payment_confirmed")');
    expect(siteAds).toContain('recordSiteAdConversion("site_ad_activated")');
    expect(siteAds).toContain('where: { reservationCode: code, paymentStatus: "PAID", startsAt: null }');
    expect(siteAds).toContain('if (moved.count === 1) await recordSiteAdConversion("site_ad_payment_confirmed")');
    expect(siteAds).toContain('await recordSiteAdConversion("site_ad_payment_confirmed")');
    const admin = rd("../../app/api/admin/ads/route.ts");
    expect(admin).toContain('await recordSiteAdConversion("site_ad_payment_confirmed")');
    expect(admin).toContain('if (ad.paymentStatus === "PAID")');
    expect(admin).toContain('where: { reservationCode: code, paymentStatus: { not: "PAID" } }');
    expect(admin).toContain("if (moved.count !== 1)");


  });
  it("a manual «confirm paid» needs an on-chain proof, replay-protected; the owner's own ads use a separate free activation that is not revenue", () => {
    const src = rd("../../app/api/admin/ads/route.ts");
    const i = src.indexOf('action === "confirm_paid"');
    const block = src.slice(i, src.indexOf('action === "owner_free"'));
    expect(block).toContain("checkTrc20Transfer(hash, usdtAddress(), ad.totalPrice)");
    expect(block).toContain("claimChainTx(hash");
    expect(block).not.toContain('"admin_manual"');
    expect(src.slice(src.indexOf('action === "owner_free"'))).toContain('"OWNER_FREE"');
    expect(rd("../../app/admin/promo/page.tsx")).not.toContain("confirm_paid"); // payments are not handled in the site admin any more
  });
});
