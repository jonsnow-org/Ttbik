jest.mock("@/lib/prisma", () => ({ prisma: {} }));
import { deriveAtomic, formatAtomic, findPayment, receiveAddress, availableChains } from "@/lib/chainDeposits";

describe("deriveAtomic", () => {
  it("USDT: requested dollars plus a sub-cent suffix", () => {
    const a = deriveAtomic("USDT_TRC20", 10, 1, () => 0);
    expect(a).toBe(10_000_000 + 1); // 10.000001
    const b = deriveAtomic("USDT_TRC20", 10, 1, () => 0.9999);
    expect(b).toBeGreaterThan(10_000_000);
    expect(b).toBeLessThan(10_010_000);
  });
  it("TRX: converts at the given rate, suffix below one cent step", () => {
    const a = deriveAtomic("TRX", 10, 0.25, () => 0); // 40 TRX
    expect(a).toBe(40_000_000 + 1);
  });
  it("DOGE: eight decimals, suffix below 0.001 DOGE", () => {
    const a = deriveAtomic("DOGE", 10, 0.2, () => 0.5); // 50 DOGE
    expect(a).toBeGreaterThan(50 * 1e8);
    expect(a - 50 * 1e8).toBeLessThan(100_000);
  });
  it("never rounds a request to zero", () => expect(deriveAtomic("DOGE", 0.0000001, 1000, () => 0)).toBeGreaterThan(0));
});

describe("formatAtomic", () => {
  it("prints exact decimals", () => {
    expect(formatAtomic("USDT_TRC20", 10_000_001)).toBe("10.000001");
    expect(formatAtomic("TRX", 999)).toBe("0.000999");
    expect(formatAtomic("DOGE", 5_000_000_123)).toBe("50.00000123");
  });
});

describe("findPayment", () => {
  const req = { id: "r", chain: "USDT_TRC20" as const, atomic: 10_000_123, createdMs: 1_000_000 };
  const t = (hash: string, atomic: number, tsMs: number) => ({ hash, atomic, tsMs });
  it("matches only the exact amount", () => {
    expect(findPayment(req, [t("a", 10_000_000, 2_000_000), t("b", 10_000_123, 2_000_000)], new Set())?.hash).toBe("b");
    expect(findPayment(req, [t("a", 10_000_124, 2_000_000)], new Set())).toBeNull();
  });
  it("ignores transfers from before the request", () => expect(findPayment(req, [t("old", 10_000_123, 500_000)], new Set())).toBeNull());
  it("tolerates two minutes of clock slack", () => expect(findPayment(req, [t("x", 10_000_123, 1_000_000 - 100_000)], new Set())?.hash).toBe("x"));
  it("never reuses a hash already credited", () => expect(findPayment(req, [t("a", 10_000_123, 2_000_000)], new Set(["a"]))).toBeNull());
});

describe("receiveAddress", () => {
  const keep = { ...process.env };
  afterEach(() => { process.env = { ...keep }; });

  const OWNER = { USDT: "TYoZe1S3cpzCzmuP2qdQLGvVRysm9XJ4Nu", DOGE: "DNKS3nDN7EvXUhaLRPC7eGfdxmCz1LEtmR", TON: "UQBozy30Y9PTKisPVc5-bP_21vus2gSdgzcr7meRLHDOxUWB" };

  it("routes USDT and TRX to the same canonical receiver, ignoring stale overrides", () => {
    process.env.USDT_ADDRESS = "TSVES7iRYHCrGbJ9UzJzxypDXQY65KTgsn";
    process.env.DEPOSIT_TRON_ADDRESS = "TSVES7iRYHCrGbJ9UzJzxypDXQY65KTgsn";
    expect(receiveAddress("USDT_TRC20")).toBe(OWNER.USDT);
    expect(receiveAddress("TRX")).toBe(OWNER.USDT);
    process.env.DEPOSIT_TRON_ADDRESS = "not-valid";
    expect(receiveAddress("TRX")).toBe(OWNER.USDT);
  });

  it("every network has exactly one committed owner address; environment overrides are ignored (owner, 2026-12-22)", () => {
    process.env.DEPOSIT_DOGE_ADDRESS = "DRSfTbqVgXdLrndceTdQC9mFFhvtzf5WBz";
    process.env.MASTER_HOT_WALLET_ADDRESS = "UQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";
    expect(receiveAddress("DOGE")).toBe(OWNER.DOGE);
    expect(receiveAddress("TON")).toBe(OWNER.TON);
    expect(availableChains().sort()).toEqual(["DOGE", "TON", "TRX", "USDT_TRC20"]);
  });

  it("TON amounts: nine decimals, a 0.01 TON step and a suffix that never reaches the next step", () => {
    const a = deriveAtomic("TON", 10, 2, () => 0);        // 5 TON
    expect(a).toBe(5_000_000_000 + 1);
    const b = deriveAtomic("TON", 10, 2, () => 0.9999999);
    expect(b - 5_000_000_000).toBeLessThan(10_000_000);
    expect(formatAtomic("TON", 5_000_000_001)).toBe("5.000000001");
  });
});
