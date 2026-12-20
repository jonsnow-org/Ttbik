import fs from "fs";
import { AD_PLANS } from "@/lib/siteAds";

const rd = (p: string) => fs.readFileSync(require.resolve(p), "utf8");
describe("advertiser SEO", () => {
  it("the banner page prices come from the same plans the order route charges", () => {
    expect(rd("../../components/advertise/BannerLanding.tsx")).toContain("AD_PLANS.map");
    expect(AD_PLANS.map((p) => p.price)).toEqual([15, 25, 40]);
    // the static copy in descriptions and the FAQ must agree with the plans
    for (const f of ["../../app/advertise/banner/page.tsx", "../../app/en/advertise/banner/page.tsx"]) {
      const src = rd(f);
      for (const p of AD_PLANS) expect(src).toContain(`$${p.price}`.replace("$", src.includes("15$") ? "" : "$"));
    }
  });
  it("both languages have a banner page with page-specific Open Graph, canonical and hreflang pair", () => {
    for (const f of ["../../app/advertise/banner/page.tsx", "../../app/en/advertise/banner/page.tsx"]) {
      const src = rd(f);
      expect(src).toContain("openGraph");
      expect(src).toContain("canonical");
      expect(src).toContain("languages");
    }
  });
  it("structured data: Service with offers, FAQPage and BreadcrumbList", () => {
    const src = rd("../../components/advertise/BannerLanding.tsx");
    for (const t of ['"Service"', '"FAQPage"', '"BreadcrumbList"', '"Offer"']) expect(src).toContain(t);
  });
  it("the pages are in the sitemap and llms.txt and linked from the advertise pages", () => {
    expect(rd("../../app/sitemap.ts")).toContain("/advertise/banner");
    expect(rd("../../app/sitemap.ts")).toContain("/en/advertise/banner");
    expect(rd("../../app/llms.txt/route.ts")).toContain("/advertise/banner");
    expect(rd("../../app/advertise/page.tsx")).toContain('href="/advertise/banner"');
    expect(rd("../../app/en/advertise/page.tsx")).toContain('href="/en/advertise/banner"');
    expect(rd("../../app/advertise/page.tsx")).toContain("openGraph");
  });
});
