import { sham1AgentRun } from "@/lib/sham1Agent";
import { qalamWithHands } from "@/lib/qalamHands";
import { COMPUTER_MODEL_IDS } from "@/lib/computerModels";
import { browserStudioFor } from "@/lib/browserComputer";

describe("a model hands its screen to the user (sign-in) inside the chat", () => {
  const args = { kind: "signin", reason: "ادخل إلى حسابك", url: "https://example.org/login" };
  test("Sham 1's agent: its host opened the page, the run ends waiting for the user", async () => {
    const shown: string[] = [];
    const r = await sham1AgentRun({ text: "x", budgetMs: 100000, offered: ["computer_handoff"], session: "7:sham", onHandoff: (h) => shown.push(h.kind),
      move: async (b) => { expect(b.session).toBe("7:sham"); return { type: "handoff", arguments: args, result: { ok: true } }; }, exec: async () => "never" });
    expect(r.kind).toBe("ask");
    expect(shown).toEqual(["signin"]);
  });
  test("Sham 1: a page that did not open is told to the model, which goes on", async () => {
    let n = 0;
    const r = await sham1AgentRun({ text: "x", budgetMs: 100000, offered: ["computer_handoff"],
      move: async (b) => (n++ === 0 ? { type: "handoff", arguments: args, result: { ok: false, error: "no desktop" } } : { type: "final", text: b.steps[0].result }), exec: async () => "never" });
    expect(r.kind === "text" && r.text).toContain("no desktop");
  });
  test("Qalam opens the page on its own screen and waits", async () => {
    const ran: string[] = [];
    const r = await qalamWithHands("x", {}, { chat: (async () => ({ ok: true, reply: "", call: { name: "computer_handoff", args }, stream: [1] })) as never, exec: async (name) => { ran.push(name); return "ok"; } });
    expect(ran).toEqual(["desktop", "browser"]);
    expect(r.ok && r.handoff?.kind).toBe("signin");
    expect(COMPUTER_MODEL_IDS).toContain("qalam");
    expect(typeof browserStudioFor).toBe("function");
  });
});
