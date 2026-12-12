// LIVE mission runner (run only by .github/workflows/sham-pro-path-probe.yml with suite=mission). Owner 2026-12-12: «تمرّر لشام برو أمرًا (تحليل بوت السلاسل اليومية ثم تطويره) وتتابع كل عمله،
// تعرف ماذا ينفّذ وأين يفشل وتصلح». The task suite stops after one leg (~270 s) and shows only the step lines; this runs the SAME agent loop the bot runs (shamAgentRun, the real tools,
// the real Studio) in ONE long leg and prints every event with its time, every tool call, its result and the final answer, so the failure can be read, not guessed.
import { shamAgentRun, shamToolDefs } from "@/lib/shamAgent";
import { shamVariant } from "@/lib/shamStudio";
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";

jest.setTimeout(6_000_000);
(process.env as any).NODE_ENV = "production";

const MISSION = process.env.MISSION || "";
const MINUTES = Math.max(5, Math.min(80, Number(process.env.MINUTES || 40)));

it("Sham Pro carries one mission to its end, every step printed", async () => {
  console.log("MISSION | endpoints synced:", (await syncEndpointEnv()).join(","));
  console.log("MISSION | text:", MISSION.slice(0, 600));
  const t0 = Date.now();
  const at = () => `${Math.round((Date.now() - t0) / 1000)}s`;
  const ctx = { chatId: 777001, db: { exec: async () => undefined, query: async () => [] }, githubToken: null, chatKey: "sham:777001", runId: "mission-" + Date.now(), owner: true, modelId: "sham_v2" } as never;
  const r = await shamVariant.run("v2", () => shamAgentRun({
    text: MISSION, ctx, tools: shamToolDefs(false), budgetMs: MINUTES * 60_000, askMs: 250_000, maxSteps: 40, maxNew: 400,
    onEvent: (kind: string, text: string) => console.log(`MISSION | ${at()} | ${kind} | ${String(text).replace(/\s+/g, " ").slice(0, 700)}`),
    onStep: (e: unknown) => console.log(`MISSION | ${at()} | step | ${JSON.stringify(e).slice(0, 300)}`),
  } as never));
  const res = r as { kind?: string; text?: string; used?: string[]; steps?: number };
  console.log(`MISSION | ${at()} | RESULT kind=${res.kind} steps=${res.steps} used=${(res.used || []).join(",")}`);
  console.log(`MISSION | FINAL | ${String(res.text || "").replace(/\s+/g, " ").slice(0, 3500)}`);
  expect(true).toBe(true);
});
