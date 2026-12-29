import { shamAgentRun, shamToolDefs } from "@/lib/shamAgent";
import { shamVariant } from "@/lib/shamStudio";

it("keeps the answer the model writes after its repeated call was refused", async () => {
  const call = '<tool_call>{"name": "web_search", "arguments": {"query": "x"}}</tool_call>';
  const answers = [call, call, "الملفات الرئيسية هي README.md و package.json، والمجلدات src و docs."];
  let n = 0;
  const ctx = { chatId: 1, modelId: "sham_v2", runId: "r", owner: false, prefsKey: "k", db: { query: async () => [], exec: async () => undefined } } as never;
  const r = await shamVariant.run("v2", () => shamAgentRun({
    text: "ابحث في الويب واذكر الملفات", ctx, tools: shamToolDefs(false, false), budgetMs: 60000, mode: { accuracy: "balanced" },
    ask: async () => ({ type: "text", text: answers[Math.min(n++, answers.length - 1)] }) as never,
    exec: async () => "README.md package.json src docs",
  }));
  expect(r.kind).toBe("text");
  expect((r as { text: string }).text).toContain("README.md");
  expect(n).toBe(3);
});
