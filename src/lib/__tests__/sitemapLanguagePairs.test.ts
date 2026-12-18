import { withLanguagePairs } from "@/lib/sitemapPairs";

describe("sitemap language pairs (hreflang)", () => {
  const b = "https://x.test";
  it("pairs the same path under /en, the home pages and an English tool with the Arabic tool it names", () => {
    const out = withLanguagePairs([
      { url: b }, { url: `${b}/en` }, { url: `${b}/news` }, { url: `${b}/en/news` }, { url: `${b}/khatma` },
      { url: `${b}/free-tools/bmi-calculator` }, { url: `${b}/en/free-tools/bmi-calculator` },
    ], b);
    const by = Object.fromEntries(out.map((r) => [r.url, r.alternates?.languages as Record<string, string> | undefined]));
    expect(by[b]).toEqual({ ar: b, en: `${b}/en`, "x-default": b });
    expect(by[`${b}/en`]).toEqual(by[b]);
    expect(by[`${b}/en/news`]).toEqual({ ar: `${b}/news`, en: `${b}/en/news`, "x-default": `${b}/news` });
    expect(by[`${b}/free-tools/bmi-calculator`]?.en).toBe(`${b}/en/free-tools/bmi-calculator`);
    expect(by[`${b}/khatma`]).toBeUndefined();                          // no English twin: no pair
  });
  it("keeps alternates an entry already lists", () => {
    const own = { languages: { ar: `${b}/a`, en: `${b}/en/b` } };
    const out = withLanguagePairs([{ url: `${b}/ai-tools`, alternates: own }, { url: `${b}/en/ai-tools` }], b);
    expect(out[0].alternates).toBe(own);
  });
});
