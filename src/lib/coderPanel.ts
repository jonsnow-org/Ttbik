// The owner's control panel (Mini App "panel" section and the bot's /panel), owner's order 2026-10-21. Owner only: every caller checks
// the verified Telegram id first (coderApp.ts tier, coderSections.ts tierFor).
//   training — Sham's Kaggle notebooks and Nova 1, read from the public logs of the Kaggle monitor (sham-restarter.yml) and the read-only
//              inspector (sham-kaggle-inspect.yml); the weekly GPU split is summed from the monitor's "Nova 1:" lines since the last reset
//              (Saturday 00:00 UTC). Nova 1's switch is training/nova1/kaggle/run_request.json on branch training/nova1.
//   actions  — pause / resume Nova 1's cycle (edits "done" in that file: a running session always finishes and saves) and a monitor run
//              (workflow_dispatch of sham-restarter.yml with live=1: the same pass its schedule makes, never a stop). Both go through GitHub's API with the owner's token (PANEL_GITHUB_TOKEN, else
//              CODER_GITHUB_TOKEN); without a token with that access they answer "unavailable" and change nothing.
//   users    — counts only (chats, active in 7 days, active subscriptions per plan).
//   health   — the model Studios, sandbox backends and search engines (same checks as the "status" op).
//   steps    — what only the owner can do by hand (e.g. deploying the Nova 1 Studio on ModelScope after the GGUF upload).
import { prismaDb, type Db } from "@/lib/coderAuth";
import { ghRead, readFeed } from "@/lib/panelFeed";

const REPO = "jonsnow-org/Ttbik";
const NOVA_BRANCH = "training/nova1";
const NOVA_FILE = "training/nova1/kaggle/run_request.json";
const WEEKLY_GPU_H = 30;
type F = typeof fetch;

const token = () => (process.env.PANEL_GITHUB_TOKEN || process.env.CODER_GITHUB_TOKEN || "").trim();
const gh = (f: F, path: string, init: RequestInit = {}) => ghRead(f, path, token(), init);   // token first, else the public feed (src/lib/panelFeed.ts)

/** Last Saturday 00:00 UTC (Kaggle's weekly GPU-quota reset). */
export function weekStart(now = Date.now()): number {
  const d = new Date(now);
  const midnight = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  return midnight - ((d.getUTCDay() + 1) % 7) * 86400000;
}

/** Keeps the lines that describe notebooks from a GitHub Actions job log (timestamps cut, nothing else of the log). */
export function statusLines(log: string): string[] {
  return log
    .split("\n")
    .map((l) => l.replace(/^\S+Z\s/, "").trim())
    .filter((l) => /^(دفتر \d+|Nova 1:|status: |=====|المسارات|عدد الدفاتر)/.test(l))
    .slice(0, 40);
}

/** Weekly GPU hours from the monitor's Nova 1 lines: "(… X س)" after a Sham GPU session or a Nova 1 session ended. */
export function gpuHours(lines: string[]): { sham: number; nova: number } {
  let sham = 0, nova = 0;
  for (const l of lines) {
    const m = l.match(/([\d.]+) س\)/);
    if (!m) continue;
    if (l.includes("لدفتر شام")) sham += Number(m[1]);
    else if (l.includes("انتهت جلسته")) nova += Number(m[1]);
  }
  return { sham: Math.round(sham * 10) / 10, nova: Math.round(nova * 10) / 10 };
}

let cache: { at: number; data: any } | null = null;

async function runs(f: F, wf: string, since: number, max: number) {
  const r = await gh(f, `/actions/workflows/${wf}/runs?per_page=${max}&created=>=${new Date(since).toISOString().slice(0, 10)}`).catch(() => null);
  if (!r?.ok) return [];
  const j: any = await r.json().catch(() => ({}));
  return (j.workflow_runs || []).map((x: any) => ({ id: x.id, at: x.created_at, event: x.event, conclusion: x.conclusion || x.status, url: x.html_url }));
}

async function runLines(f: F, runId: number): Promise<string[]> {
  const j: any = await gh(f, `/actions/runs/${runId}/jobs`).then((r) => r.json()).catch(() => ({}));
  const job = (j.jobs || [])[0];
  if (!job) return [];
  const log = await gh(f, `/actions/jobs/${job.id}/logs`).then((r) => (r.ok ? r.text() : "")).catch(() => "");
  return statusLines(log);
}

export async function training(f: F = fetch, now = Date.now()) {
  if (cache && now - cache.at < 10 * 60000) return cache.data;
  const ws = weekStart(now);
  const [mon, insp] = await Promise.all([runs(f, "sham-restarter.yml", ws, 40), runs(f, "sham-kaggle-inspect.yml", now - 86400000, 1)]);
  const latest = mon[0] ? await runLines(f, mon[0].id) : [];
  // every monitor run of this quota week, for the GPU split (cached 10 minutes)
  const week = (await Promise.all(mon.slice(0, 40).map((r: any) => runLines(f, r.id)))).flat().filter((l) => l.startsWith("Nova 1:")).reverse();
  const used = gpuHours(week);
  const request = await f(`https://raw.githubusercontent.com/${REPO}/${NOVA_BRANCH}/${NOVA_FILE}`, { cache: "no-store", signal: AbortSignal.timeout(10000) })
    .then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const data = {
    monitor: mon[0] || null,
    monitorLines: latest,
    inspector: insp[0] || null,
    inspectorLines: insp[0] ? await runLines(f, insp[0].id) : [],
    gpu: { weekStart: new Date(ws).toISOString(), nextReset: new Date(ws + 7 * 86400000).toISOString(), quotaHours: WEEKLY_GPU_H, shamHours: used.sham, novaHours: used.nova,
           leftHours: Math.max(0, Math.round((WEEKLY_GPU_H - used.sham - used.nova) * 10) / 10), rule: "sham: 1 GPU session / week, then CPU · nova1: the rest" },
    nova: { request, paused: Boolean(request?.done), notebook: "https://www.kaggle.com/code/jonsnowjonsnow/nova1-coder", lastLines: week.slice(-5) },
    logsReadable: Boolean(token()) || Boolean(await readFeed(f)),
  };
  cache = { at: now, data };
  return data;
}

export async function users(db: Db = prismaDb) {
  const one = async (sql: string) => Number(((await db.query<any>(sql).catch(() => [])) as any[])[0]?.n || 0);
  const chats = await one(`SELECT count(*)::int AS n FROM coder_chat_state WHERE state ? 'menu'`);
  const active7d = await one(`SELECT count(*)::int AS n FROM coder_chat_state WHERE state ? 'menu' AND updated_at > now() - interval '7 days'`);
  const subs = (await db.query<any>(`SELECT plan_id, count(*)::int AS n FROM coder_subscriptions WHERE status = 'active' AND (period_end IS NULL OR period_end > now()) GROUP BY plan_id`).catch(() => [])) as any[];
  return { chats, active7d, subscriptions: Object.fromEntries(subs.map((r) => [r.plan_id, Number(r.n)])) };
}

export async function health() {
  const { coderStudioUrls } = await import("@/lib/openCoderStudio");
  const { sandboxHealth } = await import("@/lib/coderSandbox");
  const { searchHealth } = await import("@/lib/coderWeb");
  const { allStudioStatus } = await import("@/lib/openCoderStudio");
  const { ctxTokens, historyChars } = await import("@/lib/coderContext");
  const { novaEnginePaused } = await import("@/lib/novaEnginePause");
  const sts = novaEnginePaused() ? [] : await allStudioStatus(7000).catch(() => [] as (Record<string, unknown> | null)[]);   // Nova is paused (owner 2026-12-07): its Studios are not probed
  const studios = sts.map((x, i) => ({
    n: i + 1,
    ok: Boolean(x && x.phase === "ready"),
    phase: x ? String(x.phase || "?") : "down",
    queue: Number(x?.queue) || 0,
    ctx: Number(x?.ctx) || 0,
    memFreeGb: x?.mem_available_gb != null ? Number(x.mem_available_gb) : null,
    upMin: x?.uptime_s != null ? Math.round(Number(x.uptime_s) / 60) : null,
    error: x?.error ? String(x.error).slice(0, 140) : "",
  }));
  const sandbox = sandboxHealth().map((b) => ({ id: b.id, configured: b.configured, ok: b.ok }));
  return {
    studio: { ok: studios.some((x) => x.ok), count: coderStudioUrls().length, ready: studios.filter((x) => x.ok).length },
    studios,
    live: { ctx: ctxTokens(), historyChars: historyChars(), quickLane: process.env.CODER_FRONT_ACK !== "0" && studios.length > 1 },
    novaPaused: novaEnginePaused(),
    nova1Studio: studios.some((x) => x.ok),       // Nova's own dedicated Lightning inference pool
    oracle: Boolean((process.env.CODER_SANDBOX_ORACLE_URL || "").trim()),
    sandbox,
    search: searchHealth().map((s) => ({ name: s.name, ok: s.ok })),
  };
}

/** The models that are served right now, read from the public registry (branch model-endpoints): what the owner needs to know first. */
export async function modelsHealth(f: F = fetch, now = Date.now()) {
  const names: [string, string][] = [["sham1", "Sham 1"], ["shampro", "Sham Pro"], ["computer", "Computer"], ["media", "Media"], ["nova", "Nova"]];
  return Promise.all(names.map(async ([id, label]) => {
    const r: any = await f(`https://raw.githubusercontent.com/${REPO}/model-endpoints/${id}.json`, { cache: "no-store", signal: AbortSignal.timeout(8000) }).then((x) => (x.ok ? x.json() : null)).catch(() => null);
    const beat = r?.t ? Math.max(0, Math.round(now / 1000 - Number(r.t))) : null;
    return { id, label, phase: r ? String(r.phase || "?") : "no record", startedAt: r?.started ? new Date(Number(r.started) * 1000).toISOString() : null, heartbeatAgeS: beat, alive: Boolean(r && beat !== null && beat < 900 && r.phase === "ready") };
  }));
}

/** Qalam's pre-training: the last slice's report and the held-out loss curve, from the public release `qalam-state` that .github/workflows/qalam-train.yml writes (read only). */
export async function qalamStatus(f: F = fetch) {
  const get = (name: string) => f(`https://github.com/${REPO}/releases/download/qalam-state/${name}`, { cache: "no-store", signal: AbortSignal.timeout(12000) }).then((x) => (x.ok ? x.text() : "")).catch(() => "");
  const [slice, prog, samp] = await Promise.all([get("last_slice.json"), get("progress.jsonl"), get("samples.json")]);
  let samples: any = null;
  try { samples = samp ? JSON.parse(samp) : null; } catch { samples = null; }
  let last: any = null;
  try { last = slice ? JSON.parse(slice) : null; } catch { last = null; }
  const curve = prog.split("\n").filter(Boolean).map((l) => { try { return JSON.parse(l); } catch { return null; } }).filter((x: any) => x && typeof x.held_loss === "number" && !x.slice_steps).slice(-24);
  return { started: Boolean(last), last, curve, samples };
}

/** Owner-only manual steps still open (shown in the panel until they are done). The Nova 1 / 35B Studio step was removed 2026-12-02: Nova is the 9B line served from the international Studio and that Studio is deployed by workflow, not by hand. */
export function pendingSteps() {
  const steps: { id: string; ar: string; en: string }[] = [];
  return steps;
}

/** Training overview for the owner panel (Mini App is UI only): every platform's working / stalled / stopped trainers, and each model's own self-training result. Read-only. */
export async function trainingOverview(f: F = fetch, now = Date.now()) {
  const t = await training(f, now).catch(() => null);
  const { census } = await import("@/lib/trainingCensus");
  const { selfTrainBoth } = await import("@/lib/selfTrainStatus");
  const lines = (t?.monitorLines || []).filter((l: string) => l.startsWith("دفتر"));
  const [c, selfTrain] = await Promise.all([census(f, lines, t?.monitor?.at || null, now), selfTrainBoth(f)]);
  return { census: c, selfTrain, gpu: t?.gpu || null, monitor: t?.monitor || null, logsReadable: Boolean(t?.logsReadable) };
}

export async function panel(db: Db = prismaDb, f: F = fetch) {
  const [t, u, h, m] = await Promise.all([training(f).catch(() => null), users(db), health().catch(() => null), modelsHealth(f).catch(() => [])]);
  return { training: t, users: u, health: h, models: m, steps: pendingSteps() };
}

/** pause | resume Nova 1's cycle, or start a monitor run. Returns a short result; never throws for a missing token. */
export async function panelAction(action: string, f: F = fetch): Promise<{ ok: boolean; message: string }> {
  if (!token()) return { ok: false, message: "no GitHub token with access (PANEL_GITHUB_TOKEN)" };
  if (action === "monitor_run") {
    const r = await gh(f, `/actions/workflows/sham-restarter.yml/dispatches`, { method: "POST", body: JSON.stringify({ ref: "main", inputs: { live: "1" } }) }).catch(() => null);
    cache = null;
    return r && r.status === 204 ? { ok: true, message: "monitor run started" } : { ok: false, message: `GitHub refused (${r?.status ?? "network"})` };
  }
  if (action === "nova_pause" || action === "nova_resume") {
    const cur = await gh(f, `/contents/${NOVA_FILE}?ref=${encodeURIComponent(NOVA_BRANCH)}`).then((r) => (r.ok ? r.json() : null)).catch(() => null) as any;
    if (!cur?.sha) return { ok: false, message: "cannot read Nova 1's switch" };
    const req = JSON.parse(Buffer.from(cur.content, "base64").toString("utf8"));
    req.done = action === "nova_pause";
    const body = { message: `Nova 1: ${action === "nova_pause" ? "pause" : "resume"} the Kaggle cycle (owner panel)`, branch: NOVA_BRANCH, sha: cur.sha,
                   content: Buffer.from(JSON.stringify(req, null, 2) + "\n").toString("base64") };
    const r = await gh(f, `/contents/${NOVA_FILE}`, { method: "PUT", body: JSON.stringify(body) }).catch(() => null);
    cache = null;
    return r?.ok ? { ok: true, message: action === "nova_pause" ? "paused: no new sessions (a running one finishes and saves)" : "resumed" }
                 : { ok: false, message: `GitHub refused (${r?.status ?? "network"})` };
  }
  return { ok: false, message: "unknown action" };
}

/** The panel as one Telegram message (bot /panel). */
export function panelText(d: Awaited<ReturnType<typeof panel>>): string {
  const t = d.training, u = d.users, h = d.health;
  const trt = (iso?: string) => (iso ? new Date(new Date(iso).getTime() + 3 * 3600000).toISOString().slice(5, 16).replace("T", " ") + " TRT" : "—");
  const out = ["🎛 لوحة المالك", ""];
  out.push("🧠 التدريب");
  if (t) {
    out.push(`GPU هذا الأسبوع: شام ${t.gpu.shamHours} س · نوفا 1 ${t.gpu.novaHours} س · الباقي ~${t.gpu.leftHours} س من ${t.gpu.quotaHours} (إعادة الضبط ${trt(t.gpu.nextReset)})`);
    out.push(`نوفا 1: ${t.nova.request?.enabled ? (t.nova.paused ? "⏸ موقوف (لا جلسات جديدة)" : "🟢 مفعّل") : "⚪ غير مفعّل"}${t.nova.request?.not_before ? ` · يبدأ بعد ${trt(t.nova.request.not_before)}` : ""}`);
    if (t.monitor) out.push(`آخر تشغيل للمراقب: ${trt(t.monitor.at)} (${t.monitor.conclusion})`);
    out.push(...t.monitorLines.filter((l: string) => l.startsWith("دفتر") || l.startsWith("Nova 1:")).slice(0, 8));
    if (!t.logsReadable) out.push("(سجلات المراقب تحتاج PANEL_GITHUB_TOKEN)");
  } else out.push("تعذّرت القراءة الآن");
  out.push("", `👥 المستخدمون: ${u.chats} · نشطون 7 أيام: ${u.active7d} · اشتراكات: ${Object.entries(u.subscriptions).map(([k, v]) => `${k} ${v}`).join("، ") || "0"}`);
  if (h) {
    out.push(`🩺 الاستوديوهات ${h.studio.ready}/${h.studio.count} جاهزة · Oracle ${h.oracle ? "✅" : "—"} · استوديو نوفا ${h.nova1Studio ? "✅" : "—"}`);
    for (const x of h.studios) out.push(`  ${x.ok ? "✅" : x.phase === "loading" ? "⏳" : "❌"} Studio ${x.n}${x.ok ? ` · طابور ${x.queue} · حرّ ${x.memFreeGb ?? "—"}GB` : ` · ${x.error || x.phase}`}`);
    out.push(`⚙️ السياق ${h.live.ctx} · نافذة المحادثة ${h.live.historyChars} حرف · الرد السريع ${h.live.quickLane ? "مفعّل" : "متوقف"}`);
    out.push(`الصناديق: ${h.sandbox.filter((b) => b.configured).map((b) => `${b.id}${b.ok ? "✅" : "⏳"}`).join(" ") || "—"}`);
  }
  if (d.steps.length) out.push("", "📝 خطوات يدوية باقية:", ...d.steps.map((s) => `• ${s.ar}`));
  return out.join("\n").slice(0, 4000);
}
