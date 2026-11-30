jest.mock("@/lib/shamExec", () => ({
  shamConfirmText: (c: { function?: { name?: string } }) => `confirm ${c?.function?.name}`,
  shamSavePending: async () => "pend1",
  shamSaveRun: async () => undefined,
}));
jest.mock("@/lib/shamThreads", () => ({ saveChatTurn: jest.fn(async () => undefined) }));
jest.mock("@/lib/shamAdminNotice", () => ({ shamAdminNotice: jest.fn(async () => undefined) }));
jest.mock("@/lib/shamContinuation", () => ({ postShamContinuation: jest.fn(async () => ({ ok: true })) }));

import { shamDeliver, setShamRunHost, SHAM_TOOL_PLAN_NOTICE, type ShamSurface } from "@/lib/shamRun";
import { saveChatTurn } from "@/lib/shamThreads";

const rows: Array<[string, string, string]> = [];
const statuses: Array<[string, string]> = [];
setShamRunHost({
  task: { event: async (r, k, t) => { rows.push([r, k, t]); }, status: async (r, s) => { statuses.push([r, s]); } },
  continuation: async () => ({ url: "https://x/api/sham/continue", body: "{}" }),
});

function surface() {
  const calls: string[] = [];
  const s: ShamSurface = {
    drop: async () => { calls.push("drop"); },
    notice: async (t) => { calls.push(`notice:${t}`); },
    say: async (t) => { calls.push(`say:${t}`); },
    background: async () => { calls.push("background"); },
    confirm: async (t, id) => { calls.push(`confirm:${t}:${id}`); },
    deliverReply: async (r) => { calls.push(`reply:${r?.type}:${(r as { text?: string } | null)?.text ?? ""}`); return true; },
    deliverWords: async (t) => { calls.push(`words:${t}`); },
    snapshot: () => ({}),
  };
  return { s, calls };
}
beforeEach(() => { rows.length = 0; statuses.length = 0; (saveChatTurn as jest.Mock).mockClear(); });
const base = { used: [] as string[], steps: 2 };

describe("Sham's run decides; the surface only shows", () => {
  it("a stop is recorded for the Mini App and shown as a notice", async () => {
    const { s, calls } = surface();
    expect(await shamDeliver(s, 7, { kind: "stopped", ...base }, "q", "b", 0, "run1")).toBe(true);
    expect(calls).toEqual(["drop", "notice:⏹️ أُوقفت المهمة."]);
    expect(statuses).toContainEqual(["run1", "stopped"]);
  });
  it("nothing in time is a failed task and false", async () => {
    const { s } = surface();
    expect(await shamDeliver(s, 7, { kind: "none", ...base }, "q", "b", 0, "run1")).toBe(false);
    expect(rows).toContainEqual(["run1", "failed", "no answer from Sham in time"]);
  });
  it("a write waits for approval: saved, task waiting, the surface asks", async () => {
    const { s, calls } = surface();
    await shamDeliver(s, 7, { kind: "confirm", call: { id: "1", type: "function", function: { name: "github_push", arguments: "{}" } } as never, ...base }, "q", "b", 0, "run1");
    expect(calls).toEqual(["drop", "confirm:confirm github_push:pend1"]);
    expect(statuses).toContainEqual(["run1", "waiting"]);
  });
  it("words: task rows written, the surface shows them, the turn is remembered", async () => {
    const { s, calls } = surface();
    await shamDeliver(s, 7, { kind: "text", text: "أنا بخير.", ...base }, "كيف حالك", "b", 0, "run1");
    expect(calls).toEqual(["words:أنا بخير."]);
    expect(rows.map((r) => r[1])).toEqual(["text", "done"]);
    expect(saveChatTurn).toHaveBeenCalledWith(7, "كيف حالك", "أنا بخير.");
  });
  it("streamed words are not written twice to the task rows", async () => {
    const { s } = surface();
    await shamDeliver(s, 7, { kind: "text", text: "مرحبا", ...base }, "q", "b", 0, "run1", true);
    expect(rows.map((r) => r[1])).toEqual(["done"]);
  });
  it("a tool plan written as the answer is not shown as one", async () => {
    const { s, calls } = surface();
    await shamDeliver(s, 7, { kind: "text", text: "← sandbox_exec ثم sandbox_write_file", ...base }, "q", "b", 0, "run1");
    expect(calls).toEqual([`say:${SHAM_TOOL_PLAN_NOTICE}`]);
    expect(rows.some((r) => r[1] === "failed")).toBe(true);
    expect(saveChatTurn).not.toHaveBeenCalled();
  });
  it("a reply (words) is remembered only when the surface says the live draft was finished", async () => {
    const { s } = surface();
    await shamDeliver(s, 7, { kind: "reply", reply: { type: "text", text: "تم" } as never, ...base }, "q", "b", 0);
    expect(saveChatTurn).toHaveBeenCalledWith(7, "q", "تم");
  });
  it("carrying on in the background: first leg says so, the next leg is handed over", async () => {
    const { s, calls } = surface();
    expect(await shamDeliver(s, 7, { kind: "more", messages: [], ...base }, "q", "b", 0, "run1")).toBe(true);
    expect(calls).toEqual(["background"]);
  });
});
