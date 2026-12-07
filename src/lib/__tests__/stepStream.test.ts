import { cleanStepLabel, renderSteps, stepEnd, stepStart, type StepLog } from "@/lib/stepStream";

describe("steps shown through the stream", () => {
  it("starts, ends and renders steps; keeps the last six", () => {
    const log: StepLog = [];
    stepStart(log, "📝 كتابة ملف — square.py");
    expect(renderSteps(log)).toBe("▫️ كتابة ملف — square.py");
    stepEnd(log, true);
    stepStart(log, "▶️ تشغيل أمر");
    stepEnd(log, false);
    expect(renderSteps(log)).toBe("✅ كتابة ملف — square.py\n❌ تشغيل أمر");
    for (let i = 0; i < 9; i++) stepStart(log, `خطوة ${i}`);
    expect(renderSteps(log).split("\n")).toHaveLength(6);
  });
  it("ignores an empty label and strips leading marks", () => {
    const log: StepLog = [];
    stepStart(log, "   ");
    expect(log).toHaveLength(0);
    expect(cleanStepLabel("🔎  قراءة\n ملف")).toBe("قراءة ملف");
  });
});
