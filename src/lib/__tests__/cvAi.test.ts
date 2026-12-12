import { CV_SUMMARY_SYSTEM, cvSummaryInput } from "@/lib/cvAi";
import { toolRateLimited } from "@/lib/toolAi";

jest.mock("@/lib/aiAssist", () => ({ aiAssist: jest.fn() }));

describe("cvAi", () => {
  it("the input carries the job title when given, and is cleaned and clipped", () => {
    expect(cvSummaryInput("مصمم  واجهات\n\nلديه شغف", "مصمم")).toBe("المسمى الوظيفي: مصمم\nالملخص: مصمم واجهات لديه شغف");
    expect(cvSummaryInput("نص", "")).toBe("الملخص: نص");
    expect(cvSummaryInput("x".repeat(900), undefined).length).toBeLessThanOrEqual(8 + 600 + 1);
  });
  it("the prompt forbids adding experience, certificates or numbers", () => {
    expect(CV_SUMMARY_SYSTEM).toMatch(/لا تضف خبرات/);
    expect(CV_SUMMARY_SYSTEM).toMatch(/أرقامًا غير مذكورة/);
  });
});

describe("toolRateLimited", () => {
  it("allows the limit then refuses, per address and bucket", () => {
    const b = "t" + Math.random();
    for (let i = 0; i < 3; i++) expect(toolRateLimited("9.9.9.9", b, 3)).toBe(false);
    expect(toolRateLimited("9.9.9.9", b, 3)).toBe(true);
    expect(toolRateLimited("8.8.8.8", b, 3)).toBe(false);
    expect(toolRateLimited("9.9.9.9", b + "x", 3)).toBe(false);
  });
});
