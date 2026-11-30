import { looksLikeDebris, SHAM_NO_ANSWER_USER } from "@/lib/shamV1Reply";

describe("Sham 1 reply: debris is discarded, words are kept", () => {
  it("flags what the owner's chat showed", () => {
    expect(looksLikeDebris('>", "nice-name": " Implementationجاف", "path": "abig"}}')).toBe(true);
    expect(looksLikeDebris('{"${"}}">')).toBe(true);
    expect(looksLikeDebris("   ")).toBe(true);
    expect(looksLikeDebris('", "path": "abig"}}')).toBe(true);
  });
  it("keeps ordinary Arabic and English answers", () => {
    expect(looksLikeDebris("أنا شام، مساعد يتحدث العربية. كيف أساعدك اليوم؟")).toBe(false);
    expect(looksLikeDebris("عاصمة تركيا هي أنقرة.")).toBe(false);
    expect(looksLikeDebris("Hello, I can help you with that.")).toBe(false);
    expect(looksLikeDebris("اليوم هو الاثنين 30-11-2026.")).toBe(false);
  });
  it("the plain notice no longer points at a slash command", () => {
    expect(SHAM_NO_ANSWER_USER.includes("/")).toBe(false);
  });
});
