jest.mock("@/lib/prisma", () => ({ prisma: {} }));
import { chunkText, confident, normalizeAr, rankChunks, tokens, MAX_DOC_CHARS } from "@/lib/knowledge";

const KB = [
  { id: 1, title: "الأسعار", body: "سعر الإعلان على الموقع: 7 أيام بـ 15 دولارًا، و15 يومًا بـ 25 دولارًا، و30 يومًا بـ 40 دولارًا." },
  { id: 2, title: "الدفع", body: "يمكن الدفع بنجوم تيليجرام أو بعملة USDT على شبكة TRC20 أو عبر بوابة الدفع. يُفعَّل الإعلان بعد مراجعة الدفع." },
  { id: 3, title: "الاسترجاع", body: "لا يُستردّ المبلغ بعد تفعيل الإعلان، ويمكن تعديل نص الإعلان مرة واحدة مجانًا." },
  { id: 4, title: "التواصل", body: "للتواصل مع الإدارة اكتب لنا عبر بوت الموقع وسنرد خلال يوم عمل." },
];

describe("normalizeAr / tokens", () => {
  it("unifies alef, ya, ta marbuta, drops diacritics and punctuation", () => {
    expect(normalizeAr("الأسعارُ، إعلانَات!")).toBe("الاسعار اعلانات");
    expect(normalizeAr("مدينة مَصْر")).toBe("مدينه مصر");
  });
  it("drops stop words", () => {
    expect(tokens("ما هي")).toEqual([]);
    expect(tokens("How do I pay?")).toEqual(["pay"]);
  });
  it("the stem agrees across verb, noun and clitic forms (both sides of the match use it)", () => {
    expect(tokens("الدفع")).toEqual(tokens("أدفع"));
    expect(tokens("يدفعون")[0]).toBe(tokens("الدفع")[0]);
    expect(tokens("بالنجوم")).toEqual(tokens("نجوم"));
    expect(tokens("والإعلانات")).toEqual(tokens("إعلان"));
  });
});

describe("chunkText", () => {
  it("keeps paragraphs apart and merges tiny neighbours", () => {
    const c = chunkText("عنوان\n\nسطر قصير\n\n" + "كلمة ".repeat(200) + "\n\nخاتمة طويلة بما يكفي للبقاء");
    expect(c.length).toBeGreaterThanOrEqual(2);
    expect(c.every((x) => x.length <= 800)).toBe(true);
  });
  it("splits a long paragraph on sentence ends and hard-splits a huge sentence", () => {
    const sentences = Array.from({ length: 30 }, (_, i) => `هذه الجملة رقم ${i} وهي طويلة نوعًا ما لتملأ المقطع.`).join(" ");
    const parts = chunkText(sentences, 300);
    expect(parts.length).toBeGreaterThan(3);
    expect(parts.every((p) => p.length <= 300)).toBe(true);
    const huge = chunkText("ا".repeat(2000), 500);
    expect(huge.every((p) => p.length <= 500)).toBe(true);
  });
  it("drops very short junk and caps the document size", () => {
    expect(chunkText("قصير")).toEqual([]);
    expect(chunkText("جملة كافية للبقاء. ".repeat(10000)).join("").length).toBeLessThanOrEqual(MAX_DOC_CHARS + 2000);
  });
});

describe("rankChunks / confident", () => {
  const top = (q: string) => rankChunks(q, KB, 3);
  it("finds the price chunk for a price question", () => {
    const hits = top("كم سعر الإعلان لمدة 7 أيام؟");
    expect(hits[0].chunk.id).toBe(1);
    expect(confident(hits, tokens("كم سعر الإعلان لمدة 7 أيام؟").length)).toBe(true);
  });
  it("finds the payment chunk", () => {
    expect(top("كيف أدفع بالنجوم؟")[0].chunk.id).toBe(2);
    expect(top("هل أقدر أدفع USDT")[0].chunk.id).toBe(2);
  });
  it("finds the refund chunk through the article and spelling variants", () => {
    expect(top("هل يمكن استرداد المبلغ؟")[0].chunk.id).toBe(3);
  });
  it("is not confident about an unrelated question", () => {
    const q = "ما هو لون السماء في الصباح؟";
    expect(confident(rankChunks(q, KB, 3), tokens(q).length)).toBe(false);
  });
  it("is not confident when only one of several words matches by chance", () => {
    const q = "هل تبيعون سيارات مستعملة في الإعلان؟";
    expect(confident(rankChunks(q, KB, 3), tokens(q).length)).toBe(false);
  });
  it("empty input gives nothing", () => {
    expect(rankChunks("", KB)).toEqual([]);
    expect(rankChunks("سعر", [])).toEqual([]);
    expect(confident([], 2)).toBe(false);
  });
});
