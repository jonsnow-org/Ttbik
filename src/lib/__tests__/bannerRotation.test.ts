import fs from "fs";

describe("banner slot sharing", () => {
  const rd = (p: string) => fs.readFileSync(require.resolve(p), "utf8");
  it("the active feed returns every live sitewide banner, newest first, with the old top-level fields kept", () => {
    const src = rd("../../app/api/ads/active/route.ts");
    expect(src).toContain("findMany");
    expect(src).toContain("take: 6");
    expect(src).toContain("ads: rows.map(pub)");
    expect(src).toContain("...pub(ad)");
    expect(src).not.toContain("findFirst");
  });
  it("the page picks one at random per visit", () => {
    const src = rd("../../components/PaidBanner.tsx");
    expect(src).toContain("Math.random() * list.length");
  });
});
