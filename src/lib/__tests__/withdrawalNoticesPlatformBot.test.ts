import fs from "fs";
import path from "path";
const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");

// Owner order 2026-12-23: money control is in the platform bot (@Admen10bot), not in each bot's chat.
describe("withdrawal notices to the owner come from the platform bot", () => {
  it("the ads bot and the cron sweep notify through notifyAdminText with the open-withdrawals button", () => {
    expect(rd("../adBotLogic.ts")).toMatch(/owner: \(text\) => notifyAdminText\(text, "withdrawal", "withdrawals"\)/);
    expect(rd("../autoApprove/sweeps.ts")).toMatch(/notifyAdminText\(text, "withdrawal", "withdrawals"\)/);
    expect(rd("../siteAds.ts")).toContain('callback_data: "tr:wd"');
  });
  it("the manual-transfer message points to the treasury instead of a typed command", () => {
    const m = rd("../autoApprove/withdrawAuto.ts");
    expect(m).toContain("«🏦 الخزينة»");
    expect(m).not.toMatch(/ثم أرسل: موافقة/);
  });
});
