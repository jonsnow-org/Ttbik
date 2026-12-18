import { toolMeta } from "@/lib/toolMeta";

// Arabic tool pages that set only their canonical had no hreflang to their English version (live 2026-12-17).
describe("toolMeta hreflang", () => {
  it("adds the English pair when the page sets only its canonical", () => {
    const m = toolMeta("date-difference", { title: "x", alternates: { canonical: "/free-tools/date-difference" } });
    const alt = m.alternates as { canonical: string; languages: Record<string, string> };
    expect(alt.canonical).toBe("/free-tools/date-difference");
    expect(alt.languages.en).toMatch(/\/en\/free-tools\/date-difference$/);
    expect(alt.languages["x-default"]).toMatch(/\/free-tools\/date-difference$/);
  });
  it("maps a renamed English slug (name-decorator -> fancy-text)", () => {
    const alt = toolMeta("name-decorator", { title: "x", alternates: { canonical: "/free-tools/name-decorator" } }).alternates as { languages: Record<string, string> };
    expect(alt.languages.en).toMatch(/\/en\/free-tools\/fancy-text$/);
  });
  it("keeps a page's own languages and leaves tools without an English page alone", () => {
    const own = { canonical: "/c", languages: { ar: "/a" } };
    expect(toolMeta("qr-generator", { title: "x", alternates: own }).alternates).toBe(own);
    const alt = toolMeta("logo-generator", { title: "x", alternates: { canonical: "/free-tools/logo-generator" } }).alternates as { languages?: unknown };
    expect(alt.languages).toBeUndefined();
  });
});
