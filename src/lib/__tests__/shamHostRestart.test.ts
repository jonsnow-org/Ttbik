import { hostAway, shamAgentRun, shamToolDefs, type ShamAsk } from "@/lib/shamAgent";
import type { ShamCtx } from "@/lib/shamExec";
import { shamNoteFailure, shamVariant } from "@/lib/shamStudio";

const ctx = { chatId: 1, db: { exec: async () => undefined, query: async () => [] }, githubToken: null, chatKey: "sham:1", runId: "sham-1", owner: true } as unknown as ShamCtx;
const gone = "generate_any @ old.trycloudflare.com: HTTP 530 on submit";

describe("the model's host restarts in the middle of a task", () => {
  it("tells an absent host from a slow or wrong one", () => {
    expect(hostAway(gone)).toBe(true);
    expect(hostAway("generate_any @ x: network (limit 90 s): fetch failed")).toBe(true);
    expect(hostAway("generate_any @ x: TimeoutError (limit 90 s)")).toBe(false);
  });

  it("waits and asks again, and the task goes on", async () => {
    let n = 0;
    const ask: ShamAsk = async () => { if (n++ === 0) { shamNoteFailure(gone); return null; } return { type: "text", text: "عاد الخادم وأكملت." }; };
    const r = await shamVariant.run("v2", () => shamAgentRun({ text: "أكمل المهمة", ctx, tools: shamToolDefs(false), budgetMs: 120000, continuable: true, ask }));
    expect(r).toMatchObject({ kind: "text", text: "عاد الخادم وأكملت." });
  });

  it("keeps the saved task for the next leg when the host is not back yet", async () => {
    const ask: ShamAsk = async () => { shamNoteFailure(gone); return null; };
    const r = await shamVariant.run("v2", () => shamAgentRun({ text: "أكمل المهمة", ctx, tools: shamToolDefs(false), budgetMs: 40000, continuable: true, ask }));
    expect(r.kind).toBe("more");
  });
});
