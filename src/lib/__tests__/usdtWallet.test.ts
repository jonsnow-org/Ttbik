import { OWNER_USDT_TRC20, usdtAddress, usdtNetwork } from "@/lib/usdtWallet";
import { isValidTronPayoutAddress } from "@/lib/channels/payoutAddress";

describe("usdtWallet", () => {
  const keep = { ...process.env };
  afterEach(() => { process.env = { ...keep }; });

  it("uses the owner's checksum-valid TRON receiver even when legacy env values point elsewhere", () => {
    process.env.USDT_ADDRESS = "TSVES7iRYHCrGbJ9UzJzxypDXQY65KTgsn";
    process.env.DEPOSIT_TRON_ADDRESS = "TSVES7iRYHCrGbJ9UzJzxypDXQY65KTgsn";
    expect(OWNER_USDT_TRC20).toBe("TYoZe1S3cpzCzmuP2qdQLGvVRysm9XJ4Nu");
    expect(usdtAddress()).toBe("TYoZe1S3cpzCzmuP2qdQLGvVRysm9XJ4Nu");
    expect(isValidTronPayoutAddress(usdtAddress())).toBe(true);
  });

  it("always labels this address TRC20, never ERC20/BEP20 from env", () => {
    process.env.USDT_NETWORK = "ERC20";
    expect(usdtNetwork()).toBe("TRC20");
  });
});
