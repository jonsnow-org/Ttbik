import { shamNeedsOk, shamRunTool } from "@/lib/shamExec";

describe("a write on a linked service waits for the user's tap, whoever calls the runner", () => {
  const call = (method: string) => ({ id: "c", type: "function" as const, function: { name: "connector_api", arguments: JSON.stringify({ service: "notion", method, path: "v1/pages" }) } });

  it("refuses POST and DELETE without approval", async () => {
    for (const method of ["POST", "DELETE"]) expect(await shamRunTool(call(method) as never, { chatId: 1, modelId: "sham" } as never)).toContain("only after the user taps");
  });

  it("Sham 1 and Qalam end the round and ask instead of running it", async () => {
    const { sham1AgentRun } = await import("@/lib/sham1Agent");
    const { qalamWithHands } = await import("@/lib/qalamHands");
    const ran: string[] = [];
    const args = { service: "notion", method: "POST", path: "v1/pages" };
    const a = await sham1AgentRun({ text: "x", budgetMs: 100000, offered: ["connector_api"], needsOk: shamNeedsOk,
      move: async () => ({ type: "call", name: "connector_api", arguments: args }), exec: async (c) => { ran.push(c.function.name); return "ok"; } });
    expect(a.kind).toBe("confirm");
    expect(a.kind === "confirm" && a.messages).toEqual([]);          // where the task goes on from after the tap
    const q = await qalamWithHands("x", {}, { needsOk: (name) => name === "connector_api", exec: async (n) => { ran.push(n); return "ok"; },
      chat: (async () => ({ ok: true, reply: "", call: { name: "connector_api", args: { server: "notion", method: "POST", path: "v1/pages" } }, stream: [1] })) as never });
    expect(q.ok && q.confirm).toEqual({ name: "connector_api", args: { service: "notion", method: "POST", path: "v1/pages", body: undefined } });
    expect(ran).toEqual([]);
  });
});
