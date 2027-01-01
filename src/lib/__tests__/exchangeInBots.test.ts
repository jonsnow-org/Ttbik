// Channels & groups exchange in both bots (owner 2026-12-25): a main-menu button in the jobs & store bot and the ads & earn bot,
// the first card on both Mini App homes, the asset market as its first tab, and the ranking + free audit inside it.
// Also the remote trades of the jobs bot (design, programming, translation…), whose tenders are not tied to an area.
import fs from "fs";
import path from "path";
import { EXCHANGE_BUTTON, isExchangeRequest } from "@/lib/botApp/buttons";
import { isPlatformServiceAction } from "@/lib/botApp/platformServices";
import { topicOf } from "@/lib/channels/directory";
import { PROFESSIONAL_CATEGORIES, REMOTE_CATEGORIES, isRemoteCategory } from "@/lib/jobs/core";
import { BUSINESS_REMOTE_CATEGORIES, businessServiceIntakeHint, isBusinessRemoteCategory } from "@/lib/businessServices";

const SRC = path.join(__dirname, "..", "..");
const read = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf8");

describe("exchange is visible in both bots and both Mini Apps", () => {
  it("the button opens it, the old label and /exchange too", () => {
    expect(isExchangeRequest(EXCHANGE_BUTTON)).toBe(true);
    expect(isExchangeRequest("📣 بورصة القنوات")).toBe(true);
    expect(isExchangeRequest("/exchange")).toBe(true);
    expect(isExchangeRequest("مرحبا")).toBe(false);
  });
  it("is on both main menus", () => {
    expect(read("lib/jobsBotLogic.ts")).toMatch(/\.text\(EXCHANGE_BUTTON\)\.row\(\)/);
    expect(read("lib/adBotLogic.ts")).toMatch(/\.text\(EXCHANGE_BUTTON\)\.row\(\)/);
  });
  it("is the first card on both Mini App homes and opens on the asset market", () => {
    expect(read("app/bot-app/[botId]/JobsMiniApp.tsx")).toContain("<ExchangeHero />");
    expect(read("app/bot-app/[botId]/BotMiniApp.tsx")).toContain("<ExchangeHero />");
    expect(read("app/bot-app/[botId]/Exchange.tsx")).toMatch(/TABS\.includes\(initialTab as Tab\) \? \(initialTab as Tab\) : "assets"/);
  });
  it("ranking and audit go through the shared platform services", () => {
    expect(isPlatformServiceAction("ex_rank")).toBe(true);
    expect(isPlatformServiceAction("ex_audit")).toBe(true);
  });
});

describe("channel topics", () => {
  it("guesses a topic from the title and description", () => {
    expect(topicOf("عاجل سوريا", "")).toBe("news");
    expect(topicOf("وظائف دمشق", "فرص عمل يومية")).toBe("jobs");
    expect(topicOf("Channel", "")).toBe("other");
  });
});

describe("remote trades in the jobs bot", () => {
  it("are offered in the trade list and recognised loosely", () => {
    for (const r of REMOTE_CATEGORIES) expect(PROFESSIONAL_CATEGORIES).toContain(r);
    expect(isRemoteCategory("مترجم")).toBe(true);
    expect(isRemoteCategory("تصميم شعارات عن بعد")).toBe(true);
    expect(isRemoteCategory("سباك")).toBe(false);
    expect(isRemoteCategory("فني كمبيوتر وموبايل")).toBe(false);
  });

  it("exposes the six shared B2B specialties in professional profiles and remote tender matching", () => {
    expect(BUSINESS_REMOTE_CATEGORIES).toEqual([
      "إدارة متاجر واتساب وإنستغرام",
      "تنظيف بيانات وأتمتة أعمال",
      "بحث موردين في تركيا",
      "تنسيق شحنات الاستيراد",
      "ترجمة العقود والمستندات التجارية عربي–تركي",
      "تدريب مهارات تطبيقية",
    ]);
    for (const category of BUSINESS_REMOTE_CATEGORIES) {
      expect(isBusinessRemoteCategory(category)).toBe(true);
      expect(REMOTE_CATEGORIES).toContain(category);
      expect(PROFESSIONAL_CATEGORIES).toContain(category);
      expect(isRemoteCategory(category)).toBe(true);
    }
  });

  it("shows useful category-specific prompts without collecting sensitive credentials", () => {
    const hints = BUSINESS_REMOTE_CATEGORIES.map((category) => businessServiceIntakeHint(category));
    expect(hints.every((hint) => typeof hint === "string" && hint.length > 20)).toBe(true);
    expect(new Set(hints).size).toBe(BUSINESS_REMOTE_CATEGORIES.length);
    expect(businessServiceIntakeHint("سباك")).toBeNull();
    expect(businessServiceIntakeHint("تنظيف بيانات وأتمتة أعمال")).toContain("كلمات مرور");
  });

  it("records actual service request, bid, award and provider-registration events", () => {
    const work = read("app/bot-app/[botId]/JobsWork.tsx");
    const mini = read("app/bot-app/[botId]/JobsMiniApp.tsx");
    const dashboard = read("app/admin/analytics/AnalyticsDashboard.tsx");
    for (const event of [
      "business_service_tender_posted",
      "business_service_bid_submitted",
      "business_service_awarded",
    ]) expect(work).toContain(`trackEvent("${event}")`);
    expect(mini).toContain('trackEvent("business_services_provider_profile_saved")');
    expect(dashboard).toContain('business_services_provider_profile_saved');
    expect(dashboard).toContain('business_service_awarded');
  });
});
