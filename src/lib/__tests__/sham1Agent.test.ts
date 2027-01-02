import { readFileSync } from "fs";
import { join } from "path";
import { SHAM1_STUCK_LINE, messagesToSteps, sham1AgentRun, stepsToMessages, type Sham1Move } from "@/lib/sham1Agent";
import { SHAM1_CORE_TOOLS, sham1AgentOn } from "@/lib/shamTools";
import { shamToolDefs } from "@/lib/shamAgent";
import { shamVariant } from "@/lib/shamStudio";

const run = (moves: Sham1Move[], over: Partial<Parameters<typeof sham1AgentRun>[0]> = {}) => {
  const seen: { user: string; steps: number }[] = [];
  const ran: string[] = [];
  return sham1AgentRun({
    text: "اقرأ الملف", budgetMs: 100000, offered: ["computer_run", "ask_user"],
    move: async (body) => { seen.push({ user: body.user, steps: body.steps.length }); return moves.shift() || null; },
    exec: async (c) => { ran.push(c.function.name); return "ناتج"; },
    ...over,
  }).then((r) => ({ r, seen, ran }));
};

describe("Sham 1's own agent", () => {
  it("is off unless switched on", () => {
    delete process.env.SHAM1_AGENT;
    expect(sham1AgentOn()).toBe(false);
  });

  it("offers the same tools on both sides", () => {
    const py = readFileSync(join(__dirname, "../../../ai-system/colab/sham_small/sham_one_agent.py"), "utf8");
    const listed = [...py.slice(py.indexOf("CORE_TOOLS = ("), py.indexOf(")", py.indexOf("CORE_TOOLS = ("))).matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect(listed.sort()).toEqual([...SHAM1_CORE_TOOLS].sort());
    const defined = shamVariant.run("v1", () => shamToolDefs(true, true)).map((t) => t.function.name);
    for (const name of listed) expect(defined).toContain(name);
  });

  it("runs what the model asks for and hands the result back until it answers", async () => {
    const { r, seen, ran } = await run([{ type: "call", name: "computer_run", arguments: { command: "ls" } }, { type: "final", text: "تم" }]);
    expect(r).toEqual({ kind: "text", text: "تم", used: ["computer_run"], steps: 1 });
    expect(ran).toEqual(["computer_run"]);
    expect(seen.map((s) => s.steps)).toEqual([0, 1]);
  });

  it("passes the model's question to the user, and says one clear line when it is stuck or unreachable", async () => {
    expect((await run([{ type: "call", name: "ask_user", arguments: { question: "أي ملف؟" } }])).r).toMatchObject({ kind: "ask", question: "أي ملف؟" });
    expect((await run([{ type: "stuck", text: "unreadable call" }])).r).toMatchObject({ kind: "text", text: `${SHAM1_STUCK_LINE}\n(ما حدث: unreadable call)` });   // what really happened is said
    expect((await run([{ type: "media", file: { name: "sham.png", b64: "aGk=" }, text: "ناتجي كما هو" }])).r).toMatchObject({ kind: "text" });
    expect((await run([])).r).toMatchObject({ kind: "text", text: SHAM1_STUCK_LINE });
  });

  it("goes on from saved steps after a restart, and takes the user's new message with it", async () => {
    const saved = stepsToMessages([{ name: "computer_run", arguments: { command: "ls" }, result: "a.txt" }]);
    expect(messagesToSteps(saved)).toEqual([{ name: "computer_run", arguments: { command: "ls" }, result: "a.txt" }]);
    const notes = [["واحذف السطر"]];
    const { seen } = await run([{ type: "final", text: "تم" }], { resume: saved, takeNotes: async () => notes.shift() || [] });
    expect(seen[0]).toEqual({ user: "اقرأ الملف\nواحذف السطر", steps: 1 });
  });
});
