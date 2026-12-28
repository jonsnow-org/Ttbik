import fs from "fs";
import path from "path";
import { summarize } from "@/lib/walletReports";
const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");
const R = (type: string, n: number, usd: number, status = "COMPLETED", currency = "stars") => ({ type, currency, status, n, usd });

describe("wallet reports: exact numbers from a bot's own ledger", () => {
  it("deposits, purchases by type and the reconciliation add up (marriage bot)", () => {
    const all = [R("DEPOSIT", 4, 20), R("BOOST", 2, 3), R("VIP_MEMBERSHIP", 1, 9), R("MATCHMAKER_REFUND", 1, 2)];
    const s = summarize("match", all, all, [R("DEPOSIT", 1, 5)], [], { sum: 10, holders: 3, users: 50 });
    expect(s.deposits.all).toEqual({ n: 4, usd: 20 });
    expect(s.deposits.d7).toEqual({ n: 1, usd: 5 });
    expect(s.spentTotal).toBe(12);
    expect(s.spent.map((x) => x.type)).toEqual(["VIP_MEMBERSHIP", "BOOST"]);
    expect(s.expectedBalance).toBe(10);          // 20 + 2 refund - 12 spent
    expect(s.gap).toBe(0);                       // balances match the ledger
  });
  it("a missing or extra amount shows up as a gap instead of hiding", () => {
    const s = summarize("match", [R("DEPOSIT", 1, 10), R("BOOST", 1, 3)], [], [], [], { sum: 9, holders: 1, users: 1 });
    expect(s.expectedBalance).toBe(7);
    expect(s.gap).toBe(2);
  });
  it("unfinished rows are listed apart and never counted as money received or spent", () => {
    const s = summarize("jobs", [R("DEPOSIT", 1, 7, "PENDING"), R("DEPOSIT", 1, 3)], [], [], [], { sum: 3, holders: 1, users: 1 });
    expect(s.deposits.all.usd).toBe(3);
    expect(s.notDone).toEqual([{ type: "DEPOSIT", status: "PENDING", n: 1, usd: 7 }]);
  });
  it("groups the deposits by payment method (currency)", () => {
    const s = summarize("adbot", [R("DEPOSIT", 2, 4, "COMPLETED", "stars"), R("DEPOSIT", 1, 6, "COMPLETED", "TON")], [], [], [], { sum: 0, holders: 0, users: 0 });
    expect(s.byCurrency).toEqual(expect.arrayContaining([{ currency: "stars", n: 2, usd: 4 }, { currency: "TON", n: 1, usd: 6 }]));
  });
  it("is read-only and wired to the marriage bot owner button and the treasury", () => {
    expect(rd("../walletReports.ts").replace(/\/\*[\s\S]*?\*\//g, "")).not.toMatch(/\.create\(|\.update\(|\.delete\(|executeRaw/);
    const bot = rd("../matchBotLogic.ts");
    expect(bot).toContain('.text("💰 المدفوعات")');
    expect(bot).toMatch(/text === "💰 المدفوعات"[\s\S]{0,300}walletReport\("match"\)/);
    expect(rd("../treasury.ts")).toContain('section === "wal"');
  });
});
