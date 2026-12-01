import { catalogItems, catalogProjects, familyBrief, mergePortfolio, modelBriefs, toolItems } from "@/lib/promoKnowledge";

describe("promotion knowledge of our work", () => {
  it("reads the catalog (jobs, store family, Sham AI, Literium…) with real links", () => {
    const items = catalogItems();
    expect(items.length).toBeGreaterThanOrEqual(10);
    expect(items.some((p) => /jobs|وظائف|store|المتجر|Jobs/i.test(`${p.id} ${p.title}`))).toBe(true);
    expect(items.every((p) => p.link.startsWith("http"))).toBe(true);
    expect(catalogProjects().every((p) => p.id <= -100 && p.enabled)).toBe(true);
  });
  it("describes Nova and Sham Pro, and never Sham 1", () => {
    const b = modelBriefs();
    expect(b.map((x) => x.id).sort()).toEqual(["nova", "sham_v2"]);
    expect(familyBrief()).toMatch(/شام برو/);
    expect(familyBrief()).toMatch(/نوفا/);
    expect(b.every((x) => x.id !== "sham" && x.title !== "شام")).toBe(true);
    expect(modelBriefs().map((x) => x.id)).not.toContain("sham");
  });
  it("merges the owner's projects with the catalog and the free tools without repeating a link", () => {
    const owner = [{ id: 1, title: "Jobs", link: "https://t.me/JobsBot", pitch: "وظائف", enabled: true }];
    const all = mergePortfolio(owner);
    expect(all[0].id).toBe(1);
    expect(all.length).toBeGreaterThan(toolItems().length);
    const links = all.map((p) => p.link.replace(/\/$/, "").toLowerCase());
    expect(new Set(links).size).toBe(links.length);
    expect(mergePortfolio([{ ...owner[0], enabled: false }]).every((p) => p.id !== 1)).toBe(true);
  });
});
