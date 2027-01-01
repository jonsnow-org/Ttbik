import { readFileSync } from "fs";
import { join } from "path";
import { QALAM_EXTERNAL_TOOLS, qalamToolsOn, qalamWithHands } from "@/lib/qalamHands";

const base = { ok: true as const, reply: "", step: 1, sha: "", why: null, promptTokens: 1, newTokens: 1, loadMs: 0, genMs: 0, totalMs: 1 };

describe("Qalam's hand", () => {
  it("offers the tools unless switched off: Qalam's own host decides whether they open", () => {
    delete process.env.QALAM_TOOLS;
    expect(qalamToolsOn()).toBe(true);
    process.env.QALAM_TOOLS = "0";
    expect(qalamToolsOn()).toBe(false);
    delete process.env.QALAM_TOOLS;
  });

  it("knows the same external tools as Qalam's server", () => {
    const py = readFileSync(join(__dirname, "../../../qalam/serve/server.py"), "utf8");
    const i = py.indexOf("EXTERNAL_TOOLS = frozenset({");
    const listed = [...py.slice(i, py.indexOf("})", i)).matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect(listed.sort()).toEqual([...QALAM_EXTERNAL_TOOLS].sort());
  });

  it("runs the call, sends the result back and returns the answer; a failure is sent as a failure", async () => {
    const seen: unknown[] = [];
    const answers = [{ ...base, call: { name: "computer_run", args: { command: "ls" } }, stream: [1, 2] }, { ...base, reply: "تم" }];
    const r = await qalamWithHands("اعرض", {}, { chat: (async (_t: string, o: { resume?: unknown }) => { seen.push(o.resume); return answers.shift()!; }) as never, exec: async () => "error: nope" });
    expect(r).toMatchObject({ ok: true, reply: "تم" });
    expect(seen).toEqual([undefined, { stream: [1, 2], result: "error: nope", ok: false }]);
  });

  it("passes Qalam's question to the user", async () => {
    const r = await qalamWithHands("x", {}, { chat: (async () => ({ ...base, call: { name: "ask_user", args: { question: "أي ملف؟" } }, stream: [1] })) as never, exec: async () => "" });
    expect(r).toMatchObject({ ok: true, reply: "أي ملف؟" });
  });
});
