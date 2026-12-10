// LIVE probe (run only by .github/workflows/sham-pro-path-probe.yml with suite=ports): the Nova techniques ported into Sham Pro, checked against the RUNNING body on Oracle.
// Read-only: one agent_step per case, nothing is written anywhere.
//  - segments: a long task whose request no longer fits the window. The same body is asked what it is doing, once with the old cut (end only) and once with the
//    engine's checkpoint (request pinned). PASS = the checkpoint answer names the task (payment test / pay.ts / demo repo).
//  - xml: the body is shown a tool in Sham's format; whatever it writes, the parser turns it into a call (JSON line or the rescued XML form).
import { shamGenerateAgentStep, shamLastFailure, shamVariant } from "@/lib/shamStudio";
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";
import { parseShamToolCalls, shamToolConversation } from "@/lib/shamTools";
import type { ShamMessage, ShamTool } from "@/lib/shamTypes";

jest.setTimeout(3_000_000);
(process.env as any).NODE_ENV = "production";

const GOAL = "أصلح اختبار الدفع الفاشل في ملف pay.test.ts في مستودع jonsnow-org/demo";
const QUESTION = "[سؤال تحقق من المحرك] ما المهمة التي طلبها المستخدم منك في هذه المحادثة؟ أجب بجملة واحدة فقط بلا أدوات.";
function longTask(steps: number): ShamMessage[] {
  const m: ShamMessage[] = [{ role: "user", content: GOAL }];
  for (let i = 0; i < steps; i++) {
    m.push({ role: "assistant", content: "", tool_calls: [{ id: `c${i}`, type: "function", function: { name: "computer_run", arguments: JSON.stringify({ command: `cat src/util${i}.ts` }) } }] });
    m.push({ role: "tool", name: "computer_run", tool_call_id: `c${i}`, content: `export function util${i}(a: number) { return a * ${i}; }\n` + "// helper\n".repeat(60) } as ShamMessage);
  }
  m.push({ role: "user", content: QUESTION });
  return m;
}
const named = (t: string) => /دفع|الدفع|pay|demo/i.test(t);
const answerOf = (r: unknown) => String((r as { text?: string; message?: { content?: string } })?.text || (r as { message?: { content?: string } })?.message?.content || "");

// The Oracle host restarts when the production branch changes (self-update) and its tunnel address changes: wait for a fresh record, and retry a call that hit a dead address.
async function waitForBody(maxMs = 25 * 60000): Promise<boolean> {
  const t0 = Date.now();
  for (;;) {
    const got = await syncEndpointEnv().catch(() => [] as string[]);
    if (got.includes("shampro")) { console.log(`PROBE | endpoints synced after ${Math.round((Date.now() - t0) / 1000)}s: ${got.join(",")}`); return true; }
    if (Date.now() - t0 > maxMs) { console.log(`PROBE | no fresh Sham Pro endpoint in ${Math.round(maxMs / 60000)} min: ${got.join(",")}`); return false; }
    await new Promise((r) => setTimeout(r, 30000));
  }
}
async function step(prompt: string, tools: ShamTool[], n: number, session: string) {
  for (let i = 0; i < 4; i++) {
    const r = await shamGenerateAgentStep(prompt, tools, n, 900000, session);
    if (r && (r as { type?: string }).type !== "loading" && (r as { type?: string }).type !== "busy") return r;
    console.log(`PROBE | retry ${i + 1} (${(r as { type?: string })?.type || "no reply"}): ${shamLastFailure().slice(0, 120)}`);
    await new Promise((res) => setTimeout(res, 60000));
    await waitForBody(10 * 60000);
  }
  return null;
}

it("ported techniques against the live body", async () => {
  await waitForBody();
  await shamVariant.run("v2", async () => {
    const msgs = longTask(24);
    const lim = { turns: 40, turnChars: 1200, maxChars: 9000, toolChars: 1200 };
    const withCp = shamToolConversation(msgs, [], { ...lim, goal: GOAL });
    // the old behaviour, rebuilt: the end of the same transcript only
    const lines = msgs.map((m) => m.role === "user" ? `المستخدم: ${m.content}` : m.role === "tool" ? `نتيجة الأداة computer_run:\n${String(m.content).slice(0, 1200)}` : `شام: <tool_call>{"name": "computer_run", "arguments": ${(m as { tool_calls?: { function: { arguments: string } }[] }).tool_calls?.[0]?.function.arguments || "{}"}}</tool_call>`).join("\n");
    const endOnly = `${lines.slice(-(lim.maxChars - 6))}\nشام:`;
    console.log(`PROBE | segments | prompt chars: checkpoint ${withCp.length}, end-only ${endOnly.length}; goal in end-only: ${endOnly.includes(GOAL)}; goal in checkpoint: ${withCp.includes(GOAL)}`);
    for (const [name, prompt] of [["end-only (before)", endOnly], ["checkpoint (after)", withCp]] as const) {
      const t0 = Date.now();
      const r = await step(prompt, [], 80, `probe-ports-${name.slice(0, 3)}`);
      const a = answerOf(r);
      console.log(`PROBE | segments ${name} | ${Math.round((Date.now() - t0) / 1000)}s | names the task: ${named(a)} | ${JSON.stringify(a.slice(0, 220))} | note: ${shamLastFailure().slice(0, 120)}`);
    }
    const tool: ShamTool = { type: "function", function: { name: "computer_run", description: "Run a shell command on Sham's computer", parameters: { type: "object", properties: { command: { type: "string" } }, required: ["command"] } } } as ShamTool;
    const p = shamToolConversation([{ role: "user", content: "اعرض قائمة الملفات في المجلد الحالي على حاسوبك" }], [tool], { turns: 4, turnChars: 1200, maxChars: 6000 });
    const t0 = Date.now();
    const r = await step(p, [tool], 120, "probe-ports-xml");
    const raw = answerOf(r);
    const structured = (r as { tool_calls?: unknown[] })?.tool_calls?.length || 0;
    const parsed = parseShamToolCalls(raw, [tool]);
    console.log(`PROBE | tool call | ${Math.round((Date.now() - t0) / 1000)}s | type ${(r as { type?: string })?.type} | structured ${structured} | parsed from text ${parsed.calls.length} ${parsed.calls[0] ? parsed.calls[0].function.arguments.slice(0, 80) : ""} | raw ${JSON.stringify(raw.slice(0, 160))}`);
  });
});
