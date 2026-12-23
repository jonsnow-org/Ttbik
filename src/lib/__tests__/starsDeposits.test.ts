import fs from "fs";
import path from "path";
import { DEPOSIT_KINDS, depositPreCheckoutOk, isDepositKind } from "@/lib/starsDeposits";
const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");

// Owner order 2026-12-23: payments are received in the platform bot (@Admen10bot). Wallet top-ups in Stars of the four bots included.
describe("Stars wallet top-ups are paid and credited in the platform bot", () => {
  it("knows exactly the four top-up kinds", () => {
    expect([...DEPOSIT_KINDS]).toEqual(["ADBOT_DEPOSIT", "JOBS_DEPOSIT", "MATCH_DEPOSIT", "CONFESSION_DEPOSIT"]);
    expect(isDepositKind("JOBS_DEPOSIT")).toBe(true);
    expect(isDepositKind("MATCH_BUY_vipTrial")).toBe(false);
    expect(isDepositKind("")).toBe(false);
  });
  it("approves pre-checkout only for the payer's own top-up, in Stars", () => {
    expect(depositPreCheckoutOk("JOBS_DEPOSIT:42", "XTR", "42")).toBe(true);
    expect(depositPreCheckoutOk("JOBS_DEPOSIT:42", "XTR", "43")).toBe(false);   // someone else's account
    expect(depositPreCheckoutOk("JOBS_DEPOSIT:42", "USD", "42")).toBe(false);   // not Stars
    expect(depositPreCheckoutOk("MATCH_BUY_vipTrial:42", "XTR", "42")).toBe(false); // a purchase, not a top-up
    expect(depositPreCheckoutOk("garbage", "XTR", "42")).toBe(false);
  });
  it("the four bots and the two Mini Apps no longer issue their own deposit invoice", () => {
    for (const f of ["../adBotLogic.ts", "../jobsBotLogic.ts", "../confessionBotLogic.ts", "../matchBotLogic.ts"]) {
      const src = rd(f);
      expect(src).toContain("sendDepositButton");
      expect(src).not.toMatch(/sendStarsInvoice\(bot, chatId, \{\s*title: [^}]*payload: starsPayload\("(ADBOT|JOBS|CONFESSION|MATCH)_DEPOSIT"/s);
    }
    expect(rd("../botApp/adApp.ts")).toContain('depositInvoiceLink("ADBOT_DEPOSIT"');
    expect(rd("../botApp/jobsApp.ts")).toContain('depositInvoiceLink("JOBS_DEPOSIT"');
  });
  it("the platform bot approves and credits them, after the webhook secret check", () => {
    const bot = rd("../../app/api/ads/telegram/route.ts");
    expect(bot).toContain("depositPreCheckoutOk(payload");
    expect(bot).toMatch(/creditStarsDeposit\(dep\.kind, dep\.userId/);
    expect(bot).toMatch(/dep\.userId === String\(update\.message\.from\?\.id/);
  });
  it("credits with the same idempotency labels the bots used, so old and new invoices can never both credit", () => {
    const src = rd("../starsDeposits.ts");
    for (const l of ["adbot-stars", "jobs-stars", "match-stars", "confession-stars"]) expect(src).toContain(l);
    expect(src).toContain("txHash: chargeId");
  });
});
