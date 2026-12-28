// Payments round 2026-12-25 (owner's yes): no prize is sent twice, an upgrade is never paid twice, a charge whose purchase failed is given back,
// and a Stars payment that can't be applied is never dropped in silence.
import fs from "fs";
import path from "path";

const read = (rel: string) => fs.readFileSync(path.join(__dirname, "..", "..", rel), "utf8");

describe("contest prizes: the chat/app claim takes the row before sending, like the retry sweep", () => {
  it("claims CLAIMABLE/FAILED_FUNDS -> SENDING atomically and skips a row another claim took", () => {
    const src = read("lib/contests/prizes.ts");
    const body = src.slice(src.indexOf("export async function claimPrizes"), src.indexOf("export async function retryPendingPrizes"));
    expect(body).toMatch(/UPDATE contest_prizes SET status = 'SENDING' WHERE id = \$\{p\.id\} AND status IN \('CLAIMABLE','FAILED_FUNDS'\) RETURNING id/);
    expect(body.indexOf("SENDING")).toBeLessThan(body.indexOf("deliver(token"));
    expect(body).toMatch(/if \(!claimed\.length\) continue/);
  });
});

describe("confession upgrades: one transaction, only while the upgrade is off", () => {
  const src = read("lib/confessionBotLogic.ts");
  it("charges with a conditional update that also switches the upgrade on", () => {
    expect(src).toMatch(/updateMany\(\{ where: \{ id: userId, \[flag\]: false, balance: \{ gte: amount \} \}, data: \{ balance: \{ decrement: amount \}, \[flag\]: true \} \}\)/);
    expect(src).not.toMatch(/chargeConfessionUser/);
  });
  it("tells an owner who already has it that nothing was taken", () => {
    expect(src).toContain("هذه الترقية مفعّلة لديك مسبقًا، ولم يُخصم شيء");
  });
});

describe("match: a failed delivery gives the charge back", () => {
  const ent = read("lib/match/entitlements.ts");
  const route = read("app/api/match-app/[botId]/route.ts");
  it("super like: no swallowed write after the charge", () => {
    const body = ent.slice(ent.indexOf("export async function chargeSuperLike"), ent.indexOf("export async function chargeSuperLike") + 1200);
    expect(body).not.toMatch(/\.catch\(\(\) => null\);\s*return \{ ok: true \}/);
    expect(body).toMatch(/refundMatchCharge\(userId, Number\(charge\.charged \?\? PRICE_SUPER_LIKE\), "SUPER_LIKE"\)/);
  });
  it("gift: a failed record is refunded and answered cleanly", () => {
    expect(route).toMatch(/refundMatchCharge\(tg\.id, Number\(charge\.charged \?\? g\.price\), "GIFT"\)/);
  });
});

describe("refundMatchCharge", () => {
  it("puts the amount back and writes a matching ledger row in one transaction", async () => {
    jest.resetModules();
    const calls: any[] = [];
    const tx = {
      matchUser: { update: jest.fn(async (a: any) => { calls.push(["balance", a]); }) },
      matchTransaction: { create: jest.fn(async (a: any) => { calls.push(["ledger", a]); }) },
    };
    jest.doMock("@/lib/prisma", () => ({ prisma: { $transaction: async (fn: any) => fn(tx) } }));
    const { refundMatchCharge } = require("@/lib/match/entitlements");
    expect(await refundMatchCharge("u1", 0.8, "GIFT")).toBe(true);
    expect(calls[0]).toEqual(["balance", { where: { id: "u1" }, data: { balance: { increment: 0.8 } } }]);
    expect(calls[1][1].data).toMatchObject({ userId: "u1", amount: 0.8, type: "GIFT_REFUND", status: "COMPLETED" });
    expect(await refundMatchCharge("u1", 0, "GIFT")).toBe(false);
  });
});

describe("khatma and contest-sponsor Stars: nothing taken in silence", () => {
  const src = read("lib/khatma/khatma.ts");
  it("a second, different charge for a paid memorial order is reported with its charge id", () => {
    expect(src).toMatch(/prev\.charge_id !== charge\) await notifyUnappliedStars/);
    expect(src).toContain("معرّف الدفعة");
  });
  it("sponsor Stars are refused at pre-checkout while Stars are switched off, and an unapplied payment is reported", () => {
    const pre = src.slice(src.indexOf("export async function sponsorPreCheckout"), src.indexOf("export async function handleSponsorStarsPayment"));
    expect(pre).toMatch(/if \(!siteAdStarsEnabled\(\)\) return \{ ok: false/);
    const pay = src.slice(src.indexOf("export async function handleSponsorStarsPayment"), src.indexOf("export async function handleSponsorStarsPayment") + 900);
    expect((pay.match(/notifyUnappliedStars/g) || []).length).toBe(2);
  });
});

describe("media bot: the engine learns about a premium the front door recorded", () => {
  it("the front door keeps the payment forward alive and the site answers the engine's question", () => {
    const hook = read("app/api/media-bot/webhook/route.ts");
    expect(hook).toMatch(/handleSuccessfulPayment\(update\);[\s\S]{0,400}waitUntil\(forward\(raw, secret, startedAt\)/);
    const sync = read("app/api/media-bot/sync-premium/route.ts");
    expect(sync).toMatch(/export async function GET/);
  });
});
