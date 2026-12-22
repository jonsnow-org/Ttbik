import fs from "fs";
import { classifyAd, parseReviewConfig, DEFAULT_REVIEW } from "@/lib/adAutoReview";

const ok = { targetUrl: "https://example.com/offer", altText: "خصم 20% على الدورات", bannerUrl: "https://x.supabase.co/a.png", kind: "image" };
const page = { status: 200, text: "Welcome to our courses" };

describe("classifyAd", () => {
  it("approves a plain, healthy banner", () => {
    expect(classifyAd(ok, page).verdict).toBe("approve");
  });
  it("allows a banner whose title only hints at adult content to attract subscribers (owner decision 2026-12-15)", () => {
    const v = classifyAd({ ...ok, kind: "video", altText: "🔞 She couldn't control herself جارتي ما قدرتش تمسك نفسها", targetUrl: "https://blog.example.com/2026/11/x.html" }, page);
    expect(v.verdict).toBe("approve");
  });
  it("rejects bad destinations: not http, IP, localhost, credentials, executables, admin paths", () => {
    for (const u of ["javascript:alert(1)", "ftp://x.com/a", "http://192.168.1.5/a", "http://localhost/x", "https://user:pw@example.com/", "https://example.com/app.apk", "https://ttbik.vercel.app/admin/ads"]) {
      expect(classifyAd({ ...ok, targetUrl: u }, page, DEFAULT_REVIEW, ["ttbik.vercel.app"]).verdict).toBe("reject");
    }
  });
  it("rejects scam patterns and illegal goods found on the target page", () => {
    expect(classifyAd(ok, { status: 200, text: "Enter your seed phrase to claim your airdrop" }).verdict).toBe("reject");
    expect(classifyAd(ok, { status: 200, text: "fresh CVV fullz available" }).verdict).toBe("reject");
  });
  it("a dead page (404) is rejected, an unreachable or 5xx one is only held", () => {
    expect(classifyAd(ok, { status: 404, text: "" }).verdict).toBe("reject");
    expect(classifyAd(ok, "unreachable").verdict).toBe("hold");
    expect(classifyAd(ok, { status: 503, text: "" }).verdict).toBe("hold");
  });
  it("a shortened link is approved with a note, not rejected", () => {
    const v = classifyAd({ ...ok, targetUrl: "https://bit.ly/abc" }, page);
    expect(v.verdict).toBe("approve"); expect(v.soft.length).toBe(1);
  });
});

describe("review config and wiring", () => {
  it("defaults to automatic; tolerates junk", () => {
    expect(parseReviewConfig(undefined)).toEqual({ auto: true });
    expect(parseReviewConfig("not json")).toEqual({ auto: true });
    expect(parseReviewConfig('{"auto":false}')).toEqual({ auto: false });
  });
  it("every payment path reviews before it asks the owner, and the cron sweeps the waiting ones", () => {
    const ads = fs.readFileSync(require.resolve("../siteAds.ts"), "utf8");
    expect((ads.match(/autoReviewSiteAd\\(code\\)/g) || []).length).toBe(2);
    expect(fs.readFileSync(require.resolve("../../app/api/cron/auto-money/route.ts"), "utf8")).toContain("sweepAdReviews");
  });
  it("the admin queue exposes automatic-review state and manually confirmed payments then enter that review", () => {
    const ads = fs.readFileSync(require.resolve("../../app/api/admin/ads/route.ts"), "utf8");
    expect(ads).toContain("reviewConfig()");
    expect(ads).toContain("automaticReview: review.auto");
    expect(ads).toContain("autoReviewSiteAd(code)");
  });
});
