import fs from "fs";
import path from "path";
import { rebaseOnAthar } from "@/lib/atharBotLogic";

const BASE = "https://athar-meta.jonsnowx1r.workers.dev";
// 2026-12-23: the owner's menu button opened a dead host (the admin address set when Athar ran on Oracle). A/B test: the same pages opened fine from the platform bot.
describe("Athar's owner menu button", () => {
  it("keeps the secret path and replaces a stale host with Athar's current address", () => {
    expect(rebaseOnAthar("https://athar.89-168-89-15.sslip.io/s3cr3t-p4th", BASE)).toBe(`${BASE}/s3cr3t-p4th`);
    expect(rebaseOnAthar("https://old.example/a/b?k=1#h", BASE)).toBe(`${BASE}/a/b?k=1#h`);
    expect(rebaseOnAthar(`${BASE}/x`, BASE)).toBe(`${BASE}/x`);
  });
  it("returns nothing for an empty or invalid setting (the Admin button is then simply not shown)", () => {
    expect(rebaseOnAthar("", BASE)).toBe("");
    expect(rebaseOnAthar("not a url", BASE)).toBe("");
  });
  it("the blue menu button is Athar's public app for the owner too", () => {
    const src = fs.readFileSync(path.join(__dirname, "../atharBotLogic.ts"), "utf8");
    expect(src).toMatch(/menu_button: \{ type: "web_app", text: "Athar", web_app: \{ url: withLang\("", lang\) \} \}/);
    expect(src).not.toMatch(/menu_button: owner && ADMIN_URL/);
  });
});
