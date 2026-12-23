import fs from "fs";
import path from "path";
import { ADDRESSES, TREASURY_SECTIONS, isTreasurySection, treasuryKeyboard } from "@/lib/treasury";
import { OWNER_USDT_TRC20 } from "@/lib/usdtWallet";

const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");

describe("treasury: the owner's money control inside the platform bot chat", () => {
  it("every section has a button and a known name; callbacks stay short", () => {
    for (const s of TREASURY_SECTIONS) {
      expect(isTreasurySection(s)).toBe(true);
      const kb = treasuryKeyboard(s).inline_keyboard.flat();
      for (const b of kb) expect(b.callback_data.length).toBeLessThanOrEqual(20);
    }
    expect(isTreasurySection("x")).toBe(false);
  });
  it("lists only the committed addresses", () => {
    expect(ADDRESSES[0].address).toBe(OWNER_USDT_TRC20);
    expect(ADDRESSES.map((a) => a.coin.split(" ")[0])).toEqual(["USDT", "TRX", "DOGE", "TON"]);
  });
  it("is read-only: the builders never write or move money", () => {
    const src = rd("../treasury.ts").replace(/\/\*[\s\S]*?\*\//g, "");
    expect(src).not.toMatch(/\$executeRaw|\.create\(|\.update\(|\.delete\(|sendTransaction|mnemonic/i);
  });
  it("the bot opens it for the owner only and edits the message on tr: buttons", () => {
    const bot = rd("../../app/api/ads/telegram/route.ts");
    expect(bot).toMatch(/isOwner\(update\?\.message\?\.from\?\.id\) && \(text === TREASURY_BUTTON/);
    expect(bot).toMatch(/tr:\(\\w\+\)/);
    expect(bot.indexOf("if (!fromOk)")).toBeLessThan(bot.indexOf("tr:(\\w+)"));
  });
  it("there is no treasury Mini App any more (control is in the bot)", () => {
    expect(fs.existsSync(path.join(__dirname, "../../app/bot-app/[botId]/TreasuryMiniApp.tsx"))).toBe(false);
    expect(rd("../../app/api/bot-app/[botId]/route.ts")).not.toMatch(/botId === "site"/);
  });
});

describe("treasury withdrawals section", () => {
  const { WITHDRAWAL_CALLBACK } = require("@/lib/treasury");
  it("accepts only well-formed confirm/refuse callbacks", () => {
    expect(WITHDRAWAL_CALLBACK.test("tw:ok:a1b2c3")).toBe(true);
    expect(WITHDRAWAL_CALLBACK.test("tw:no:a1b2c3")).toBe(true);
    for (const bad of ["tw:ok:", "tw:xx:a1b2c3", "tw:ok:../x", "tr:wd", "tw:ok:a1b2c3d4e5f6g7"]) expect(WITHDRAWAL_CALLBACK.test(bad)).toBe(false);
  });
  it("settles through the atomic ledger guards (claim first, refund exactly once)", () => {
    const src = rd("../treasury.ts");
    expect(src).toMatch(/claimWithdrawal\(tx\.id, tx\.status, "COMPLETED"\)/);
    expect(src).toMatch(/rejectWithdrawal\(\{ id: tx\.id/);
  });
  it("the bot answers these buttons only after the owner gate", () => {
    const bot = rd("../../app/api/ads/telegram/route.ts");
    expect(bot.indexOf("if (!fromOk)")).toBeLessThan(bot.indexOf("WITHDRAWAL_CALLBACK.test"));
  });
});

describe("treasury projects section (Athar, Zenobia)", () => {
  it("is a known section with read-only wallets and honest notes about who signs", () => {
    const { TREASURY_SECTIONS: S, PROJECT_WALLETS } = require("@/lib/treasury");
    expect(S).toContain("proj");
    expect(PROJECT_WALLETS.map((w: { key: string }) => w.key)).toEqual(["owner", "athar_seller", "athar_collection", "zenobia_ledger"]);
    const src = rd("../treasury.ts");
    expect(src).toContain("توقيع محفظتك");
    expect(src).not.toMatch(/mnemonic|secretKey|sendTransaction/i);
  });
});

describe("treasury banners: clear, automatic, and only proven money counts", () => {
  const { STOP_BANNER_CALLBACK, PENDING_BANNER_HOURS } = require("@/lib/treasury");
  it("the stop button accepts only a real banner code", () => {
    expect(STOP_BANNER_CALLBACK.test("tb:stop:ADV-2026-ULUWQXUB")).toBe(true);
    expect(STOP_BANNER_CALLBACK.test("tb:stop:ADV-2026-Q834")).toBe(true);
    for (const bad of ["tb:stop:", "tb:stop:../x", "tb:stop:adv-2026-x", "tb:go:ADV-2026-Q834", "tb:stop:ADV-2026-" + "A".repeat(20)]) expect(STOP_BANNER_CALLBACK.test(bad)).toBe(false);
  });
  it("home and payments count only rows that have a proof; unproven ones are shown apart", () => {
    const src = rd("../treasury.ts");
    expect(src).toContain("FILTER (WHERE proof IS NOT NULL)");
    expect(src).toContain("لا يُحسب إيرادًا");
    expect(src).not.toMatch(/المثبت آخر 30 يومًا/);
  });
  it("an unpaid banner order closes by itself after 48 hours (a late payment still reopens it)", () => {
    expect(PENDING_BANNER_HOURS).toBe(48);
    const cron = rd("../../app/api/cron/ads-expire/route.ts");
    expect(cron).toMatch(/adStatus: "PENDING_PAYMENT", paymentStatus: "PENDING"/);
    expect(cron).toContain("48 * 3600_000");
  });
  it("stopping touches only the ad of an active banner without proof, and never marks it as a refund", () => {
    const src = rd("../treasury.ts");
    expect(src).toMatch(/data: \{ adStatus: "REJECTED" \}/);
    expect(src).not.toMatch(/paymentStatus: "REFUND_REVIEW"/);
  });
});
