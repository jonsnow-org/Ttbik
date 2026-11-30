import { liteHistory } from "@/lib/coderDrive";
import { estimateTokens } from "@/lib/coderPlans";

const long = "مريخ أحد أهم المعالم السياحية في العالم وتعتبر من أكبر المراكز السياحية في كوكب الأرض ".repeat(30);
const tokens = (t: { content?: unknown }[]) => t.reduce((n, m) => n + estimateTokens(String(m.content)), 0);

describe("lite chat history (the prompt is read at ~4 tokens/s on the live Studio)", () => {
  it("cuts a long earlier answer so the whole history fits the budget, keeping the new question whole", () => {
    const turns = [{ role: "user", content: "ماهي عاصمة كوكب المريخ" }, { role: "assistant", content: long }, { role: "user", content: "ماذا تستطيع ان تفعل ماهي قدراتك" }];
    const out = liteHistory(turns, 300);
    expect(tokens(out)).toBeLessThanOrEqual(310);
    expect(out[out.length - 1].content).toBe("ماذا تستطيع ان تفعل ماهي قدراتك");
    expect(tokens(turns)).toBeGreaterThan(800);
  });
  it("leaves a short conversation untouched", () => {
    const turns = [{ role: "user", content: "مرحبا" }, { role: "assistant", content: "أهلا" }, { role: "user", content: "كيف حالك" }];
    expect(liteHistory(turns, 300)).toEqual(turns);
  });
  it("drops an old turn that cannot keep a useful stub, never the newest user message", () => {
    const turns = [{ role: "assistant", content: long }, { role: "user", content: long }];
    const out = liteHistory(turns, 100);
    expect(out[out.length - 1].role).toBe("user");
    expect(out.length).toBeGreaterThanOrEqual(1);
  });
});
