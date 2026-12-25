// «مدينتك» (2026-12-25): rules for visitor reports (lira price, neighbourhood services), Syrian city matching, channel topics and
// remote trades in the jobs bot.
import { agoAr, areaStatuses, median, normalizeArea, validSypRate } from "@/lib/local/crowdRules";
import { cityOfText, foldArabic, nearestCity, syriaCity } from "@/lib/local/syriaCities";
import { topicOf } from "@/lib/channels/directory";
import { PROFESSIONAL_CATEGORIES, REMOTE_CATEGORIES, isRemoteCategory } from "@/lib/jobs/core";
import { publicText } from "@/lib/local/cityMarket";

describe("neighbourhood names", () => {
  it("keeps a plain name and strips links, digits and symbols", () => {
    expect(normalizeArea("  المزة  ")).toBe("المزة");
    expect(normalizeArea("المزة 86 https://x.y")).toBe("المزة");
    expect(normalizeArea("ا")).toBeNull();
  });
  it("refuses security news but keeps names that only look alike", () => {
    expect(normalizeArea("حاجز المزة")).toBeNull();
    expect(normalizeArea("قصف في الحي")).toBeNull();
    expect(normalizeArea("الجيش")).toBeNull();
    expect(normalizeArea("الأمين")).toBe("الأمين");
    expect(normalizeArea("الثامن من آذار")).toBe("الثامن من آذار");
  });
});

describe("lira reports", () => {
  it("accepts figures near the official rate and refuses typos", () => {
    expect(validSypRate("120", 110)).toBe(120);
    expect(validSypRate("١٢٠", 110)).toBe(120);
    expect(validSypRate("12,000", 110)).toBeNull();   // old-lira figure
    expect(validSypRate("10", 110)).toBeNull();
    expect(validSypRate("-5", null)).toBeNull();
    expect(validSypRate("13000", null)).toBe(13000);
  });
  it("median ignores one wild report", () => {
    expect(median([110, 112, 900])).toBe(112);
    expect(median([])).toBeNull();
  });
});

describe("service states", () => {
  const now = Date.parse("2026-12-25T12:00:00Z");
  const at = (min: number) => new Date(now - min * 60_000);
  it("majority of recent reports wins, newest breaks a tie", () => {
    const s = areaStatuses([
      { area: "المزة", kind: "power", state: "on", at: at(5) },
      { area: "المزة", kind: "power", state: "off", at: at(10) },
      { area: "المزة", kind: "power", state: "off", at: at(20) },
      { area: "باب توما", kind: "water", state: "on", at: at(30) },
    ], now);
    const mazzeh = s.find((x) => x.area === "المزة")!;
    expect(mazzeh.services.power?.state).toBe("off");
    expect(mazzeh.services.power?.reports).toBe(3);
    const tie = areaStatuses([{ area: "x y", kind: "internet", state: "on", at: at(1) }, { area: "x y", kind: "internet", state: "off", at: at(2) }], now);
    expect(tie[0].services.internet?.state).toBe("on");
  });
  it("an old single report still shows with its time", () => {
    const s = areaStatuses([{ area: "الحمدانية", kind: "power", state: "on", at: at(300) }], now);
    expect(s[0].services.power?.state).toBe("on");
    expect(agoAr(s[0].services.power!.at, now)).toBe("قبل 5 ساعة");
  });
});

describe("Syrian cities", () => {
  it("matches free-text places, most specific alias first", () => {
    expect(cityOfText("ريف دمشق، جرمانا")?.slug).toBe("rif-dimashq");
    expect(cityOfText("دمشق - المزة")?.slug).toBe("damascus");
    expect(cityOfText("حماه")?.slug).toBe("hama");
    expect(cityOfText("ادلب")?.slug).toBe("idlib");
    expect(cityOfText("القاهرة")).toBeNull();
    expect(foldArabic("إدلب")).toBe(foldArabic("ادلب"));
  });
  it("finds the nearest city to a point", () => {
    expect(nearestCity(36.2, 37.15)?.slug).toBe("aleppo");
    expect(nearestCity(30.04, 31.23)).toBeNull();
    expect(syriaCity("homs")?.nameAr).toBe("حمص");
  });
});

describe("public text", () => {
  it("never shows phone numbers, handles or links", () => {
    const t = publicText("اتصل 0933 123 456 أو @ahmad https://wa.me/1 مشفى المواساة");
    expect(t).not.toMatch(/\d{3}|@|https?:/);
    expect(t).toContain("مشفى المواساة");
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
});
