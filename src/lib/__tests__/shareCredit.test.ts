import { withSiteLink } from "../shareCredit";

describe("tool results carry the site's link", () => {
  const g = globalThis as unknown as { window?: unknown };
  afterEach(() => { delete g.window; });
  it("adds one line with the tool's page on the public address", () => {
    g.window = { location: { pathname: "/free-tools/zakat-calculator" } };
    const out = withSiteLink("مبلغ الزكاة: 25");
    expect(out.startsWith("مبلغ الزكاة: 25\n\n")).toBe(true);
    expect(out).toMatch(/أداة مجانية من شام AI: https:\/\/[^\s]+\/free-tools\/zakat-calculator$/);
    expect(out).not.toMatch(/ttbik\.vercel\.app/);
    expect(withSiteLink(out)).toBe(out);
  });
  it("leaves the text alone outside the browser", () => {
    expect(withSiteLink("x")).toBe("x");
  });
});
