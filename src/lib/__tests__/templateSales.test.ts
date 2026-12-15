import fs from "fs";
import { CATALOG, PRICES, MAX_PRICE_USD, PLAN_DAYS, catalogItem, isSellable, licenseState, nextExpiry, planPrice, plansFor, GRACE_DAYS } from "@/lib/templateCatalog";
import { BOT_SALE_CALLBACK } from "@/lib/botSalesChat";
import { TPL_CALLBACK, isRenewRequest, isTemplatesRequest } from "@/lib/templateSalesChat";

const day = 86400000;
describe("catalog and prices", () => {
  it("every price is at most the owner's $100 ceiling and every template is priced", () => {
    for (const t of Object.values(PRICES)) for (const v of Object.values(t)) expect(v!).toBeLessThanOrEqual(MAX_PRICE_USD);
    expect(MAX_PRICE_USD).toBeLessThan(100);
    for (const c of CATALOG) expect(plansFor(c.template).length).toBeGreaterThanOrEqual(3);
  });
  it("lifetime exists only for pro templates; a longer plan never costs more per day", () => {
    expect(planPrice("MARRIAGE_BOT", "lifetime")).toBe(99);
    expect(planPrice("QUIZ_BOT", "lifetime")).toBeNull();
    for (const t of ["basic", "pro"] as const) {
      const p = PRICES[t];
      expect(p.quarter! / 90).toBeLessThan(p.month! / 30);
      expect(p.year! / 365).toBeLessThan(p.quarter! / 90);
    }
  });
  it("unknown templates and plans are not for sale (the owner-only ones stay out)", () => {
    expect(planPrice("NOVA_BOT", "month")).toBeNull();
    expect(isSellable("CHANNEL_PUBLISH_BOT")).toBe(false);
    expect(isSellable("MEDICAL_BOT")).toBe(false);
    expect(planPrice("QUIZ_BOT", "weekly")).toBeNull();
    expect(catalogItem("FAQ_BOT")?.tier).toBe("pro");
  });
});

describe("expiry and license state", () => {
  const now = new Date("2026-12-15T00:00:00Z");
  it("a purchase starts now; a renewal starts from the later of now and the current end", () => {
    expect(nextExpiry("month", now, null)!.getTime()).toBe(now.getTime() + 30 * day);
    const end = new Date(now.getTime() + 10 * day);
    expect(nextExpiry("month", now, end)!.getTime()).toBe(end.getTime() + 30 * day);
    const past = new Date(now.getTime() - 5 * day);
    expect(nextExpiry("year", now, past)!.getTime()).toBe(now.getTime() + 365 * day);
    expect(nextExpiry("lifetime", now, end)).toBeNull();
    expect(PLAN_DAYS.lifetime).toBeNull();
  });
  it("active, grace (3 days), then expired; no row means the owner's own bot and never expires", () => {
    expect(licenseState(null, now)).toBe("none");
    expect(licenseState({ expires_at: null }, now)).toBe("active");
    expect(licenseState({ expires_at: new Date(now.getTime() + day) }, now)).toBe("active");
    expect(licenseState({ expires_at: new Date(now.getTime() - 2 * day) }, now)).toBe("grace");
    expect(licenseState({ expires_at: new Date(now.getTime() - (GRACE_DAYS + 1) * day) }, now)).toBe("expired");
  });
});

describe("chat wiring", () => {
  it("template buttons ride the existing sales callback and stay within Telegram's 64-byte limit", () => {
    for (const d of ["ts:l", "ts:t:MARRIAGE_BOT", "ts:p:HUB_REPURPOSE_BOT:lifetime", "ts:usdt:" + "a".repeat(36), "ts:rp:" + "b".repeat(36) + ":lifetime"]) {
      expect(BOT_SALE_CALLBACK.test(d)).toBe(true);
      expect(TPL_CALLBACK.test(d)).toBe(true);
      expect(Buffer.byteLength(d)).toBeLessThanOrEqual(64);
    }
    expect(BOT_SALE_CALLBACK.test("bs:paid")).toBe(true);
    expect(BOT_SALE_CALLBACK.test("ts:<script>")).toBe(false);
  });
  it("/templates and /renew are recognised", () => {
    expect(isTemplatesRequest("/templates")).toBe(true);
    expect(isRenewRequest("/renew@my_bot")).toBe(true);
    expect(isRenewRequest("renew")).toBe(false);
  });
  it("every payment path and the webhook know the template store", () => {
    const rd = (p: string) => fs.readFileSync(require.resolve(p), "utf8");
    expect(rd("../../app/api/ads/ipn/route.ts")).toContain('code.startsWith("TPL-")');
    expect(rd("../../app/api/ads/telegram/route.ts")).toContain("TPL_STARS_PREFIX");
    expect(rd("../../app/api/cron/auto-money/route.ts")).toContain("sweepTemplateSales");
    expect(rd("../../app/api/bots/deploy/route.ts")).toContain("grantLicense");
    expect(rd("../../app/api/telegram/[botId]/route.ts")).toContain("botLicense(botRow.id)");
    expect(rd("../botSalesChat.ts")).toContain('callback_data: "ts:l"');
  });
});
