const logPayment = jest.fn();
const queryRaw = jest.fn();
jest.mock("@/lib/moneyLog", () => ({ logPayment: (...a: unknown[]) => logPayment(...a) }));
jest.mock("@/lib/prisma", () => ({ prisma: { $queryRaw: (...a: unknown[]) => queryRaw(...a) } }));
import { isProofRef, LITERIUM_ORIGIN, recordLiteriumPayment } from "@/lib/literiumBridge";

const ref = "a".repeat(32);
const answer = (status: number, body: unknown) => jest.fn(async () => ({ ok: status < 300, json: async () => body })) as any;

beforeEach(() => { logPayment.mockReset(); queryRaw.mockReset().mockResolvedValue([]); });

describe("Literium deposits reach the treasury only as Literium itself reports them", () => {
  it("reads the amount from literium.ai.studio, not from the caller", async () => {
    global.fetch = answer(200, { ok: true, amountUsd: 25, method: "nowpayments_usdt" });
    expect(await recordLiteriumPayment(ref)).toEqual({ ok: true, fresh: true, usd: 25 });
    expect((global.fetch as jest.Mock).mock.calls[0][0]).toBe(`${LITERIUM_ORIGIN}/api/public/payment-proof/${ref}`);
    expect(logPayment).toHaveBeenCalledWith("literium", ref, 25, "nowpayments", "literium nowpayments_usdt");
  });
  it("a second delivery is not announced again", async () => {
    global.fetch = answer(200, { ok: true, amountUsd: 25 });
    queryRaw.mockResolvedValue([{ n: 1 }]);
    expect((await recordLiteriumPayment(ref)).fresh).toBe(false);
  });
  it.each([[404, { error: "not_found" }], [200, { ok: true, amountUsd: -5 }], [200, { ok: true, amountUsd: 9e9 }], [200, { amountUsd: 10 }]])(
    "records nothing for %s %j", async (status, body) => {
      global.fetch = answer(status as number, body);
      expect((await recordLiteriumPayment(ref)).ok).toBe(false);
      expect(logPayment).not.toHaveBeenCalled();
    });
  it("refuses anything that is not a reference", () => {
    expect(isProofRef(ref)).toBe(true);
    for (const bad of ["../x", "a".repeat(31), 5, null, `${ref}?x=1`]) expect(isProofRef(bad)).toBe(false);
  });
});
