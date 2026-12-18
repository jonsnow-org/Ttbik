import { clockAnswer, isClockQuestion } from "@/lib/shamClock";

describe("shamClock", () => {
  const now = new Date("2026-12-17T09:38:00Z");
  it("answers a plain date / time question from the server clock in Istanbul", () => {
    const a = clockAnswer("ما تاريخ اليوم وكم الساعة الآن في إسطنبول؟", now)!;
    expect(a).toContain("الخميس 17 ديسمبر 2026");
    expect(a).toContain("2026-12-17");
    expect(a).toContain("12:38");
    expect(a).toContain("UTC+3");
    expect(clockAnswer("كم الساعة؟", now)).toContain("12:38 بتوقيت إسطنبول");
    expect(clockAnswer("ما هو تاريخ اليوم", now)).toContain("2026-12-17");
  });
  it("names the place's own zone, and English questions get English", () => {
    expect(clockAnswer("كم الساعة الآن في القاهرة؟", now)).toContain("11:38 بتوقيت القاهرة");
    expect(clockAnswer("What time is it in London?", now)).toContain("09:38 in London");
    expect(clockAnswer("what's the date today?", now)).toContain("Thursday, 17 December 2026");
  });
  it("leaves everything else to the model", () => {
    for (const t of ["كم سعر الذهب اليوم", "ما حالة الطقس في إسطنبول الآن؟", "مرحبا كيف حالك", "كم يوم بقي حتى رمضان", "ما الساعة الآن في كاتماندو؟", "اكتب كود يطبع التاريخ"]) {
      expect(clockAnswer(t, now)).toBeNull();
    }
    expect(isClockQuestion("ما تاريخ اليوم")).toBe(true);
  });
});
