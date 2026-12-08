import { solveArithmetic } from "@/lib/shamArithmetic";

describe("Sham Pro arithmetic lane", () => {
  it.each([
    ["كم يساوي 17 × 23؟ أجب بالرقم فقط.", "391"],
    ["١٢ + ٣٠", "42"],
    ["what is (12+8)/4", "5"],
    ["احسب 2^10", "1024"],
    ["100 - 7 * 3", "79"],
    ["10 / 4", "2.5"],
    ["0.1 + 0.2", "0.3"],
    ["15 زائد 5", "20"],
    ["9 ضرب 9", "81"],
    ["50% × 80", "40"],
    ["-3 + 5", "2"],
    ["كم ناتج 1,000 + 250", "1250"],
  ])("%s → %s", (q, a) => expect(solveArithmetic(q)).toBe(a));
  it.each(["مرحبا", "ما عاصمة مصر؟", "17", "اكتب لي برنامجا يحسب 2+2 ويطبعه", "2 +", "(3", "1/0", "what is the plus sign"])("leaves %s to the model", (q) => expect(solveArithmetic(q)).toBeNull());
});

import { shamAgentRun } from "@/lib/shamAgent";
import { shamVariant } from "@/lib/shamStudio";
describe("the lane in Sham Pro's agent", () => {
  const ctx = { chatId: 1, modelId: "sham_v2" } as never;
  it("answers a pure calculation exactly without calling the model, streamed once", async () => {
    const pieces: string[] = []; let asked = 0;
    const r = await shamVariant.run("v2", () => shamAgentRun({ text: "كم يساوي 17 × 23؟", ctx, tools: [], budgetMs: 5000, onDelta: (p) => pieces.push(p), ask: async () => { asked++; return { type: "text", text: "401" } as never; } }));
    expect(r).toMatchObject({ kind: "text", text: "391" });
    expect(pieces).toEqual(["391"]);
    expect(asked).toBe(0);
  });
});
