// Trade history of the launch platform: reading curve events, the cross-server refresh lease, the "new coin" alert list.
const query = jest.fn(async (..._a: unknown[]) => [] as unknown[]);
jest.mock("@/lib/prisma", () => ({ prisma: { $executeRawUnsafe: jest.fn(), $queryRawUnsafe: (...a: unknown[]) => query(...a) } }));
jest.mock("@/lib/hostingOps", () => ({ HOSTING: { gateUrl: "https://x.test" } }));
import { Address, beginCell } from "@ton/core";
import { refreshSnapshot } from "@/lib/znbtIndex";
import { launchedSince } from "@/lib/znbtEngage";

// eslint-disable-next-line @typescript-eslint/no-require-imports
const bundle = require("../vendor/znbtIndexer.cjs");
const who = Address.parse("UQBt3hzFFJ11GjBjzD523m3NnyhqRNyfKCmzVq9_zVfjQJSz");
const event = (topic: bigint, ...coins: bigint[]) => {
  const body = beginCell().storeAddress(who);
  for (const c of coins) body.storeCoins(c);
  if (topic === 0xa0a0a011n) body.storeBit(false);
  return { info: { type: "external-out", dest: { value: topic } }, body: body.endCell() };
};
const tx = (...msgs: unknown[]) => ({ lt: 100n, now: 1_800_000_000, outMessages: { values: () => msgs } });

describe("curve events", () => {
  it("reads a buy and a sell with their price base", () => {
    const out = bundle.tradesOf("CURVE", tx(
      event(0xa0a0a011n, 970n, 5000n, 30n, 1n, 1n, 1000n),   // net, tokens, fee, reserve, balance, gross
      event(0xa0a0a020n, 400n, 97n, 3n, 1n, 1n, 100n),       // tokens, net, fee, reserve, balance, gross
    ));
    expect(out).toEqual([
      expect.objectContaining({ curve: "CURVE", lt: "100", side: "buy", ton: "1000", base: "970", tokens: "5000", ts: 1_800_000_000 }),
      expect.objectContaining({ lt: "101", side: "sell", ton: "100", base: "100", tokens: "400" }),
    ]);
    expect(out[0].wallet).toBe(who.toString({ bounceable: false }));
  });
  it("ignores other messages and unreadable events", () => {
    const other = { info: { type: "internal" }, body: beginCell().endCell() };
    const broken = { info: { type: "external-out", dest: { value: 0xa0a0a011n } }, body: beginCell().endCell() };
    expect(bundle.tradesOf("CURVE", tx(other, broken, event(0xa0a0b070n)))).toEqual([]);
  });
});

describe("refresh lease", () => {
  it("does not refresh while another server holds the lease", async () => {
    query.mockImplementation(async (sql: unknown) => (String(sql).startsWith("SELECT snapshot") ? [{ snapshot: '{"coins":[],"updatedAt":7}' }] : []));
    await expect(refreshSnapshot()).resolves.toEqual({ coins: [], updatedAt: 7 });
    expect(query.mock.calls.some((c) => String(c[0]).includes("znbt_lease"))).toBe(true);
  });
});

describe("new coin alert", () => {
  it("lists only visible coins launched since the last message, oldest first", () => {
    const coins = [{ curve: "c", createdAt: 30 }, { curve: "a", createdAt: 10 }, { curve: "h", createdAt: 25 }, { curve: "b", createdAt: 20 }] as any[];
    expect(launchedSince(coins, 10, new Set(["h"])).map((c) => c.curve)).toEqual(["b", "c"]);
  });
});
