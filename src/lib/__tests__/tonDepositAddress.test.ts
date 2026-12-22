import fs from "fs";

jest.mock("@/lib/prisma", () => ({ prisma: {} }));
import { depositWalletAddress, getMasterHotWalletAddress, isTonDepositConfigured } from "@/services/ton-service";

const OWNER_TON = "UQBozy30Y9PTKisPVc5-bP_21vus2gSdgzcr7meRLHDOxUWB";
describe("TON deposits go to the owner's wallet; the env hot wallet only sends", () => {
  const keep = { ...process.env };
  afterEach(() => { process.env = { ...keep }; });
  it("shows and scans the owner's receiving wallet whatever the env says", () => {
    process.env.MASTER_HOT_WALLET_ADDRESS = "UQAzk8YdAM2mlvC11FsKVt2TV7N200bUfICuEYw4vQM9c9Z2";
    expect(depositWalletAddress()).toBe(OWNER_TON);
    expect(getMasterHotWalletAddress()).toBe(OWNER_TON);
    expect(isTonDepositConfigured()).toBe(true);
  });
  it("every deposit scan and display uses it, sending checks still use the hot wallet", () => {
    const rd = (p: string) => fs.readFileSync(require.resolve(p), "utf8");
    expect(rd("../../services/ton-service.ts")).toContain("const hotWallet = depositWalletAddress();");
    expect(rd("../../services/jobsTonService.ts")).toContain("tonReceiveAddress() ||");
    expect(rd("../../services/marriageTonService.ts")).toContain("tonReceiveAddress() ||");
    for (const f of ["../../app/api/cron/ton-deposits/route.ts", "../../app/api/cron/jobs-ton-deposits/route.ts", "../../app/api/cron/marriage-ton-deposits/route.ts"]) expect(rd(f)).toContain("isTonDepositConfigured()");
    expect(rd("../../lib/autoApprove/withdrawAuto.ts")).toContain("ton.isNativeTonConfigured()");
  });
});
