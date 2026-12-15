import fs from "fs";
import { PROMO_PLANS, PROMO_CALLBACK, promoUntil, CODE_OF, KIND_CODE } from "@/lib/promote";
import { promoteButton } from "@/lib/promoteChat";

const day = 86400000;
describe("promotion plans", () => {
  it("prices are plain and a longer plan is cheaper per day", () => {
    expect(PROMO_PLANS.day.usd).toBe(1);
    expect(PROMO_PLANS.week.usd / 7).toBeLessThan(PROMO_PLANS.day.usd);
    expect(PROMO_PLANS.month.usd / 30).toBeLessThan(PROMO_PLANS.week.usd / 7);
  });
  it("a first purchase starts now, a repeat extends from the current end, an expired one restarts", () => {
    const now = new Date("2026-12-15T00:00:00Z");
    expect(promoUntil(null, "week", now).getTime()).toBe(now.getTime() + 7 * day);
    const end = new Date(now.getTime() + 3 * day);
    expect(promoUntil(end, "day", now).getTime()).toBe(end.getTime() + day);
    expect(promoUntil(new Date(now.getTime() - day), "month", now).getTime()).toBe(now.getTime() + 30 * day);
  });
});
describe("buttons and wiring", () => {
  it("callback data fits Telegram's 64 bytes", () => {
    const ref = "a".repeat(36);
    for (const d of [promoteButton("listing", ref).data, promoteButton("posting", ref).data, `pm:g:s:month:${ref}`, `pm:u:${ref}`, `pm:c:${ref}`]) {
      expect(PROMO_CALLBACK.test(d)).toBe(true);
      expect(Buffer.byteLength(d)).toBeLessThanOrEqual(64);
    }
    expect(PROMO_CALLBACK.test("pm:<x>")).toBe(false);
    expect(KIND_CODE[CODE_OF.listing]).toBe("listing");
  });
  it("every payment path, the lists and the buttons know about promotions", () => {
    const rd = (p: string) => fs.readFileSync(require.resolve(p), "utf8");
    expect(rd("../../app/api/ads/ipn/route.ts")).toContain('code.startsWith("PRM-")');
    expect(rd("../../app/api/cron/auto-money/route.ts")).toContain("sweepPromoUsdt");
    expect(rd("../jobs/shop.ts")).toContain('promotedIds("listing")');
    expect(rd("../jobs/core.ts")).toContain('promotedIds("posting")');
    const bot = rd("../jobsBotLogic.ts");
    expect(bot).toContain("PROMO_CALLBACK.test(data)");
    expect(bot).toContain('promoteButton("listing"');
    expect(bot).toContain('promoteButton("posting"');
    // Stars stay a choice (owner 2026-12-15): offered from the jobs bot and confirmed by its own webhook handler, with the payer and amount checked
    expect(bot).toContain("botRow.id, true)");
    expect(bot).toContain("PROMO_STARS_PREFIX");
    expect(bot).toContain("starsForUsd(o.usd)");
    expect(rd("../promoteChat.ts")).toContain("pm:s:");
    expect(rd("../../components/AdvertiseForm.tsx")).toContain('setMethod("stars")');
  });
});
