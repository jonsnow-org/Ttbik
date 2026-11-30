import { looksLikeShamToolPlan, shamVisibleOutput } from "@/lib/shamOutput";
import { STALE_REPLY_USER } from "@/lib/shamReplyGuard";

describe("what Sham says is decided in Sham's code", () => {
  it("shows ordinary words as they are", () => {
    expect(shamVisibleOutput("أنا بخير.", { kind: "text", history: [], request: "كيف حالك" })).toEqual({ text: "أنا بخير.", blocked: "", toolPlan: false });
  });
  it("blocks an answer copied for a different question, but not for the same one", () => {
    const history = [{ q: "ماهو تاريخ اليوم", a: "اليوم هو الاثنين 30-11-2026." }];
    expect(shamVisibleOutput("اليوم هو الاثنين 30-11-2026.", { kind: "text", history, request: "ما هي عاصمة فرنسا" })).toEqual({ text: STALE_REPLY_USER, blocked: "echo", toolPlan: false });
    expect(shamVisibleOutput("اليوم هو الاثنين 30-11-2026.", { kind: "text", history, request: "كم التاريخ اليوم" }).blocked).toBe("");
  });
  it("recognises a tool plan written as the answer", () => {
    expect(looksLikeShamToolPlan("أنشئ الملف ← sandbox_exec ثم sandbox_write_file.")).toBe(true);
    expect(looksLikeShamToolPlan("لا أستطيع تنفيذ ذلك الآن.")).toBe(false);
    expect(shamVisibleOutput("← sandbox_exec ثم sandbox_write_file", { kind: "text" }).toolPlan).toBe(true);
  });
  it("a question to the user is shown as it is", () => {
    expect(shamVisibleOutput("أي مجلد تقصد؟", { kind: "ask" })).toEqual({ text: "أي مجلد تقصد؟", blocked: "", toolPlan: false });
  });
});
