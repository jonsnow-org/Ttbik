import fs from "fs";

describe("prize retries claim the row before sending (two sweeps can overlap when Oracle and the standby both run auto-money)", () => {
  it("claims FAILED_FUNDS -> SENDING atomically and skips rows another sweep took", () => {
    const src = fs.readFileSync(require.resolve("../contests/prizes.ts"), "utf8");
    const i = src.indexOf("export async function retryPendingPrizes");
    const body = src.slice(i, i + 1800);
    expect(body).toMatch(/UPDATE contest_prizes SET status = 'SENDING' WHERE id = \$\{p\.id\} AND status = 'FAILED_FUNDS' RETURNING id/);
    expect(body.indexOf("SENDING")).toBeLessThan(body.indexOf("deliver(bot.token"));
    expect(body).toMatch(/if \(!claimed\.length\) continue/);
  });
});
