import { announcedWithoutActing, finishNudge } from "@/lib/shamFinishGate";
import { stripToolCallMarkup } from "@/lib/shamReplyGuard";

describe("a step announced and never taken", () => {
  const said = "Assistant: تم استنساخ المستودع. الآن سأعرض أسماء الملفات الموجودة في جذره.";
  const goal = "اعرض أسماء الملفات الموجودة في جذر المستودع jonsnow-org/Ttbik على GitHub.";
  it("is sent back to work when no tool ran", () => {
    expect(finishNudge(goal, [], said, 0)).toContain("no tool was called");
    expect(finishNudge(goal, [], said, 2)).toBe("");
  });
  it("is left alone once a tool ran, and ordinary answers are never touched", () => {
    expect(announcedWithoutActing(["github_list_files"], said)).toBe(false);
    expect(announcedWithoutActing([], "عاصمة مصر هي القاهرة.")).toBe(false);
  });
  it("loses the chat template's role label", () => { expect(stripToolCallMarkup(said).startsWith("تم")).toBe(true); });
});
