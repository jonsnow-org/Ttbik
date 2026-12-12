import { parseAdOptions, cleanAbout, AD_COPY_SYSTEM } from "@/lib/adCopy";

describe("adCopy.parseAdOptions", () => {
  it("parses three «title | text» lines, ignoring numbering and bullets", () => {
    const raw = "1. قهوة تصل إلى بابك | اطلب الآن واستمتع بأجود الحبوب\n- ركن القهوة المختصة | حبوب محمّصة طازجة كل يوم\n• أول فنجان على ذوقك | جرّب وقرّر";
    const o = parseAdOptions(raw);
    expect(o).toHaveLength(3);
    expect(o[0]).toEqual({ title: "قهوة تصل إلى بابك", text: "اطلب الآن واستمتع بأجود الحبوب" });
  });
  it("a line without a separator becomes the title and the text; markdown noise and empty lines are dropped", () => {
    const o = parseAdOptions("\n**قهوتنا الأفضل**\n\n ");
    expect(o).toEqual([{ title: "قهوتنا الأفضل", text: "قهوتنا الأفضل" }]);
  });
  it("never returns more than three options and clips the lengths", () => {
    const raw = Array.from({ length: 6 }, (_, i) => `عنوان رقم ${i} ${"ا".repeat(100)} | ${"ب".repeat(300)}`).join("\n");
    const o = parseAdOptions(raw);
    expect(o).toHaveLength(3);
    expect(o[0].title.length).toBeLessThanOrEqual(60);
    expect(o[0].text.length).toBeLessThanOrEqual(160);
  });
  it("empty or junk output gives no options", () => {
    expect(parseAdOptions("")).toEqual([]);
    expect(parseAdOptions("a\n|\n")).toEqual([]);
  });
});

describe("adCopy.cleanAbout / system prompt", () => {
  it("clips to 300 characters and removes control characters", () => {
    expect(cleanAbout("a\u0000b\n\nc")).toBe("a b c");
    expect(cleanAbout("x".repeat(500))).toHaveLength(300);
    expect(cleanAbout(undefined)).toBe("");
  });
  it("the system prompt forbids invented numbers and guaranteed-profit claims", () => {
    expect(AD_COPY_SYSTEM).toMatch(/لا تضف مدنًا أو دولًا/);
    expect(AD_COPY_SYSTEM).toMatch(/غير مذكورة في الوصف/);
    expect(AD_COPY_SYSTEM).toMatch(/أرباح/);
  });
});
