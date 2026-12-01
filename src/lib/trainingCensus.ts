// How many training notebooks / Studios / scheduled trainers really work, per platform and per model (owner panel, t126u). Nothing is assumed:
//   kaggle        the last run of the Kaggle monitor (sham-restarter.yml): one line per watched notebook, parsed by `parseKaggleLines`
//   modelscope    the last run of sham-trainer-status.yml: the trainer Studio's own guard lines `[studio-guard] ai|cn/<owner>/<repo>: <Phase> -> …` and its phase report
//   github        the scheduled training workflows listed in GITHUB_TRAINERS: judged from their last runs against their own schedule
//   other         Lightning and Modal workflows: judged the same way (Lightning is off by the owner's decision of 2026-11-23)
// working = it is running or ran on time and succeeded; stalled = it exists and should be running but is failing, late or waiting; stopped = finished, asleep, not deployed or not run for days.
// UI only: the Mini App shows this; no model logic lives here. Needs the same GitHub token as the rest of the panel (PANEL_GITHUB_TOKEN / CODER_GITHUB_TOKEN); without it every list is empty and says so.
const REPO = "jonsnow-org/Ttbik";
type F = typeof fetch;

export type Health = "working" | "stalled" | "stopped";
export type ModelId = "nova" | "sham_pro" | "sham1" | "shared";
export type Platform = "modelscope_ai" | "modelscope_cn" | "kaggle" | "github" | "other";
export type Item = { platform: Platform; model: ModelId; name: string; health: Health; note: string; at?: string };
export type Row = { id: Platform; working: number; stalled: number; stopped: number; total: number; items: Item[] };
export type Census = { at: string; tokenOk: boolean; asOf: { kaggle: string | null; studios: string | null }; platforms: Row[]; byModel: Record<ModelId, { working: number; stalled: number; stopped: number; total: number }>; items: Item[] };

const token = () => (process.env.PANEL_GITHUB_TOKEN || process.env.CODER_GITHUB_TOKEN || "").trim();
const gh = (f: F, path: string, init: RequestInit = {}) =>
  f(`https://api.github.com/repos/${REPO}${path}`, { ...init, headers: { Accept: "application/vnd.github+json", "User-Agent": "coder-panel", ...(token() ? { Authorization: `Bearer ${token()}` } : {}), ...(init.headers || {}) }, signal: AbortSignal.timeout(15000) });

/** Which model a notebook / Studio / workflow belongs to, by its own name (docs/NOTEBOOKS_REGISTRY.md): Sham Pro's carry v2, Nova's carry nova, the rest is Sham 1's or shared. */
export function modelOf(name: string): ModelId {
  const n = name.toLowerCase();
  if (/nova/.test(n)) return "nova";
  if (/sham-v2|sham_v2|sham2|sham-pro|sham_pro/.test(n)) return "sham_pro";
  if (/sham|notebook/.test(n)) return "sham1";
  return "shared";
}

/** "دفتر 1 [owner/slug — url]: RUNNING — يعمل، لا إجراء" (one watched notebook of the Kaggle monitor). */
export function parseKaggleLines(lines: string[]): Item[] {
  const out: Item[] = [];
  for (const l of lines) {
    const m = l.match(/^دفتر \d+ \[([^\s\]]+)(?: — [^\]]*)?\]:\s*(.*)$/);
    if (!m) continue;
    const name = m[1].split("/").pop() || m[1];
    const rest = m[2];
    const state = (rest.match(/(RUNNING|ERROR|COMPLETE|CANCEL\w*|QUEUED|NEW|UNKNOWN)/) || [])[1] || "UNKNOWN";
    const pushed = /pushed|دُفعت/.test(rest);
    let health: Health, note: string;
    if (state === "RUNNING") { health = "working"; note = "يعمل الآن"; }
    else if (pushed) { health = "stalled"; note = `كان ${state} فأُعيد تشغيله الآن (لم يثبت بعد)`; }
    else if (state === "ERROR") { health = "stalled"; note = /ينتظر/.test(rest) ? "خطأ، ينتظر مكاناً (حدّ 5 دفاتر)" : "خطأ ولم يُعد تشغيله"; }
    else if (state === "COMPLETE") { health = "stopped"; note = /ينتظر/.test(rest) ? "اكتمل، ينتظر دوره" : "اكتمل"; }
    else { health = "stopped"; note = state; }
    out.push({ platform: "kaggle", model: modelOf(name), name, health, note });
  }
  return out;
}

const TRAINER = /(trainer|runner|tldm)/i;

/** The trainer Studios the status run saw. `[studio-guard] ai/Jonjithup/sham-runner-1: Running -> left alone` and `sham-trainer-1: {"phase": …}`. */
export function parseStudioLog(log: string): Item[] {
  const seen = new Map<string, { site: "ai" | "cn"; name: string; phase: string; http?: string }>();
  const phases = new Map<string, { phase: string; error: string; mins: number | null }>();
  for (const raw of log.split("\n")) {
    const l = raw.replace(/^\uFEFF?\S+Z\s/, "").trim();
    const g = l.match(/\[studio-guard\]\s+(ai|cn)\/[^/\s]+\/([^:\s]+):\s*(.+?)\s*->/);
    if (g) {
      const http = g[3].match(/^HTTP\s+(\d+)/);
      seen.set(`${g[1]}/${g[2]}`, { site: g[1] as "ai" | "cn", name: g[2], phase: g[3], http: http ? http[1] : undefined });
      continue;
    }
    const p = l.match(/^([\w.-]+):\s*(\{.*\})\s*$/);
    if (p) {
      try {
        const j = JSON.parse(p[2]);
        if (typeof j === "object" && j && ("phase" in j || "error" in j)) phases.set(p[1], { phase: String(j.phase || ""), error: String(j.error || "").slice(0, 120), mins: typeof j.minutes_since_last_line === "number" ? j.minutes_since_last_line : null });
      } catch { /* a truncated line */ }
    }
  }
  const out: Item[] = [];
  for (const s of seen.values()) {
    if (!TRAINER.test(s.name)) continue;
    const ph = phases.get(s.name);
    const platform: Platform = s.site === "ai" ? "modelscope_ai" : "modelscope_cn";
    let health: Health, note: string;
    if (s.http && s.http !== "200") { health = "stopped"; note = `لا يستجيب (HTTP ${s.http})`; }
    else if (/sleep/i.test(s.phase)) { health = "stopped"; note = "نائم"; }
    else if (/running/i.test(s.phase)) {
      if (ph && s.site === "cn" && /error/i.test(ph.phase)) { health = "stalled"; note = `يعيد المحاولة: ${ph.error || ph.phase}`; }
      else if (ph && s.site === "cn" && ph.mins != null && ph.mins > 60) { health = "stalled"; note = `لا سطر جديد منذ ${ph.mins} د`; }
      else { health = "working"; note = ph && s.site === "cn" ? `يعمل (${ph.phase || "—"})` : "Studio يعمل (دون تقرير مرحلة)"; }
    } else { health = "stopped"; note = s.phase; }
    out.push({ platform, model: modelOf(s.name), name: s.name, health, note });
  }
  return out;
}

export type Run = { at: string; status: string; conclusion: string | null };
/** A scheduled workflow against its own schedule. cadenceH 0 = on demand only (counts as working only if run in the last 24 h). */
export function judgeWorkflow(runs: Run[], cadenceH: number, now: number, loopMaxH = 7): { health: Health; note: string; at?: string } {
  const r = runs[0];
  if (!r) return { health: "stopped", note: "لم يُشغَّل قط" };
  const ageH = (now - Date.parse(r.at)) / 3600000;
  const at = r.at;
  const ago = ageH >= 48 ? `${Math.round(ageH / 24)} يوماً` : `${Math.round(ageH)} س`;
  if (r.status !== "completed") return ageH > loopMaxH ? { health: "stalled", note: `عالق «قيد التشغيل» منذ ${ago}`, at } : { health: "working", note: "قيد التشغيل", at };
  if (r.conclusion !== "success") {
    const twice = runs[1] && runs[1].status === "completed" && runs[1].conclusion !== "success";
    return { health: "stalled", note: `آخر تشغيل ${r.conclusion}${twice ? " (فشل متكرر)" : ""} قبل ${ago}`, at };
  }
  if (cadenceH <= 0) return ageH <= 24 ? { health: "working", note: `نجح قبل ${ago}`, at } : { health: "stopped", note: `عند الطلب فقط؛ آخر تشغيل قبل ${ago}`, at };
  if (ageH <= 2 * cadenceH + 2) return { health: "working", note: `نجح قبل ${ago} (كل ${cadenceH} س)`, at };
  if (ageH <= 6 * cadenceH) return { health: "stalled", note: `الجدولة متأخرة: آخر نجاح قبل ${ago} والدورة ${cadenceH} س`, at };
  return { health: "stopped", note: `توقف: آخر تشغيل قبل ${ago}`, at };
}

/** The scheduled / on-going trainers that live in GitHub Actions or on the other free platforms (read from .github/workflows). */
export const GITHUB_TRAINERS: { file: string; name: string; platform: Platform; cadenceH: number; model: ModelId; off?: string }[] = [
  { file: "sham-cpu-trainer.yml", name: "sham-cpu-trainer", platform: "github", cadenceH: 6, model: "sham1" },
  { file: "sham-distill.yml", name: "sham-distill", platform: "github", cadenceH: 6, model: "shared" },
  { file: "sham-decoder-refine.yml", name: "sham-decoder-refine", platform: "github", cadenceH: 12, model: "sham1" },
  { file: "sham-self-update-auto.yml", name: "sham-self-update-auto", platform: "github", cadenceH: 5.5, model: "sham1" },
  { file: "sham-modal.yml", name: "modal", platform: "other", cadenceH: 0, model: "sham1" },
  { file: "sham-lightning.yml", name: "lightning", platform: "other", cadenceH: 0, model: "sham1", off: "مُعطَّل بقرار المالك (2026-11-23)" },
];

const LABEL_ORDER: Platform[] = ["modelscope_ai", "modelscope_cn", "kaggle", "github", "other"];

export function summarise(items: Item[], at: string, tokenOk: boolean, asOf: Census["asOf"]): Census {
  const platforms: Row[] = LABEL_ORDER.map((id) => {
    const its = items.filter((i) => i.platform === id);
    return { id, working: its.filter((i) => i.health === "working").length, stalled: its.filter((i) => i.health === "stalled").length, stopped: its.filter((i) => i.health === "stopped").length, total: its.length, items: its };
  });
  const byModel = {} as Census["byModel"];
  for (const m of ["nova", "sham_pro", "sham1", "shared"] as ModelId[]) {
    const its = items.filter((i) => i.model === m);
    byModel[m] = { working: its.filter((i) => i.health === "working").length, stalled: its.filter((i) => i.health === "stalled").length, stopped: its.filter((i) => i.health === "stopped").length, total: its.length };
  }
  return { at, tokenOk, asOf, platforms, byModel, items };
}

async function latestRun(f: F, wf: string, extra = ""): Promise<(Run & { id: number })[]> {
  const r = await gh(f, `/actions/workflows/${wf}/runs?per_page=5${extra}`).catch(() => null);
  if (!r?.ok) return [];
  const j: any = await r.json().catch(() => ({}));
  return (j.workflow_runs || []).map((x: any) => ({ id: x.id, at: x.created_at, status: x.status, conclusion: x.conclusion }));
}

async function jobLog(f: F, runId: number): Promise<string> {
  const j: any = await gh(f, `/actions/runs/${runId}/jobs`).then((r) => r.json()).catch(() => ({}));
  const job = (j.jobs || [])[0];
  return job ? await gh(f, `/actions/jobs/${job.id}/logs`).then((r) => (r.ok ? r.text() : "")).catch(() => "") : "";
}

let cache: { at: number; data: Census } | null = null;

/** The live census. `monitorLines` = the last Kaggle-monitor lines the panel already reads (src/lib/coderPanel.ts). Cached 10 minutes. */
export async function census(f: F = fetch, monitorLines: string[] = [], monitorAt: string | null = null, now = Date.now()): Promise<Census> {
  if (cache && now - cache.at < 10 * 60000) return cache.data;
  const tokenOk = Boolean(token());
  const items: Item[] = parseKaggleLines(monitorLines);
  let studiosAt: string | null = null;
  if (tokenOk) {
    const runs = await latestRun(f, "sham-trainer-status.yml", "&status=success");
    if (runs[0]) {
      studiosAt = runs[0].at;
      items.push(...parseStudioLog(await jobLog(f, runs[0].id)));
    }
    const judged = await Promise.all(GITHUB_TRAINERS.map(async (t) => ({ t, v: judgeWorkflow(await latestRun(f, t.file), t.cadenceH, now) })));
    for (const { t, v } of judged) items.push({ platform: t.platform, model: t.model, name: t.name, ...(t.off ? { health: "stopped" as Health, note: t.off, at: v.at } : v) });
  }
  const data = summarise(items, new Date(now).toISOString(), tokenOk, { kaggle: monitorLines.length ? monitorAt : null, studios: studiosAt });
  cache = { at: now, data };
  return data;
}
export function resetCensusCache() { cache = null; }
