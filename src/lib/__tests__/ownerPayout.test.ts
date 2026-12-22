jest.mock("@/lib/prisma", () => ({
  prisma: { platformSettings: { findUnique: jest.fn() } },
}));

import { prisma } from "@/lib/prisma";
import { OWNER_USDT_TRC20 } from "@/lib/usdtWallet";
import { ownerPayoutAddress, ownerWalletSummary } from "@/lib/ownerPayout";

describe("AD_BOT platform revenue destination", () => {
  const keep = { ...process.env };
  const findUnique = prisma.platformSettings.findUnique as jest.Mock;

  beforeEach(() => findUnique.mockReset());
  afterEach(() => { process.env = { ...keep }; });

  it("always uses the owner's confirmed TRON receiver, regardless of legacy TON payout settings", () => {
    process.env.OWNER_PAYOUT_WALLET = "UQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";
    process.env.OWNER_CWALLET_ADDRESS = "UQBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB";
    expect(ownerPayoutAddress()).toBe("TYoZe1S3cpzCzmuP2qdQLGvVRysm9XJ4Nu");
    expect(OWNER_USDT_TRC20).toBe("TYoZe1S3cpzCzmuP2qdQLGvVRysm9XJ4Nu");
  });

  it("reads only the platform net-profit accumulator, not user or creator balances", async () => {
    findUnique.mockResolvedValueOnce({ accumulatedOwnerProfit: 12.3456 });
    await expect(ownerWalletSummary()).resolves.toEqual({ address: "TYoZe1S3cpzCzmuP2qdQLGvVRysm9XJ4Nu", accumulatedUsd: 12.3456 });
    expect(findUnique).toHaveBeenCalledWith({ where: { id: 1 }, select: { accumulatedOwnerProfit: true } });
  });

  it("reports zero when the platform accumulator row is absent", async () => {
    findUnique.mockResolvedValueOnce(null);
    await expect(ownerWalletSummary()).resolves.toEqual({ address: "TYoZe1S3cpzCzmuP2qdQLGvVRysm9XJ4Nu", accumulatedUsd: 0 });
  });
});
