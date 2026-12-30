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

it("a file echoed back after a failed edit is not given as the answer", async () => {
  const { echoedInsteadOfEdit } = await import("@/lib/shamAgent");
  const file = "import { NextRequest, NextResponse } from \"next/server\"; ".repeat(6);
  expect(echoedInsteadOfEdit(file, ["error: text not found in x", file], true)).toBe(true);
  expect(echoedInsteadOfEdit(file, ["edited x (1 replacement)", file], true)).toBe(false);
  expect(echoedInsteadOfEdit("أضفت الفاصل الزمني وهذا الفرق.", [file], true)).toBe(false);
});

it("a clone the host ran itself is not repeated into the answer either", async () => {
  const step = { type: "embedded_step" as const, text: "", result: "already cloned into repos/o-r", tool_call: { id: "c1", type: "function" as const, function: { name: "computer_repo", arguments: '{"url":"https://github.com/o/r"}' } } };
  const offered: string[][] = [];
  let n = 0;
  const ask: ShamAsk = async (_p, _m, _t, tools) => {
    offered.push((tools || []).map((t) => t.function.name));
    return (n++ < 3 ? step : { type: "text", text: "عدّلت الملف." }) as never;
  };
  const r = await shamVariant.run("v2", () => shamAgentRun({ text: "استنسخ المستودع وعدّل الملف", ctx, tools: shamToolDefs(false), budgetMs: 120000, ask }));
  expect(r).toMatchObject({ kind: "text", text: "عدّلت الملف." });
  expect(offered[offered.length - 1]).not.toContain("computer_repo");
});
