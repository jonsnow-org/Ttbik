const saved: unknown[] = [], kicked: string[] = [];
jest.mock("@/lib/shamExec", () => ({
  ...jest.requireActual("@/lib/shamExec"),
  shamTakePending: jest.fn(async () => ({ id: "s1_0", type: "function", function: { name: "connector_api", arguments: "{}" },
    sham1: { botId: "b", runId: "r1", request: "انشر", messages: [], leg: 0, mode: {} } })),
  shamRunTool: jest.fn(async () => "HTTP 200"),
  shamSaveRun: jest.fn(async (run: unknown) => { saved.push(run); }),
}));
jest.mock("@/lib/shamAgent", () => ({ ...jest.requireActual("@/lib/shamAgent"), shamToolCtx: jest.fn(async () => ({})) }));
jest.mock("@/lib/shamHost", () => ({ shamRunHost: { continuation: async (_b: string, key: string, leg: string) => { kicked.push(`${key} ${leg}`); return { error: "no route in this test" }; } } }));

import { shamHandleApproval } from "@/lib/shamRun";

describe("Sham 1 goes on with its task after the user's tap", () => {
  it("saves what it did and the result, and hands the task to its next leg", async () => {
    const edits: string[] = [];
    await shamHandleApproval({ answer: async () => {}, edit: async (t: string) => { edits.push(t); }, editWithApproval: async () => {} } as never, 7, "shamok", "x");
    expect(saved).toHaveLength(1);
    const run = saved[0] as { leg: number; variant: string; messages: { role: string; content: string }[] };
    expect([run.leg, run.variant, run.messages.map((m) => m.role), run.messages[1].content]).toEqual([1, "v1", ["assistant", "tool"], "HTTP 200"]);
    expect(kicked).toEqual(["7#r1 sham1"]);
    expect(edits[0]).toContain("HTTP 200");
  });
});
