import { CHANNEL_CHANGELOG } from "../channelChangelog";

describe("public channel changelog", () => {
  it("prioritizes the current advertiser and business-services campaigns", () => {
    expect(CHANNEL_CHANGELOG[0]).toMatchObject({
      id: "2027-01-01-banner-inventory",
      url: "https://ttbik-gate.jonsnowx1r.workers.dev/advertise/banner",
    });
    expect(CHANNEL_CHANGELOG[1]).toMatchObject({
      id: "2027-01-01-business-services",
      url: "https://ttbik-gate.jonsnowx1r.workers.dev/business-services",
    });
  });

  it("keeps stable announcement ids unique and public URLs complete", () => {
    const ids = CHANNEL_CHANGELOG.map((entry) => entry.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const entry of CHANNEL_CHANGELOG) {
      expect(entry.title.trim().length).toBeGreaterThan(0);
      expect(entry.body.trim().length).toBeGreaterThan(0);
      expect(entry.url).toMatch(/^https:\/\//);
    }
  });
});
