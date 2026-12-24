import fs from "fs";
import path from "path";

// Owner 2026-12-23: the diagnostic commands added to the platform bot while finding Athar's problem are removed once it was fixed.
describe("no test commands are left in the platform bot", () => {
  const bot = fs.readFileSync(path.join(__dirname, "../../app/api/ads/telegram/route.ts"), "utf8");
  it("has neither /probe nor /athar", () => {
    expect(bot).not.toMatch(/\\\/probe|\/probe\(/);
    expect(bot).not.toMatch(/\\\/athar|probe-athar/);
  });
  it("the probe page and its report endpoint are gone", () => {
    expect(fs.existsSync(path.join(__dirname, "../../../public/probe-athar.html"))).toBe(false);
    expect(fs.existsSync(path.join(__dirname, "../../app/api/diag/route.ts"))).toBe(false);
  });
  it("keeps the treasury, which is a real feature", () => {
    expect(bot).toContain("TREASURY_BUTTON");
  });
});
