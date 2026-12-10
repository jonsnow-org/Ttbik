import { shamCheckpoint, shamTaskGoal } from "@/lib/shamSegments";
import { shamToolConversation } from "@/lib/shamTools";
import type { ShamMessage } from "@/lib/shamTypes";

const GOAL = "أصلح اختبار الدفع الفاشل في مستودع jonsnow-org/demo ثم افتح طلب دمج بالإصلاح";
function longTask(steps: number): ShamMessage[] {
  const m: ShamMessage[] = [{ role: "user", content: "مرحبا" }, { role: "assistant", content: "أهلاً" }, { role: "user", content: GOAL }];
  for (let i = 0; i < steps; i++) {
    m.push({ role: "assistant", content: i === 3 ? "وجدت أن الخطأ في حساب الضريبة داخل pay.ts وليس في الاختبار نفسه، سأقرأ الدالة." : "", tool_calls: [{ id: `c${i}`, type: "function", function: { name: "computer_run", arguments: JSON.stringify({ command: `cat src/file${i}.ts` }) } }] });
    m.push({ role: "tool", name: "computer_run", tool_call_id: `c${i}`, content: `export const v${i} = ${i};\n` + "x".repeat(3000) } as ShamMessage);
  }
  return m;
}
const lim = { turns: 40, turnChars: 4000, maxChars: 48000, toolChars: 16000 };

describe("Sham's long-task checkpoint (Nova's segments, Sham's own copy)", () => {
  it("a short task reads exactly as before (no checkpoint)", () => {
    const out = shamToolConversation(longTask(2), [], { ...lim, goal: GOAL });
    expect(out).not.toContain("نقطة حفظ");
    expect(out).toContain(GOAL);
    expect(out.endsWith("\nشام:")).toBe(true);
  });
  it("a long task keeps the request pinned, lists the calls already made and their findings, and stays inside the bound", () => {
    const out = shamToolConversation(longTask(30), [], { ...lim, goal: GOAL });
    expect(out.length).toBeLessThanOrEqual(lim.maxChars + 10);
    expect(out).toContain("نقطة حفظ من المحرك");
    expect(out).toContain(GOAL);
    expect(out).toMatch(/computer_run: cat src\/file0\.ts/);
    expect(out).toContain("حساب الضريبة");                    // the body's own earlier conclusion survives
    expect(out).toContain("cat src/file29.ts");               // the newest turn is shown whole
    expect(out.endsWith("\nشام:")).toBe(true);
  });
  it("finds the request without being told: engine notes and corrections are not the goal", () => {
    const m = longTask(1);
    m.push({ role: "user", content: "[تصحيح من المحرك] لا تكرر" });
    expect(shamTaskGoal(m)).toBe(GOAL);
  });
  it("the checkpoint keeps the newest findings when the room is small and never exceeds it", () => {
    const cp = shamCheckpoint(GOAL, longTask(10), 1200);
    expect(cp.length).toBeLessThanOrEqual(1200);
    expect(cp).toContain(GOAL);
  });
  it("the old body's small window keeps the plain cut", () => {
    const out = shamToolConversation(longTask(30), [], { turns: 6, turnChars: 400, maxChars: 3600, goal: GOAL });
    expect(out.length).toBeLessThanOrEqual(3700);
  });
});
