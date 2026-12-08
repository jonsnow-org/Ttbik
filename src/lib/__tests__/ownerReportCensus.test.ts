// What the owner reads in /report: a notebook queued for a Kaggle slot is waiting (not a problem); a real failure is; English engine words are Arabic.
jest.mock("@/lib/coderPanel", () => ({
  modelsHealth: async () => [{ id: "sham1", label: "Sham 1", phase: "ready", startedAt: null, heartbeatAgeS: 60, alive: true }, { id: "shampro", label: "Sham Pro", phase: "ready", startedAt: null, heartbeatAgeS: 60, alive: true }],
  qalamStatus: async () => ({ started: false, last: null, curve: [], samples: null }),
  users: async () => ({ chats: 1, active7d: 1, subscriptions: {} }),
  trainingOverview: async () => ({
    census: {
      items: [
        { platform: "kaggle", model: "sham1", name: "notebook3-8", health: "working", note: "يعمل الآن" },
        { platform: "kaggle", model: "sham_pro", name: "sham-v2-tools-train", health: "stopped", note: "اكتمل، ينتظر دوره" },
        { platform: "github", model: "sham1", name: "sham-decoder-refine", health: "stalled", note: "آخر تشغيل failure قبل 3 س" },
      ],
      byModel: { sham1: { working: 1, stalled: 1, stopped: 0, total: 2 }, sham_pro: { working: 0, stalled: 0, stopped: 1, total: 1 }, nova: { working: 0, stalled: 0, stopped: 0, total: 0 }, shared: { working: 0, stalled: 0, stopped: 0, total: 0 } },
    },
    selfTrain: { nova: { status: null, why: "", available: false, model: "nova" }, sham_pro: { available: true, why: "", model: "sham_pro", status: { version: 0, rounds: 1, promoted: 0, rolled_back: 0, last_round: { decision: "no-change", at: 1796516243 } } } },
    gpu: null, monitor: null, logsReadable: true,
  }),
}));
import { ownerReports } from "@/lib/ownerReport";

const db = { exec: async () => undefined, query: async () => [] } as never;

it("a queued notebook is waiting, a failing workflow is the only problem, no English decision words", async () => {
  const parts = await ownerReports(db, (async () => { throw new Error("offline"); }) as unknown as typeof fetch);
  expect(parts[0]).toContain("مشاكل (1)");
  expect(parts[0]).toContain("sham-decoder-refine");
  expect(parts[0]).not.toContain("sham-v2-tools-train");
  expect(parts[2]).toContain("⏳ 1 ينتظر دوره");
  expect(parts[2]).toContain("بلا تغيير");
  expect(parts[2]).not.toContain("no-change");
});
