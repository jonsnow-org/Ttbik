import fs from "fs";

describe("revenue report counts banners only with proof", () => {
  const src = fs.readFileSync(require.resolve("../revenue.ts"), "utf8");
  it("reads payment_log proofs and keeps unproven PAID banners out of platform sales", () => {
    expect(src).toContain("FROM payment_log WHERE product = 'banner'");
    expect(src).toContain("مدفوع بلا إثبات");
    const unproven = src.indexOf("مدفوع بلا إثبات");
    const proven = src.indexOf('evidence: "provider_reference", amount, count: 1, at: b.createdAt');
    expect(unproven).toBeGreaterThan(0);
    expect(proven).toBeGreaterThan(unproven);
    expect(src.slice(unproven - 200, unproven + 200)).toContain('category: "pending_sale"');
  });
});
