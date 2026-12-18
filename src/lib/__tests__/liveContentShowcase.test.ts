import { EDU_BADGE, educationalItems, houseAds, houseProducts, houseServices, normalizeExternalJobs } from "@/lib/liveContent/showcase";

describe("live content showcase (honest filler)", () => {
  const sections = ["jobs", "store", "wanted", "shops", "channels", "ads"] as const;
  it("every educational item carries the visible badge, has no link and names only samples", () => {
    for (const lang of ["ar", "en"] as const) for (const s of sections) {
      const items = educationalItems(s, lang);
      expect(items.length).toBeGreaterThan(0);
      for (const x of items) {
        expect(x.kind).toBe("educational");
        expect(x.badge).toBe(EDU_BADGE[lang]);
        expect(x.url).toBeUndefined();
        expect(x.title + x.sub).toMatch(lang === "ar" ? /مثال/ : /Sample/);
      }
    }
  });
  it("house items are real links to the owner's own things and never Sham Pro, Qalam, Sham 1 or Nova", () => {
    const all = [...houseAds("ar", 50), ...houseAds("en", 50), ...houseServices("ar"), ...houseProducts("ar")];
    expect(all.length).toBeGreaterThan(5);
    for (const x of all) {
      expect(x.kind).toBe("house");
      expect(x.url).toMatch(/^https?:\/\//);
      expect(x.title + " " + x.sub + " " + x.url).not.toMatch(/sham ?pro|شام برو|qalam|قلم|nova|نوفا|sham ?1|شام 1|Sham_test0/i);
    }
    expect(houseAds("ar")[0].url).toMatch(/\/sponsor/);
  });
  it("external jobs keep their source, dedupe and expire stale postings", () => {
    const now = Date.parse("2026-12-17T00:00:00Z");
    const remotive = { jobs: [
      { id: 1, url: "https://remotive.com/1", title: "Backend Engineer", company_name: "Acme", candidate_required_location: "Worldwide", publication_date: "2026-12-15T00:00:00" },
      { id: 2, url: "https://remotive.com/2", title: "Old Job", company_name: "X", publication_date: "2026-09-01T00:00:00" },
    ] };
    const arbeitnow = { data: [
      { slug: "a", url: "https://arbeitnow.com/a", title: "Backend Engineer", company_name: "Acme", remote: true, created_at: now / 1000 - 3600 },
      { slug: "b", url: "https://arbeitnow.com/b", title: "Onsite only", company_name: "Y", remote: false, created_at: now / 1000 },
    ] };
    const out = normalizeExternalJobs(remotive, arbeitnow, now);
    expect(out).toHaveLength(1);
    expect(out[0].kind).toBe("external");
    expect(["Remotive", "Arbeitnow"]).toContain(out[0].source);
  });
});
