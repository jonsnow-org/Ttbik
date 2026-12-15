import fs from "fs";
import { classifyProfile } from "@/lib/profileAutoReview";

const ok = { name: "أحمد", job: "مهندس", education: "جامعي", attributes: "طويل القامة، هادئ، ملتزم", city: "عمّان", age: 30 };
describe("classifyProfile", () => {
  it("accepts an ordinary profile", () => expect(classifyProfile(ok)).toEqual({ ok: true, reasons: [] }));
  it("rejects under 18 and over 100", () => {
    expect(classifyProfile({ ...ok, age: 17 }).ok).toBe(false);
    expect(classifyProfile({ ...ok, age: 101 }).ok).toBe(false);
  });
  it("rejects explicit text, money requests and illegal goods", () => {
    expect(classifyProfile({ ...ok, attributes: "🔞 للتواصل الخاص" }).ok).toBe(false);
    expect(classifyProfile({ ...ok, attributes: "send me money via western union" }).ok).toBe(false);
    expect(classifyProfile({ ...ok, attributes: "ارسلي لي مبلغ صغير" }).ok).toBe(false);
    expect(classifyProfile({ ...ok, job: "بيع بطاقات مسروقة" }).ok).toBe(false);
  });
  it("rejects contact details typed in free fields, with the field named", () => {
    const v = classifyProfile({ ...ok, attributes: "كلمني على +962 79 123 4567" });
    expect(v.ok).toBe(false);
    expect(v.reasons.join(" ")).toContain("المواصفات");
    expect(classifyProfile({ ...ok, name: "سارة @sara_123" }).ok).toBe(false);
    expect(classifyProfile({ ...ok, education: "t.me/x_channel" }).ok).toBe(false);
  });
  it("does not trip on harmless numbers (height, weight, a short age text)", () => {
    expect(classifyProfile({ ...ok, attributes: "الطول 180 والوزن 75" }).ok).toBe(true);
  });
  it("is wired into both the bot wizard and the Mini App save", () => {
    const rd = (p: string) => fs.readFileSync(require.resolve(p), "utf8");
    expect(rd("../matchBotLogic.ts")).toContain("classifyProfile(");
    expect(rd("../../app/api/match-app/[botId]/route.ts")).toContain("classifyProfile(");
  });
});
