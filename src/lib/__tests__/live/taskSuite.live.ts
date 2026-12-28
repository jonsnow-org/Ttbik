// LIVE task-level evaluation + latency suite (run only by .github/workflows/task-suite-live.yml). It MEASURES, it produces no training data.
// For each model SEPARATELY (coder = Nova, sham = Sham v1, sham_v2 = Sham v2) it sends a fixed list of everyday tasks through the bot's own production entry
// points against the REAL Studios of that model (nothing is sent to Telegram) and prints one table row per task: pass/fail, seconds to the first visible message, total seconds, why.
// A task passes only when a real final answer exists: not empty, no error notice, no raw tool-call markup shown as the answer, and the expected fact when there is one.
import fs from "fs";
import path from "path";
import { drive, handleCoderSections, later, saveState } from "@/lib/coderSections";
import { continueShamRun, handleNovaBotUpdate } from "@/lib/novaBotLogic";
import { shamVariant } from "@/lib/shamStudio";
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";
import { fakeBot } from "../coderFakes";
import { pgDb } from "../pgDb";

const botRow = { id: "bot1", token: "T", webhookSecret: "whs", isActive: true, template: "NOVA_BOT" } as any;
jest.mock("@/lib/prisma", () => {
  const actual = jest.requireActual("@/lib/prisma");
  const row = { id: "bot1", token: "T", webhookSecret: "whs", isActive: true, template: "NOVA_BOT" };
  const bot = new Proxy(actual.prisma.bot, { get: (t: any, k) => (k === "findUnique" ? async (a: any) => (a?.where?.id === "bot1" ? row : t.findUnique(a)) : t[k]) });
  // the Shams keep memory and threads through prisma's raw SQL; the runner has no database, so they silently kept nothing (live 2026-12-26: a saved colour was
  // never recalled). Raw SQL goes to the suite's own in-memory SQL.
  const sql = () => require("../pgDb").pgDb();
  const raw: Record<string, unknown> = { $executeRawUnsafe: (q: string, ...a: unknown[]) => sql().exec(q, ...a), $queryRawUnsafe: (q: string, ...a: unknown[]) => sql().query(q, ...a) };
  return { ...actual, prisma: new Proxy(actual.prisma, { get: (t: any, k) => (k === "bot" ? bot : typeof k === "string" && k in raw ? raw[k] : t[k]) }) };
});
jest.mock("@/lib/shamExec", () => {
  const runs = new Map<string, any>();
  return { ...jest.requireActual("@/lib/shamExec"),
    shamSaveRun: async (run: any) => { runs.set(run.runId, JSON.parse(JSON.stringify(run))); },
    shamTakeRun: async (_chat: number, runId: string) => { const r = runs.get(runId) ?? null; runs.delete(runId); return r; } };
});
jest.setTimeout(20_400_000);
(process.env as any).NODE_ENV = "production";

import { PROGRESS, TASKS, judge, type SuiteTask } from "./taskSuiteRules";

async function runTask(model: string, task: SuiteTask, db: any): Promise<{ first: number; answer?: number; total: number; reply: string; finished: boolean; tools: string[] }> {
  const chat = 4242;
  const sham = model === "sham" || model === "sham_v2";
  if (!task.keep) {
    await db.exec("DELETE FROM coder_tasks").catch(() => null);
    await saveState(chat, { mode: sham ? "sham" : "coder", think: false, messages: [], notes: "", inbox: [], run: null, model, ...(process.env.SUITE_TLDM === "1" ? { perModel: { [model]: { tldm: true } } } : {}) } as any, db);   // SUITE_TLDM=1: measure the model with its own T-LDM head on (the user setting; off by default in the app)
  }
  const { bot, sent } = fakeBot();
  const realFetch = global.fetch;
  global.fetch = (async (input: any, init?: any) => {
    const url = String(input);
    if (url.endsWith("/api/coder/continue")) {
      const b = JSON.parse(String(init?.body || "{}"));
      const [who, ...rest] = String(b.chatId).split("#");
      later(() => drive(bot, botRow, Number(who), b.chain, db, 30000, rest.join("#")));
      return new Response("{}", { status: 202 });
    }
    if (url.endsWith("/api/sham/continue")) {
      const b = JSON.parse(String(init?.body || "{}"));
      const [who, ...rest] = String(b.chatId).split("#");
      later(() => continueShamRun(bot, Number(who), b.botId, rest.join("#")));
      return new Response("{}", { status: 202 });
    }
    // What really reaches the model (read a failure, never guess it): the size and the end of every prompt, and whether the transcript carries the tool's result.
    const m = url.match(/gradio_api\/call\/(generate_chat|generate_chat_stream|agent_step|generate_any)$/);
    if (m && init?.body) {
      try {
        const data = JSON.parse(String(init.body)).data as unknown[];
        const sent = String(data?.[0] || "");
        process.stderr.write(`SUITE_SENT | ${model} | ${task.id} | ${m[1]} | ${sent.length} chars | result-in-prompt=${/souqtools|package\.json \(/.test(sent)} | ${sent.slice(-420).replace(/\s+/g, " ")}\n`);
      } catch { /* diagnostics only */ }
    }
    // GitHub refuses unauthenticated reads from a shared runner address (403 «rate limit», live 2026-12-26: file-read failed though the model did its part). The bot
    // reads with the owner's token; the suite reads with the workflow's own read-only token.
    if (url.startsWith("https://api.github.com/") && process.env.SUITE_GH_TOKEN && (!init?.method || init.method === "GET")) {
      const headers = new Headers(init?.headers || {});
      if (!headers.has("authorization")) headers.set("authorization", `Bearer ${process.env.SUITE_GH_TOKEN}`);
      return realFetch(input, { ...init, headers });
    }
    return realFetch(input, init);
  }) as any;
  const startId = Number(((await db.query(`SELECT COALESCE(MAX(id),0) AS m FROM coder_task_events`).catch(() => [{ m: 0 }])) as any[])[0]?.m || 0);
  const t0 = Date.now();
  const update = { update_id: Date.now(), message: { chat: { id: chat }, from: { id: chat, first_name: "Owner" }, text: task.text } };
  try {
    // the handler may run the whole task in this process (it did for 3+ hours on a repository-reading task, 2026-11-12): the suite's own limit must apply to it too
    const work = sham ? shamVariant.run(model === "sham" ? "v1" : "v2", () => handleNovaBotUpdate(bot, botRow, update)) : handleCoderSections(bot, botRow, update, db);
    await Promise.race([Promise.resolve(work), new Promise((res) => setTimeout(res, task.limitS * 1000))]);
  } catch (e) {
    global.fetch = realFetch;
    return { first: -1, total: Math.round((Date.now() - t0) / 1000), reply: "", finished: true, tools: ["EXCEPTION " + String((e as Error)?.message || e).slice(0, 160)], outputs: [] as string[] };
  }
  const answers = () => sent.filter((s: any) => s.text && !PROGRESS.test(s.text));
  let first = -1;
  let answerAt = -1;     // seconds to the first real answer text (not a progress line): what the user waits for
  let finished = false;
  let stableSince = 0;
  let lastLen = -1;
  const tools: string[] = [];       // only calls that did not come back as an error
  const outputs: string[] = [];
  let pendingTool = "";
  let lastEvent = startId;
  let sawTaskEvents = false;
  while (Date.now() - t0 < task.limitS * 1000 && !finished) {
    await new Promise((r) => setTimeout(r, 1500));
    if (first < 0 && sent.length) first = Math.round((Date.now() - t0) / 1000);
    if (answerAt < 0 && answers().length) answerAt = Math.round((Date.now() - t0) / 1000);
    const rows = (await db.query(`SELECT id, kind, text FROM coder_task_events WHERE id > $1 ORDER BY id`, lastEvent).catch(() => [])) as any[];
    for (const e of rows) {
      lastEvent = Number(e.id);
      sawTaskEvents = true;
      if (e.kind === "tool") { if (pendingTool) tools.push(pendingTool); pendingTool = String(e.text || "").slice(0, 60); }
      if (e.kind === "info") {
        const out = String(e.text || "");
        if (/^(?:error|exit code [1-9])/i.test(out)) pendingTool = "";
        else { outputs.push(out); if (pendingTool) { tools.push(pendingTool); pendingTool = ""; } }
      }
      if (["done", "failed"].includes(String(e.kind))) finished = true;
    }
    // 2026-12-24: Sham Pro needs ~130 s per model step on the CPU Studio (prefill of the tool block); the old 150 s of silence ended the task after the first progress line and scored a slow answer as "no answer". Now 420 s.
    // a plain reply (no task run) and Sham's replies have no "done" event: finished once an answer exists and nothing new arrived for a while
    const len = answers().map((s: any) => s.text).join("").length;
    if (len !== lastLen) { lastLen = len; stableSince = Date.now(); }
    // a step line («✅ computer_write — …») is never the end; plain words that stay unchanged for 90 s are (before, the 420 s wait equalled the task limit, so a
    // reply that came in 11 s was scored «did not finish»)
    const lastAnswer = String(answers().slice(-1)[0]?.text || "").trim();
    const stepLine = /^(✅|▫️|❌|⏳)/.test(lastAnswer);
    if (!sawTaskEvents && len > 0 && Date.now() - stableSince > (model === "sham_v2" ? (stepLine ? 420000 : 90000) : sham ? 20000 : 8000)) finished = true;   // Sham Pro answers on 2 CPUs: a step line («✅ computer_write») can precede the real answer by minutes (2026-12-08 run 47962009030 ended computer-file after 20 s of quiet)
  }
  global.fetch = realFetch;
  // diagnostics (owner 2026-11-22: "the models do not call their tools"): every task event and every message the bot sent, so a failure can be read, not guessed.
  try {
    const evs = (await db.query(`SELECT id, kind, text FROM coder_task_events WHERE id > $1 ORDER BY id`, startId).catch(() => [])) as any[];
    for (const e of evs.slice(0, 60)) process.stderr.write(`SUITE_EVT | ${model} | ${task.id} | ${e.kind} | ${String(e.text || "").replace(/\s+/g, " ").slice(0, 200)}\n`);
    for (const m of sent.slice(0, 40)) process.stderr.write(`SUITE_MSG | ${model} | ${task.id} | ${String((m as any).text || "").replace(/\s+/g, " ").slice(0, 200)}\n`);
  } catch { /* diagnostics only */ }
  return { first, answer: answerAt, total: Math.round((Date.now() - t0) / 1000), reply: answers().map((s: any) => String(s.text)).join("\n"), finished, tools: pendingTool ? [...tools, pendingTool] : tools, outputs };
}

test("task suite: every model separately", async () => {
  // the models now run behind the endpoint registry (GitHub runners), not on the old Studios: point the routes at the live records (needs CRON_SECRET for the derived tokens)
  if (process.env.CRON_SECRET) process.stderr.write(`SUITE_ENDPOINTS | live records: ${(await syncEndpointEnv()).join(",") || "none"}\n`);
    { const t = setInterval(() => { void syncEndpointEnv().catch(() => undefined); }, 60_000); (t as { unref?: () => void }).unref?.(); }   // a runner-hosted model changes its address on every hand-over: keep following it, as the site does (otherwise ConnectionRefused mid-suite)
  process.env.SUPER_ADMIN_TELEGRAM_ID = "4242";
  process.env.CODER_TOKEN_KEY = "live-test";
  const models = (process.env.SUITE_MODELS || "coder,sham,sham_v2").split(",").map((x) => x.trim()).filter(Boolean);
  const only = (process.env.SUITE_TASKS || "").split(",").map((x) => x.trim()).filter(Boolean);
  const tasks = TASKS.filter((t) => !only.length || only.includes(t.id));
  const rows: Record<string, unknown>[] = [];
  for (const model of models) {
    const db: any = pgDb();
    // the memory tables exist in production; here they must be made (the thread layer hands its own database to the memory layer, which creates tables only for its own)
    await require("@/lib/shamMemory").ensureTables(db);
    for (const task of tasks) {
      const r = await runTask(model, task, db);
      const v = judge(task, model, r.reply, r.finished, r.tools, r.outputs);
      const row = { model, task: task.id, pass: v.pass, first_s: r.first, total_s: r.total, why: v.why, tools: r.tools.length, reply: r.reply.replace(/\s+/g, " ").slice(0, 220) };
      rows.push(row);
      process.stderr.write(`SUITE | ${model} | ${task.id} | ${v.pass ? "PASS" : "FAIL"} | first ${r.first}s | answer ${r.answer ?? -1}s | total ${r.total}s | ${v.why || "ok"} | tools ${r.tools.length} | ${row.reply}\n`);
    }
  }
  const out = process.env.PROBE_OUT || "/tmp";
  fs.writeFileSync(path.join(out, "task-suite.json"), JSON.stringify({ at: new Date().toISOString(), rows }, null, 1));
  const table = ["| model | task | result | first s | total s | why |", "|---|---|---|---|---|---|", ...rows.map((r: any) => `| ${r.model} | ${r.task} | ${r.pass ? "PASS" : "FAIL"} | ${r.first_s} | ${r.total_s} | ${r.why} |`)];
  for (const m of models) {
    const mine = rows.filter((r: any) => r.model === m) as any[];
    table.push(`| **${m}** | passed ${mine.filter((r) => r.pass).length}/${mine.length} | | | ${mine.reduce((a, r) => a + r.total_s, 0)} | |`);
  }
  fs.writeFileSync(path.join(out, "task-suite.md"), table.join("\n") + "\n");
  console.log("SUITE_TABLE\n" + table.join("\n"));
  expect(rows.length).toBe(models.length * tasks.length);     // the suite measures; a failing task is a row, not a crashed job
});
