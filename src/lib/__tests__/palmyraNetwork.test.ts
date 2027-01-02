// The links between the projects: which day a coin was born, Athar token ids, and what a wallet holds.
import { ATHAR_APP, atharDate, atharTokensOf, coinsBornOn, dayLabel, dayToken, heldCoins } from "@/lib/palmyraNetwork";

const coin = (curve: string, createdAt: number, extra = {}) => ({ curve, createdAt, symbol: curve, name: curve, creator: "c", ...extra }) as any;

describe("Athar dates", () => {
  it("maps a launch moment to its UTC date", () => {
    expect(atharDate(Date.UTC(1950, 0, 1) / 1000)).toBe(0);
    expect(dayLabel(atharDate(Date.UTC(2026, 9, 18, 23, 59) / 1000)!)).toBe("2026-10-18");
    expect(atharDate(Date.UTC(1949, 11, 31) / 1000)).toBeNull();
    expect(atharDate(Date.UTC(2050, 0, 1) / 1000)).toBeNull();
  });
  it("reads kind and date out of a token id", () => {
    expect(dayToken(437)).toEqual({ id: 437, name: "Athar · Normal · 1951-03-14", day: "1951-03-14", url: `${ATHAR_APP}/token/437` });
    expect(dayToken(65536 * 2 + 437)!.name).toBe("Athar · Gold · 1951-03-14");
    expect(dayToken(65536 * 8)).toBeNull();
  });
  it("lists only visible coins born that day", () => {
    const day = Date.UTC(2026, 9, 18, 12) / 1000;
    expect(coinsBornOn([coin("a", day), coin("b", day + 86400), coin("h", day)], atharDate(day)!, new Set(["h"])).map((c) => c.curve)).toEqual(["a"]);
  });
});

describe("a wallet across the projects", () => {
  it("takes the day-tokens from the Athar app and treats an outage as none", async () => {
    const ok = jest.fn(async () => ({ ok: true, json: async () => ({ tokens: [437, 999999999] }) })) as any;
    await expect(atharTokensOf("w", ok)).resolves.toHaveLength(1);
    expect(String(ok.mock.calls[0][0])).toBe(`${ATHAR_APP}/api/me?address=w`);
    await expect(atharTokensOf("w", (async () => { throw new Error("down"); }) as any)).resolves.toEqual([]);
  });
  it("matches jetton balances to platform coins", async () => {
    const minter = `0:${"11".repeat(32)}`;
    const f = (async () => ({ ok: true, json: async () => ({ balances: [{ balance: "5", jetton: { address: minter } }, { balance: "9", jetton: { address: `0:${"22".repeat(32)}` } }, { balance: "0", jetton: { address: minter } }] }) })) as any;
    const out = await heldCoins("w", [coin("a", 1, { minter })], f);
    expect(out).toEqual([{ coin: expect.objectContaining({ curve: "a" }), balance: 5n }]);
  });
});
