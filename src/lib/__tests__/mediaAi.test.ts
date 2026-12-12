import { cleanTranscript, isMediaAiTask, MEDIA_SUMMARY_SYSTEM } from "@/lib/mediaAi";

describe("mediaAi", () => {
  it("only the summary task exists", () => {
    expect(isMediaAiTask("summary")).toBe(true);
    for (const x of ["translate", "", null, undefined, 3]) expect(isMediaAiTask(x as any)).toBe(false);
  });
  it("cleans control characters, collapses spaces and clips to the limit", () => {
    expect(cleanTranscript("a\u0000b \n\n c")).toBe("a b c");
    expect(cleanTranscript("x".repeat(9000))).toHaveLength(4000);
    expect(cleanTranscript("x".repeat(500), 200)).toHaveLength(200);
    expect(cleanTranscript(undefined)).toBe("");
  });
  it("the summary prompt asks for Arabic, bullets, a closing line, and nothing invented", () => {
    expect(MEDIA_SUMMARY_SYSTEM).toMatch(/بالعربية/);
    expect(MEDIA_SUMMARY_SYSTEM).toMatch(/•/);
    expect(MEDIA_SUMMARY_SYSTEM).toMatch(/الخلاصة/);
    expect(MEDIA_SUMMARY_SYSTEM).toMatch(/ولا تضف معلومات/);
  });
});
