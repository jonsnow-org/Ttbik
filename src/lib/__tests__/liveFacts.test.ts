import { liveKinds, isLiveFactsAsk, liveFacts, formatLiveFacts, liveFactsAnswer, citesLiveNumber, liveSearchHits } from "@/lib/markets";
import { claimsPresentIsFuture } from "@/lib/shamReplyGuard";
import { shamClockLine } from "@/lib/shamPrompt";

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as unknown as Response;
const fakeFetch = (async (url: string) => {
  const u = String(url);
  if (u.includes("price/XAU")) return json({ price: 3657.82, updatedAt: "2026-12-16T21:19:06Z" });
  if (u.includes("price/XAG")) return json({ price: 42.3, updatedAt: "2026-12-16T21:19:06Z" });
  if (u.includes("open.er-api.com")) return json({ rates: { TRY: 51.27, EGP: 54.25, SAR: 3.75, AED: 3.6725, SYP: 121.83, EUR: 0.93 }, time_last_update_unix: 1797379351 });
  if (u.includes("coinbase")) return json({ data: { amount: "43780.44" } });
  if (u.includes("geocoding-api")) return json({ results: [{ name: "دمشق", country: "سوريا", latitude: 33.5, longitude: 36.3 }] });
  if (u.includes("api.open-meteo.com")) return json({ current: { temperature_2m: 7.4, apparent_temperature: 5.1, relative_humidity_2m: 60, weather_code: 3, wind_speed_10m: 9 }, daily: { temperature_2m_max: [11], temperature_2m_min: [2] } });
  return { ok: false, status: 404, json: async () => null } as unknown as Response;
}) as unknown as typeof fetch;

describe("live facts for the bots (owner screenshot 2026-12-17)", () => {
  it("knows a live price / weather question from ordinary chat", () => {
    expect(isLiveFactsAsk("كيف حالك لماذا لم تبحث عن سعر الذهب اليوم")).toBe(true);
    expect(isLiveFactsAsk("كم سعر الدولار مقابل الليرة التركية")).toBe(true);
    expect(isLiveFactsAsk("ما الطقس في دمشق")).toBe(true);
    expect(isLiveFactsAsk("bitcoin price now")).toBe(true);
    expect(isLiveFactsAsk("اكتب قصة عن الذهب والفضة")).toBe(false);
    expect(isLiveFactsAsk("مرحبا")).toBe(false);
    expect(liveKinds("سعر غرام الذهب عيار 21 بالليرة السورية")).toEqual(expect.arrayContaining(["gold", "fx"]));
  });

  it("gold: ounce, gram per karat and local currencies, with source and update time", async () => {
    const f = await liveFacts("سعر الذهب اليوم بالليرة السورية", { fetchImpl: fakeFetch });
    const gold = f.items.find((i) => i.kind === "gold")!;
    expect(gold.url).toContain("gold-api.com");
    const text = formatLiveFacts(f);
    expect(text).toContain("3,657.82");
    expect(text).toContain("عيار 21 = 102.90");
    expect(text).toContain("SYP");
    expect(text).toContain("بتوقيت إسطنبول");
    const ans = liveFactsAnswer(f, true);
    expect(ans).toContain("المصدر: gold-api.com");
    expect(citesLiveNumber(ans, f)).toBe(true);
    expect(citesLiveNumber("لا توجد معلومات عن سعر الذهب في 2026", f)).toBe(false);
  });

  it("weather and fx come from free sources; search gets them as the first hits", async () => {
    const w = await liveFacts("الطقس في دمشق اليوم", { fetchImpl: fakeFetch });
    expect(formatLiveFacts(w)).toContain("دمشق");
    expect(formatLiveFacts(w)).toContain("7.4°C");
    const hits = await liveSearchHits("سعر صرف الدولار مقابل الجنيه المصري", { fetchImpl: fakeFetch });
    expect(hits[0].snippet).toContain("1 USD = 54.25 EGP");
    expect(await liveSearchHits("python release notes", { fetchImpl: fakeFetch })).toEqual([]);
  });

  it("a failing source never throws: no facts, the normal search goes on", async () => {
    const down = (async () => { throw new Error("down"); }) as unknown as typeof fetch;
    expect((await liveFacts("سعر الذهب", { fetchImpl: down })).items).toEqual([]);
  });
});

describe("today is never the future", () => {
  const now = new Date("2026-12-17T00:30:00+03:00");
  it("flags the screenshot's answer, not a real future year", () => {
    expect(claimsPresentIsFuture("لا توجد معلومات مباشرة عن سعر الذهب في 2026، لأن هذا التاريخ مستقبلي.", now)).toBe(true);
    expect(claimsPresentIsFuture("I have no data for 2026 because it is in the future.", now)).toBe(true);
    expect(claimsPresentIsFuture("قد يرتفع الذهب في المستقبل حسب توقعات 2030", now)).toBe(false);
    expect(claimsPresentIsFuture("سعر الأونصة اليوم 3,657 دولار", now)).toBe(false);
  });
  it("the clock line carries the real date in Istanbul time", () => {
    const line = shamClockLine(now);
    expect(line).toContain("2026-12-17");
    expect(line).toContain("00:30");
    expect(line).toContain("ليس مستقبلًا");
  });
});
