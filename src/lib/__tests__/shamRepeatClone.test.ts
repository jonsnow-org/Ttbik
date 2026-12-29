import { shamAgentRun, shamToolDefs, type ShamAsk } from "@/lib/shamAgent";
import type { ShamCtx } from "@/lib/shamExec";
import { shamVariant } from "@/lib/shamStudio";

const ctx = { chatId: 1, db: { exec: async () => undefined, query: async () => [] }, githubToken: null, chatKey: "sham:1", runId: "sham-1", owner: true } as unknown as ShamCtx;

it("a repeated clone takes the clone tool away instead of ending the task with its output", async () => {
  const call = { type: "tool_calls" as const, tool_calls: [{ id: "c1", type: "function" as const, function: { name: "computer_repo", arguments: '{"url":"https://github.com/o/r"}' } }] };
  const offered: string[][] = [];
  let n = 0;
  const ask: ShamAsk = async (_prompt, _max, _t, tools) => {
    offered.push((tools || []).map((t) => t.function.name));
    return n++ < 2 ? call : { type: "text", text: "عدّلت الملف." };
  };
  const r = await shamVariant.run("v2", () => shamAgentRun({ text: "استنسخ المستودع وعدّل الملف", ctx, tools: shamToolDefs(false), budgetMs: 120000, ask }));
  expect(r).toMatchObject({ kind: "text", text: "عدّلت الملف." });
  expect(offered[0]).toContain("computer_repo");
  expect(offered[offered.length - 1]).not.toContain("computer_repo");
});
