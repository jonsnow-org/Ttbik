import { isTreasuryOwner, TREASURY_ADDRESSES } from "@/lib/botApp/treasuryApp";
import { OWNER_USDT_TRC20 } from "@/lib/usdtWallet";
import fs from "fs";
import path from "path";
const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");

describe("treasury (owner-only money page in the Sham bot)", () => {
  it("only the bot owner (or the super admin) is the owner", () => {
    expect(isTreasuryOwner({ ownerId: "42" }, 42)).toBe(true);
    expect(isTreasuryOwner({ ownerId: "42" }, "7")).toBe(false);
  });
  it("lists only the committed receiving addresses", () => {
    expect(TREASURY_ADDRESSES.find((a) => a.coin === "USDT")?.address).toBe(OWNER_USDT_TRC20);
    expect(TREASURY_ADDRESSES.map((a) => a.coin)).toEqual(["USDT", "TRX", "DOGE", "TON"]);
  });
  it("is read-only: the handler never writes or moves money", () => {
    const src = rd("../botApp/treasuryApp.ts").replace(/\/\*[\s\S]*?\*\//g, "");
    expect(src).not.toMatch(/\$executeRaw|\.create\(|\.update\(|\.delete\(|sendTransaction|mnemonic/i);
  });
});

describe("treasury wiring in the platform bot (@Admen10bot)", () => {
  const bot = rd("../../app/api/ads/telegram/route.ts");
  it("the button is owner-only and opens an inline Mini App button", () => {
    expect(bot).toMatch(/TREASURY_BUTTON/);
    expect(bot).toMatch(/isOwner\(update\?\.message\?\.from\?\.id\) && \(text === TREASURY_BUTTON/);
    expect(bot).toMatch(/inline_keyboard: \[\[\{ text: "🏦 افتح الخزينة", web_app/);
  });
  it("the API serves botId 'site' with the site bot's token and the owner check", () => {
    const api = rd("../../app/api/bot-app/[botId]/route.ts");
    expect(api).toMatch(/botId === "site"/);
    expect(api).toMatch(/findSiteBot/);
    expect(api).toMatch(/SUPER_ADMIN_TELEGRAM_ID/);
  });
});
