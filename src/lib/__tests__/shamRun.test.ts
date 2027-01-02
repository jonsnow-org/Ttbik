jest.mock("@/lib/shamExec", () => ({
  shamConfirmText: (c: { function?: { name?: string } }) => `confirm ${c?.function?.name}`,
  shamSavePending: async () => "pend1",
  shamSaveRun: async () => undefined,
  shamCheckpoint: async () => undefined,
  shamClearCheckpoint: jest.fn(async () => undefined),
  shamClaimLostRuns: jest.fn(async () => []),
}));
jest.mock("@/lib/shamThreads", () => ({ saveChatTurn: jest.fn(async () => undefined), loadChatMemory: jest.fn(async () => null) }));
jest.mock("@/lib/shamAgent", () => ({ shamAgentRun: jest.fn(), shamToolCtx: jest.fn(async () => ({})), shamToolDefs: () => [] }));
jest.mock("@/lib/shamV1Reply", () => ({ shamV1Reply: jest.fn() }));
jest.mock("@/lib/shamAdminNotice", () => ({ shamAdminNotice: jest.fn(async () => undefined) }));
jest.mock("@/lib/shamContinuation", () => ({ postShamContinuation: jest.fn(async () => ({ ok: true })) }));

import { shamChatTurn, shamDeliver, shamMiniAppRun, shamMediaFastLane, shamStartAppTask, setShamRunHost, shamResumeLost, SHAM_TOOL_PLAN_NOTICE, type ShamSurface } from "@/lib/shamRun";
import { shamV1Reply } from "@/lib/shamV1Reply";
import { saveChatTurn } from "@/lib/shamThreads";

const laterFns: Array<() => Promise<unknown>> = [];
const rows: Array<[string, string, string]> = [];
const statuses: Array<[string, string]> = [];
setShamRunHost({
  task: { event: async (r, k, t) => { rows.push([r, k, t]); }, status: async (r, s) => { statuses.push([r, s]); }, touch: async () => undefined, isActive: async () => true },
  startTask: async (_c, t) => { rows.push([t.runId, "start", t.title]); },
  closeStaleTasks: async () => undefined,
  threadId: async () => null,
  draftStopped: () => false,
  clearStopped: () => undefined,
  later: (fn) => { laterFns.push(fn); },
  appTaskGate: async (_c, model) => { if (model === "blocked") throw new Error("model not available"); return { variant: model === "sham_v2" ? "v2" : "v1", mode: { think: true } }; },
  media: {
    intent: (text) => (/صورة/.test(text) ? { kind: "image" as const, subject: text.replace("صورة", "").trim() } : null),
    cleanEnglishPrompt: (x) => x,
    translateSystem: "t",
    splitAspect: (x) => ({ prompt: x }),
    sexualMinor: () => false,
  },
  tldmAllowed: () => true,
  isPlatformOwner: () => true,
  isOwner: () => true,
  mediaAsked: () => false,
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
    sendFile: async () => undefined,
    typing: async () => { calls.push("typing"); },
    stream: () => null,
    steps: () => ({}),
    begin: async (r) => { calls.push(`begin:${r}`); },
    mediaAction: async (k) => { calls.push(`action:${k}`); },
    tool: async (l) => { calls.push(`tool:${l}`); },
    stepDone: async (ok) => { calls.push(`done:${ok}`); },
    sayPlain: async (t) => { calls.push(`plain:${t}`); },
    sendChecked: async (t) => { calls.push(`checked:${t}`); return true; },
    trace: (l) => { calls.push(`trace:${l}`); },
    sendMedia: async (k) => { calls.push(`media:${k}`); },
  };
  return { s, calls };
}
beforeEach(() => { rows.length = 0; statuses.length = 0; laterFns.length = 0; (saveChatTurn as jest.Mock).mockClear(); });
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
  it("a tool plan written as the answer is not shown as one (Sham Pro)", async () => {
    const { s, calls } = surface();
    const { shamVariant } = await import("@/lib/shamStudio");
    await shamVariant.run("v2", () => shamDeliver(s, 7, { kind: "text", text: "← sandbox_exec ثم sandbox_write_file", ...base }, "q", "b", 0, "run1"));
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

describe("the Mini App run is Sham's code, written to task rows", () => {
  beforeEach(() => {
    process.env.MODELSCOPE_API_TOKEN = "x";
    // Each Sham is ready only through its own endpoint and token (src/lib/coderModels.ts).
    process.env.SHAM_V1_LIGHTNING_URLS = "https://sham-v1.lightning.ai";
    process.env.SHAM_V1_LIGHTNING_TOKEN = "v1-tok";
    process.env.SHAM_V2_URL = "https://sham-v2-server.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "v2-tok";
  });
  it("Sham 1: its own words go to the task rows, the turn is remembered", async () => {
    (shamV1Reply as jest.Mock).mockResolvedValue({ text: "مرحبا بك", said: true });
    const { s } = surface();
    await shamMiniAppRun(s, 7, "مرحبا", "b", "run9", "v1", {});
    expect(rows.filter((r) => r[0] === "run9").map((r) => r[1])).toEqual(expect.arrayContaining(["text", "done"]));
    expect(rows).toContainEqual(["run9", "text", "مرحبا بك"]);
    expect(statuses).toContainEqual(["run9", "done"]);
    expect(saveChatTurn).toHaveBeenCalledWith(7, "مرحبا", "مرحبا بك");
  });
  it("a failure says at which stage it stopped", async () => {
    (shamV1Reply as jest.Mock).mockRejectedValue(new Error("boom"));
    const { s } = surface();
    await shamMiniAppRun(s, 7, "q", "b", "run10", "v1", {});
    const failed = rows.find((r) => r[0] === "run10" && r[1] === "failed")!;
    expect(failed[2]).toContain("generate with Sham 1");
    expect(failed[2]).toContain("boom");
    expect(statuses).toContainEqual(["run10", "failed"]);
  });
});

describe("the Mini App only routes: starting a Sham task is Sham's code", () => {
  it("passes the gate, opens the task row and runs later with the variant and settings the gate gave", async () => {
    const ran: Array<[string, unknown, string]> = [];
    const r = await shamStartAppTask({ chatId: 7, text: "اكتب خطة", botId: "b", modelId: "sham_v2", run: async (v, m, id) => { ran.push([v, m, id]); } });
    expect(r.queued).toBe(false);
    expect(rows).toContainEqual([r.runId, "start", "اكتب خطة"]);
    expect(rows.find((x) => x[1] === "info")![2]).toContain("شام v2");
    expect(laterFns).toHaveLength(1);
    await laterFns[0]();
    expect(ran).toEqual([["v2", { think: true }, r.runId]]);
  });
  it("a refused gate starts nothing", async () => {
    await expect(shamStartAppTask({ chatId: 7, text: "x", botId: "b", modelId: "blocked", run: async () => undefined })).rejects.toThrow("model not available");
    expect(rows).toHaveLength(0);
  });
  it("a run that throws becomes a failed task, not a silent one", async () => {
    await shamStartAppTask({ chatId: 7, text: "x", botId: "b", modelId: "sham", run: async () => { throw new Error("studio down"); } });
    await laterFns[0]();
    expect(rows.some((x) => x[1] === "failed" && x[2].includes("studio down"))).toBe(true);
    expect(statuses.some((x) => x[1] === "failed")).toBe(true);
  });
});

describe("the media lane is Sham's code too", () => {
  it("a message that is not a media request is not taken", async () => {
    const { s, calls } = surface();
    expect(await shamMediaFastLane(s, 7, "كيف حالك", "b")).toBe(false);
    expect(calls).toEqual([]);
  });
  it("a picture request opens the one progress message, a task row and hands the job to the next leg", async () => {
    const { s, calls } = surface();
    expect(await shamMediaFastLane(s, 7, "صورة قطة", "b")).toBe(true);
    expect(calls).toEqual(["begin:صورة قطة", "action:image"]);
    expect(rows.some((r) => r[1] === "start" && r[2] === "صورة قطة")).toBe(true);
  });
});

describe("which path answers a chat message is Sham's decision", () => {
  it("Sham 1 answers with its own words, sent checked, and the turn is remembered", async () => {
    (shamV1Reply as jest.Mock).mockResolvedValue({ text: "أهلًا بك", said: true });
    const { s, calls } = surface();
    await shamChatTurn(s, 7, "مرحبا", "b", async () => true, async () => undefined);
    expect(calls).toContain("checked:أهلًا بك");
    expect(saveChatTurn).toHaveBeenCalledWith(7, "مرحبا", "أهلًا بك");
  });
  it("Sham 1's plain notice (nothing said) is sent but not remembered as its turn", async () => {
    (shamV1Reply as jest.Mock).mockResolvedValue({ text: "لم يخرج رد", said: false });
    const { s, calls } = surface();
    await shamChatTurn(s, 7, "؟", "b", async () => true, async () => undefined);
    expect(calls).toContain("checked:لم يخرج رد");
    expect(saveChatTurn).not.toHaveBeenCalled();
  });
  it("a throw is never silence", async () => {
    (shamV1Reply as jest.Mock).mockRejectedValue(new Error("studio down"));
    const { s, calls } = surface();
    await shamChatTurn(s, 7, "مرحبا", "b", async () => true, async () => undefined);
    expect(calls.some((c) => c.startsWith("notice:⚠️ تعذّر على شام الرد") && c.includes("studio down"))).toBe(true);
  });
});

describe("a Sham task whose server died mid-leg", () => {
  const exec = () => jest.requireMock("@/lib/shamExec") as { shamClaimLostRuns: jest.Mock; shamClearCheckpoint: jest.Mock };
  const lost = (resumes: number) => [{ run: { chatId: 7, botId: "bot1", runId: "sham-7-x", request: "مهمة", messages: [], leg: 3, variant: "v2", mode: {} }, resumes }];
  beforeEach(() => { rows.length = 0; statuses.length = 0; });

  it("is handed to a new leg and says so", async () => {
    exec().shamClaimLostRuns.mockResolvedValueOnce(lost(1));
    const post = (jest.requireMock("@/lib/shamContinuation") as { postShamContinuation: jest.Mock }).postShamContinuation;
    post.mockClear();
    expect(await shamResumeLost(7)).toBe(1);
    expect(post).toHaveBeenCalledTimes(1);
    expect(rows.some(([r, k, t]) => r === "sham-7-x" && k === "info" && t.includes("أعيد المرحلة"))).toBe(true);
  });

  it("is closed honestly after it died three times", async () => {
    exec().shamClaimLostRuns.mockResolvedValueOnce(lost(3));
    expect(await shamResumeLost(7)).toBe(0);
    expect(statuses).toContainEqual(["sham-7-x", "failed"]);
    expect(exec().shamClearCheckpoint).toHaveBeenCalledWith("sham-7-x", 3);
  });
});
