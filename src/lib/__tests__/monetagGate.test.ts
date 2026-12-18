import { inPagePushZone, siteZones, GATE_HOST, MINI_APP_REWARDED_ZONE } from "../monetagGate";

describe("Monetag zones", () => {
  it("loads each address's own zones and never on private or money pages", () => {
    expect(siteZones("ttbik.vercel.app", "/")).toEqual({ inPagePush: "12517122", vignette: "12517123" });
    expect(siteZones(GATE_HOST, "/free-tools/zakat-calculator")).toEqual({ inPagePush: "12517124", vignette: "12517129" });
    expect(inPagePushZone(GATE_HOST, "/mini-app")).toBe("12517124");
    expect(siteZones("ttbik-git-x.vercel.app", "/")).toBeNull();
    expect(siteZones("3000-x.instabox.tech", "/")).toBeNull();
    for (const p of ["/admin", "/admin/bots", "/match-app/x", "/pay/1", "/order/A", "/service/media-bot-premium", "/zenobia/x.html", "/api/x", "/fadaa", "/remit", "/shop/x", "/advertise"]) expect(siteZones(GATE_HOST, p)).toBeNull();
    expect(inPagePushZone(GATE_HOST, "/payments-guide")).toBe("12517124");   // a prefix must be a whole path segment
  });
  it("has a Mini App zone", () => {
    expect(MINI_APP_REWARDED_ZONE).toMatch(/^\d+$/);
  });
});
