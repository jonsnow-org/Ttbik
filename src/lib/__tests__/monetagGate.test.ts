import { inPagePushZone, siteZones, GATE_HOST, MINI_APP_REWARDED_ZONE, isMiniAppHome, isAutomatedBrowser } from "../monetagGate";

describe("Monetag zones", () => {
  it("loads each address's own zones and never on private or money pages", () => {
    expect(siteZones("ttbik.vercel.app", "/")).toEqual({ inPagePush: "12517122", vignette: "12517123" });
    expect(siteZones(GATE_HOST, "/free-tools/zakat-calculator")).toEqual({ inPagePush: "12517124", vignette: "12517129" });
    expect(inPagePushZone(GATE_HOST, "/mini-app")).toBe("12517124");
    expect(siteZones("ttbik-git-x.vercel.app", "/")).toBeNull();
    expect(siteZones("3000-x.instabox.tech", "/")).toBeNull();
    for (const p of ["/admin", "/admin/bots", "/match-app/x", "/pay/1", "/order/A", "/service/media-bot-premium", "/zenobia/x.html", "/api/x", "/fadaa", "/remit", "/shop/x", "/advertise"]) expect(siteZones(GATE_HOST, p)).toBeNull();
    expect(inPagePushZone(GATE_HOST, "/payments-guide")).toBe("12517124");   // a prefix must be a whole path segment
    // English pages carry ads too, with the same exclusions as their Arabic pages
    expect(siteZones(GATE_HOST, "/en")).toEqual({ inPagePush: "12517124", vignette: "12517129" });
    expect(siteZones(GATE_HOST, "/en/free-tools/zakat-calculator")).toEqual({ inPagePush: "12517124", vignette: "12517129" });
    for (const p of ["/en/advertise", "/en/pay/1", "/admin-tools", "/admin-tools/athar-bot", "/coder-app", "/nova"]) expect(siteZones(GATE_HOST, p)).toBeNull();
    expect(siteZones(GATE_HOST, "/english-guide")).not.toBeNull();
  });
  it("has a Mini App zone", () => {
    expect(MINI_APP_REWARDED_ZONE).toMatch(/^\d+$/);
  });
});

describe("Mini App ad screens", () => {
  it("shows ads on app screens but never on chats or money steps", () => {
    for (const [p, q] of [["/mini-app", ""], ["/fadaa", ""], ["/match-app/x", ""], ["/bot-app/x", "?s=earn"], ["/bot-app/x", "?s=khatma"]]) expect(isMiniAppHome(p, q)).toBe(true);
    for (const [p, q] of [["/bot-app/x", "?s=wallet"], ["/bot-app/x", "?s=exchange"], ["/bot-app/x", "?s=remit"], ["/bot-app/x", "?pay=1"], ["/mini-app", "?chat=1"], ["/admin", ""], ["/pay/1", ""], ["/coder-app", ""]]) expect(isMiniAppHome(p, q)).toBe(false);
  });
});

describe("no ads in Sham Pro's app or the model screens (owner 2026-12-19)", () => {
  it("the site zones and the Mini App ads both stay off /coder-app and /nova", () => {
    expect(siteZones("ttbik.vercel.app", "/coder-app")).toBeNull();
    expect(siteZones("ttbik.vercel.app", "/nova/dashboard")).toBeNull();
    expect(isMiniAppHome("/coder-app", "")).toBe(false);
  });
});

describe("automated browsers", () => {
  it("never loads ad code for our own checks, headless browsers or crawlers", () => {
    expect(isAutomatedBrowser({ webdriver: true, userAgent: "Mozilla/5.0 Chrome/131" })).toBe(true);
    expect(isAutomatedBrowser({ userAgent: "Mozilla/5.0 (X11; Linux x86_64) Chrome/131 Safari/537.36 sham-pages-smoke" })).toBe(true);
    expect(isAutomatedBrowser({ userAgent: "Mozilla/5.0 HeadlessChrome/131" })).toBe(true);
    expect(isAutomatedBrowser({ userAgent: "Googlebot/2.1" })).toBe(true);
    expect(isAutomatedBrowser({ webdriver: false, userAgent: "Mozilla/5.0 (Linux; Android 14) Chrome/131 Mobile Safari/537.36" })).toBe(false);
  });
});

describe("site tags load once per document (2026-12-27)", () => {
  it("never removes and re-adds the tags on a link move, and leaves an excluded page clean", () => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const src: string = require("fs").readFileSync(require("path").join(__dirname, "../../components/MonetagInPagePush.tsx"), "utf8");
    expect(src).toContain("loadedInThisDocument");
    expect(src).not.toMatch(/\.remove\(\)/);
    expect(src).toContain("window.location.replace(window.location.href)");
  });
});
