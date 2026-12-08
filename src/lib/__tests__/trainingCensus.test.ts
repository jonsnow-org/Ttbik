// Owner panel: the working / stalled / stopped census per platform and each model's own self-training status. Samples are real lines of the live logs of 2026-12-01.
import { GITHUB_TRAINERS, judgeWorkflow, modelOf, parseKaggleLines, parseStudioLog, resetCensusCache, summarise, census } from "@/lib/trainingCensus";
import { parseStatus, selfTrainStatus } from "@/lib/selfTrainStatus";
import { appOp } from "@/lib/coderApp";
import { fakeDb } from "./coderFakes";

const KAGGLE = [
  "دفتر 1 [jonsnowjonsnow/notebook3-8 — https://www.kaggle.com/code/jonsnowjonsnow/notebook3-8]: RUNNING — يعمل، لا إجراء",
  "دفتر 2 [jonsnowjonsnow/notebook — https://www.kaggle.com/code/jonsnowjonsnow/notebook]: كان ERROR — دُفعت نسخة جديدة (pushed)",
  "دفتر 6 [jonsnowjonsnow/sham-v2-tools-train — https://www.kaggle.com/code/jonsnowjonsnow/sham-v2-tools-train]: COMPLETE — ينتظر: 5 دفاتر تعمل الآن (الحد 5 في كاكل)",
  "دفتر 7 [jonsnowjonsnow/sham-v2-media-train — https://www.kaggle.com/code/jonsnowjonsnow/sham-v2-media-train]: ERROR — ينتظر: 5 دفاتر تعمل الآن (الحد 5 في كاكل)",
];
const STUDIOS = [
  "2026-12-01T22:29:12.4706852Z sham-trainer-1 | [studio-guard] ai/Jonjithup/sham-runner-1: Running -> left alone (running)",
  "2026-12-01T22:29:12.4707381Z sham-trainer-1 | [studio-guard] ai/Jonjithup/coder-inference-server-16: Running -> left alone (running)",
  "2026-12-01T22:29:12.4707938Z sham-trainer-1 | [studio-guard] cn/novaai2026/sham2-tldm: Sleeping -> wake (Sleeping) deploy HTTP 200",
  "2026-12-01T22:29:12.4708500Z sham-trainer-1 | [studio-guard] cn/novaai2026/sham-donor-qwen35-9b-test: Running -> left alone (running)",
  "2026-12-01T22:29:12.4711765Z sham-trainer-1 | [studio-guard] ai/Jonjithup/sham-trainer-1: HTTP 404 -> left alone (http 404)",
  "2026-12-01T22:29:12.4712293Z sham-trainer-1 | [studio-guard] ai/Jonjithup/sham-trainer-tools: HTTP 404 -> left alone (http 404)",
  "2026-12-01T22:29:12.4707000Z sham-trainer-1 | [studio-guard] cn/novaai2026/sham-trainer-1: Running -> left alone (running)",
  '2026-12-01T22:29:12.4721085Z sham-trainer-1: {"phase": "error-retrying", "error": "RuntimeError: cycle process exited with code 1", "last": {"steps": 1098}, "cycle": 108, "minutes_since_last_line": 2}',
].join("\n");

test("a model is told by its own name: Sham Pro's carry v2, Nova's carry nova, the rest is Sham 1's", () => {
  expect(modelOf("sham-v2-tools-train")).toBe("sham_pro");
  expect(modelOf("sham2-tldm")).toBe("sham_pro");
  expect(modelOf("nova-inference-server")).toBe("nova");
  expect(modelOf("notebook3-8")).toBe("sham1");
});

test("Kaggle lines: running works; a just-restarted error is stalled, not working; complete is stopped", () => {
  const it = parseKaggleLines(KAGGLE);
  expect(it.map((x) => [x.name, x.health])).toEqual([["notebook3-8", "working"], ["notebook", "stalled"], ["sham-v2-tools-train", "stopped"], ["sham-v2-media-train", "stalled"]]);
  expect(it[3].model).toBe("sham_pro");
  expect(it[3].note).toContain("حدّ 5");
});

test("Studios: only trainers that really run are listed; a 404 or sleeping Studio is dropped (ModelScope is blocked, nothing to fix); a trainer reporting error-retrying is stalled; the site decides the platform", () => {
  const it = parseStudioLog(STUDIOS);
  const by = (n: string, p: string) => it.find((x) => x.name === n && x.platform === p)!;
  expect(it.find((x) => /donor|coder-inference/.test(x.name))).toBeUndefined();
  expect(by("sham-runner-1", "modelscope_ai").health).toBe("working");
  expect(it.find((x) => x.name === "sham-trainer-1" && x.platform === "modelscope_ai")).toBeUndefined();     // HTTP 404: dropped
  expect(it.find((x) => x.name === "sham-trainer-tools")).toBeUndefined();
  expect(it.find((x) => x.name === "sham2-tldm")).toBeUndefined();                                          // asleep: dropped
  expect(it.every((x) => x.health !== "stopped")).toBe(true);
  expect(by("sham-trainer-1", "modelscope_cn")).toMatchObject({ health: "stalled" });
  expect(by("sham-trainer-1", "modelscope_cn").note).toContain("exited with code 1");
});

test("a scheduled workflow is judged against its own schedule", () => {
  const now = Date.parse("2026-12-02T00:00:00Z");
  const run = (hAgo: number, conclusion: string | null = "success", status = "completed") => ({ at: new Date(now - hAgo * 3600000).toISOString(), status, conclusion });
  expect(judgeWorkflow([run(3)], 6, now).health).toBe("working");
  expect(judgeWorkflow([run(20)], 6, now).health).toBe("stalled");           // the schedule is late
  expect(judgeWorkflow([run(60)], 6, now).health).toBe("stopped");
  expect(judgeWorkflow([run(2, "failure"), run(8, "failure")], 6, now).note).toContain("فشل متكرر");
  expect(judgeWorkflow([run(9, null, "in_progress")], 5.5, now).health).toBe("stalled");   // a loop that never finished
  expect(judgeWorkflow([run(1, null, "in_progress")], 5.5, now).health).toBe("working");
  expect(judgeWorkflow([], 6, now).health).toBe("stopped");
  expect(judgeWorkflow([run(24 * 53)], 0, now).health).toBe("stopped");      // on-demand, last run long ago
});

test("totals add up per platform and per model; GitHub trainers belong to Sham 1 / shared, none to Nova or Sham Pro", () => {
  expect(GITHUB_TRAINERS.every((t) => t.model === "sham1" || t.model === "shared")).toBe(true);
  const c = summarise([...parseKaggleLines(KAGGLE), ...parseStudioLog(STUDIOS)], "2026-12-02T00:00:00Z", true, { kaggle: null, studios: null });
  const k = c.platforms.find((p) => p.id === "kaggle")!;
  expect([k.working, k.stalled, k.stopped, k.total]).toEqual([1, 2, 1, 4]);
  expect(c.platforms.reduce((a, p) => a + p.total, 0)).toBe(c.items.length);
  expect(c.byModel.sham_pro.total + c.byModel.sham1.total + c.byModel.nova.total + c.byModel.shared.total).toBe(c.items.length);
});

test("census reads the status run's log and the workflows; without a token it reports nothing but says so", async () => {
  resetCensusCache();
  delete process.env.PANEL_GITHUB_TOKEN; delete process.env.CODER_GITHUB_TOKEN;
  const none = await census((async () => { throw new Error("no network"); }) as any, KAGGLE, "2026-12-01T23:00:00Z", 1);
  expect(none.tokenOk).toBe(false);
  expect(none.items).toHaveLength(4);                                         // only the monitor lines the panel already holds
  resetCensusCache();
  process.env.PANEL_GITHUB_TOKEN = "t";
  const now = Date.parse("2026-12-02T00:00:00Z");
  const f = (async (url: string) => {
    if (url.includes("sham-trainer-status.yml/runs")) return new Response(JSON.stringify({ workflow_runs: [{ id: 9, created_at: "2026-12-01T22:28:39Z", status: "completed", conclusion: "success" }] }), { status: 200 });
    if (url.includes("/actions/runs/9/jobs")) return new Response(JSON.stringify({ jobs: [{ id: 5 }] }), { status: 200 });
    if (url.includes("/actions/jobs/5/logs")) return new Response(STUDIOS, { status: 200 });
    if (url.includes("sham-cpu-trainer.yml/runs")) return new Response(JSON.stringify({ workflow_runs: [{ id: 1, created_at: "2026-11-30T22:00:00Z", status: "completed", conclusion: "success" }] }), { status: 200 });
    return new Response(JSON.stringify({ workflow_runs: [] }), { status: 200 });
  }) as any;
  const c = await census(f, KAGGLE, "2026-12-01T23:00:00Z", now);
  expect(c.tokenOk).toBe(true);
  expect(c.asOf).toEqual({ kaggle: "2026-12-01T23:00:00Z", studios: "2026-12-01T22:28:39Z" });
  expect(c.items.find((i) => i.name === "sham-cpu-trainer")).toMatchObject({ health: "stalled", note: expect.stringContaining("متأخرة") });   // 26 h since the last success, schedule every 6 h
  expect(c.items.find((i) => i.name === "lightning")).toBeUndefined();         // removed 2026-12-08 with modal and sham-distill: stopped and old rows are not listed
  delete process.env.PANEL_GITHUB_TOKEN;
  resetCensusCache();
});

test("self-training status: only THIS model's file is accepted; a missing file is an honest 'no round yet'", async () => {
  const j = { model: "nova", lineage: "nova-9b-live", version: 2, rounds: 5, promoted: 2, rolled_back: 1, no_change: 2, generated_at: 1, last_round: { at: 1, source: "donor:x", decision: "candidate", reason: "ok", promoted: true, mean_diff: -0.002, se: 0.0002, verdict: "BETTER", guards_ok: true }, history: [{ at: 1, decision: "no-change" }] };
  expect(parseStatus("nova", j)!.version).toBe(2);
  expect(parseStatus("sham_pro", j)).toBeNull();                              // never another model's numbers
  expect(parseStatus("nova", { model: "nova", history: "x", last_round: null })!.history).toEqual([]);
  process.env.PANEL_GITHUB_TOKEN = "t";
  const urls: string[] = [];
  const f404 = (async (u: string) => { urls.push(u); return new Response("", { status: 404 }); }) as any;
  const v = await selfTrainStatus("sham_pro", f404);
  expect(v.available).toBe(false);
  expect(v.why).toContain("sham-pro-self-train-state");
  expect(urls[0]).toContain("sham-pro-self-train-state/status.json");          // the public raw file first (no token needed)
  const ok = await selfTrainStatus("nova", (async () => new Response(JSON.stringify(j), { status: 200 })) as any);
  expect(ok).toMatchObject({ available: true });
  delete process.env.PANEL_GITHUB_TOKEN;
});

test("owner_training is the owner's only", async () => {
  await expect(appOp({ chatId: 1, tier: "user" }, "owner_training", {}, { bot: {} as any, botRow: {} as any, db: fakeDb() } as any)).rejects.toMatchObject({ status: 403 });
});

test("the panel reads without a token from the published feed (the stored token expires)", async () => {
  const { feedAnswer, resetFeedCache } = await import("@/lib/panelFeed");
  resetFeedCache();
  const feed = { at: "2026-12-08T00:00:00Z", runs: { "sham-restarter.yml": [{ id: 7, created_at: "2026-12-08T00:00:00Z", status: "completed", conclusion: "success" }], "sham-trainer-status.yml?success": [{ id: 9, created_at: "x", status: "completed", conclusion: "success" }] }, logs: { "7": "دفتر 1 [a/b]: RUNNING — يعمل" } };
  const f = (async (u: string) => (String(u).endsWith("/panel-data/feed.json") ? new Response(JSON.stringify(feed), { status: 200 }) : new Response("", { status: 404 }))) as any;
  const runs = await (await feedAnswer(f, "/actions/workflows/sham-restarter.yml/runs?per_page=5"))!.json();
  expect(runs.workflow_runs[0].id).toBe(7);
  expect((await (await feedAnswer(f, "/actions/workflows/sham-trainer-status.yml/runs?per_page=5&status=success"))!.json()).workflow_runs[0].id).toBe(9);
  expect(await (await feedAnswer(f, "/actions/jobs/7/logs"))!.text()).toContain("دفتر 1");
  expect(await feedAnswer(f, "/actions/workflows/unknown.yml/runs?per_page=5")).toBeNull();
  resetFeedCache();
});
