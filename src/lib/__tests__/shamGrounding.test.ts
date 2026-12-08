import { isFactQuestion, groundFacts } from "@/lib/shamGrounding";

describe("Sham Pro fact grounding", () => {
  it.each(["ما عاصمة أستراليا؟", "متى تأسست جامعة القاهرة؟", "كم عدد سكان اليابان؟", "who wrote Don Quixote?", "what is the boiling point of ethanol"])("%s is a fact question", (q) => expect(isFactQuestion(q)).toBe(true));
  it.each(["مرحبا كيف حالك", "من أنت؟", "what is your name?", "ما رأيك في القهوة؟", "كم يساوي 17 × 23؟", "اكتب لي قصة عن أسد", "ما هو الخطأ في هذا الكود؟\n```js\nx```"])("%s is not grounded", (q) => expect(isFactQuestion(q)).toBe(false));
  it("puts the search result in front of the question", async () => {
    const out = await groundFacts("ما عاصمة أستراليا؟", async (q) => { expect(q).toBe("ما عاصمة أستراليا"); return "كانبرا هي عاصمة أستراليا منذ عام 1913 وليست سيدني كما يظن كثيرون."; });
    expect(out).toContain("كانبرا");
    expect(out.startsWith("[نتائج بحث ويب")).toBe(true);
  });
  it("returns nothing on an error, an empty result, a thrown search or a slow one, and never searches a non-fact message", async () => {
    expect(await groundFacts("ما عاصمة أستراليا؟", async () => "error: boom")).toBe("");
    expect(await groundFacts("ما عاصمة أستراليا؟", async () => "")).toBe("");
    expect(await groundFacts("ما عاصمة أستراليا؟", async () => { throw new Error("x"); })).toBe("");
    expect(await groundFacts("ما عاصمة أستراليا؟", () => new Promise<string>((r) => setTimeout(() => r("نتيجة طويلة بما يكفي للقبول في الفحص الأدنى للطول هنا"), 200)), 20)).toBe("");
    let called = 0;
    expect(await groundFacts("مرحبا", async () => { called++; return "x".repeat(100); })).toBe("");
    expect(called).toBe(0);
  });
});
