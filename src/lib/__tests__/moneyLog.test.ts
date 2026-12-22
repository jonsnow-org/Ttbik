import fs from "fs";
import { viaOf, WHERE_MONEY_SITS } from "@/lib/moneyLog";

describe("payment ledger", () => {
  it("maps every payment label the site uses to a method, unknown ones to admin_manual (unproven)", () => {
    expect(viaOf("USDT TRC20 abcd1234")).toBe("usdt_chain");
    expect(viaOf("NOWPayments")).toBe("nowpayments");
    expect(viaOf("Stars 1200⭐ abc")).toBe("stars");
    expect(viaOf("")).toBe("admin_manual");
    expect(viaOf("manual")).toBe("admin_manual");
  });
  it("says where the money sits for every method without implying one common wallet", () => {
    for (const v of ["usdt_chain", "nowpayments", "stars", "admin_manual"] as const) {
      expect(WHERE_MONEY_SITS[v].length).toBeGreaterThan(10);
    }
    expect(WHERE_MONEY_SITS.nowpayments).toContain("Payout Wallet");
    expect(WHERE_MONEY_SITS.nowpayments).toContain("Custody");
    expect(WHERE_MONEY_SITS.stars).toContain("Fragment");
    expect(WHERE_MONEY_SITS.stars).toContain("TON");
    expect(WHERE_MONEY_SITS.admin_manual).toContain("دون مرجع");
  });
  it("every banner payment path writes a proof row", () => {
    const rd = (p: string) => fs.readFileSync(require.resolve(p), "utf8");
    expect(rd("../siteAds.ts")).toContain('logPayment("banner", code, ad.totalPrice, viaOf(via)');
    expect(rd("../siteAds.ts")).toContain('"usdt_chain", hash');
    expect(rd("../../app/api/admin/ads/route.ts")).toContain('"usdt_chain", hash.toLowerCase()'); // a manual confirmation now needs an on-chain proof
    expect(rd("../../app/api/ads/ipn/route.ts")).toContain("payin_hash");
    expect(rd("../../app/api/ads/telegram/route.ts")).toContain('telegram_payment_charge_id || ""');
  });
});
