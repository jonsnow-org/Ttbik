import { isProjectQuestion, projectBriefTurn, projectDocPaths } from "@/lib/shamProjectBrief";

describe("project questions (Sham Pro knows the owner's projects)", () => {
  it("recognises the owner's two real questions of 2026-12-23", () => {
    expect(isProjectQuestion("كيف يعمل نظامك الترويجي لمواقعنا حاليا!؟")).toBe(true);
    expect(isProjectQuestion("ماهي القنوات او المجموعات التي انت متصل بها حاليا وتقوم بالترويج داخلها لمواقعنا ومشاريعنا وادواتنا وبوتاتنا")).toBe(true);
  });
  it("leaves ordinary chat, general knowledge and writes alone", () => {
    expect(isProjectQuestion("مرحبا")).toBe(false);
    expect(isProjectQuestion("ما عاصمة فرنسا؟")).toBe(false);
    expect(isProjectQuestion("كيف أصنع قهوة تركية؟")).toBe(false);
    expect(isProjectQuestion("انشر هذا في قناتنا الآن")).toBe(false);
    expect(isProjectQuestion("أصلح بوتنا وادفع التعديل")).toBe(false);
  });
  it("picks the topic's own documents first and ends with the overview, at most four", () => {
    const promo = projectDocPaths("كيف يعمل نظامك الترويجي لقنواتنا؟");
    expect(promo[0]).toBe("docs/agents/promo.md");
    expect(promo.length).toBeLessThanOrEqual(4);
    expect(projectDocPaths("ما هي بوتاتنا؟")[0]).toBe("docs/agents/telegram-bots.md");
    expect(projectDocPaths("اشرح مشروعنا")).toEqual(["docs/agents/README.md", "docs/REPO_NOTEBOOK.md"]);
  });
  it("tells the body to answer as one of the team, from the documents only", () => {
    const t = projectBriefTurn("كيف يعمل نظامك الترويجي؟", "docs/agents/promo.md: القناة @ttbik5");
    expect(t).toContain("@ttbik5");
    expect(t).toContain("نحن/نظامنا");
    expect(t).toContain("ولا تخترع");
  });
});
