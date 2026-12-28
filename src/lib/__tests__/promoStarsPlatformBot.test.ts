import fs from "fs";
import path from "path";
const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");

// Owner 2026-12-23: every payment is received and controlled in the platform bot (@Admen10bot). Promotion Stars are issued and confirmed there.
describe("promotion Stars are paid in the platform bot", () => {
  it("the buyer's bot only sends a link; it no longer issues the invoice itself", () => {
    const chat = rd("../promoteChat.ts");
    expect(chat).toContain("siteBotInvoiceLink");
    expect(chat).not.toContain('"sendInvoice"');
  });
  it("the platform bot approves the pre-checkout only for the payer's own pending order, covered by the amount", () => {
    const bot = rd("../../app/api/ads/telegram/route.ts");
    expect(bot).toMatch(/payload\.startsWith\(PROMO_STARS_PREFIX\)[\s\S]{0,400}o\.owner_id === String\(pcq\.from\?\.id/);
    expect(bot).toMatch(/startsWith\(PROMO_STARS_PREFIX\)\) \{[\s\S]{0,700}markPromoPaid/);
  });
  it("the invoice link uses the same 100 Stars = $1 rate as every other platform bot order", () => {
    expect(rd("../siteAds.ts")).toMatch(/const stars = adStars\(i\.usd\)/);
  });
});
