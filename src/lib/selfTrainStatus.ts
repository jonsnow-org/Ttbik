// What each model's OWN self-training core reports (owner panel, t126u). The cores (ai-system/modelscope-coder/nova_self_train.py, ai-system/modelscope-sham/sham_pro_self_train.py) write
// `status.json` (status_summary) beside their state; the host that runs a round publishes it to that model's own state branch. This file only READS it, per model, never across models:
//   Nova      → branch nova-self-train-state, status.json
//   Sham Pro  → branch sham-pro-self-train-state, status.json
// No round has to exist: a missing file is the honest answer "not wired / no round yet" and the panel says so, it does not invent numbers.
const REPO = "jonsnow-org/Ttbik";
type F = typeof fetch;

export type RoundRow = { at: number | null; source: string | null; decision: string | null; reason: string; promoted: boolean; mean_diff: number | null; se: number | null; verdict: string | null; guards_ok: boolean | null; novelty: string | null; serving_published: boolean | null };
export type SelfTrain = {
  model: string; lineage: string; version: number; generated_at: number | null; rounds: number; promoted: number; rolled_back: number; no_change: number;
  last_round: RoundRow | null; last_promotion_at: number | null; history: RoundRow[]; in_flight: boolean; reading_pending: number; donors_done: number; donors_queued: number;
};
export type SelfTrainView = { model: "nova" | "sham_pro"; available: boolean; why: string; status: SelfTrain | null };

export const SELF_TRAIN_BRANCH: Record<"nova" | "sham_pro", string> = { nova: "nova-self-train-state", sham_pro: "sham-pro-self-train-state" };
const token = () => (process.env.PANEL_GITHUB_TOKEN || process.env.CODER_GITHUB_TOKEN || "").trim();

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const row = (r: any): RoundRow => ({ at: num(r?.at), source: r?.source ? String(r.source).slice(0, 80) : null, decision: r?.decision ? String(r.decision) : null, reason: String(r?.reason || "").slice(0, 240), promoted: Boolean(r?.promoted),
  mean_diff: num(r?.mean_diff), se: num(r?.se), verdict: r?.verdict ? String(r.verdict) : null, guards_ok: typeof r?.guards_ok === "boolean" ? r.guards_ok : null, novelty: r?.novelty ? String(r.novelty) : null, serving_published: typeof r?.serving_published === "boolean" ? r.serving_published : null });

/** Accepts only a status of THIS model; anything else (another model's file, junk) is refused. */
export function parseStatus(model: "nova" | "sham_pro", j: any): SelfTrain | null {
  if (!j || typeof j !== "object" || j.model !== model) return null;
  return {
    model: String(j.model), lineage: String(j.lineage || ""), version: num(j.version) ?? 0, generated_at: num(j.generated_at), rounds: num(j.rounds) ?? 0, promoted: num(j.promoted) ?? 0, rolled_back: num(j.rolled_back) ?? 0, no_change: num(j.no_change) ?? 0,
    last_round: j.last_round ? row(j.last_round) : null, last_promotion_at: num(j.last_promotion_at), history: (Array.isArray(j.history) ? j.history : []).slice(-20).map(row),
    in_flight: Boolean(j.in_flight), reading_pending: num(j.reading_pending) ?? 0, donors_done: num(j.donors_done) ?? 0, donors_queued: num(j.donors_queued) ?? 0,
  };
}

export async function selfTrainStatus(model: "nova" | "sham_pro", f: F = fetch): Promise<SelfTrainView> {
  const branch = SELF_TRAIN_BRANCH[model];
  // The repository is public: the raw file needs no token (the panel's token expires, 2026-12-08). The token API stays as the second try.
  let r = await f(`https://raw.githubusercontent.com/${REPO}/${encodeURIComponent(branch)}/status.json`, { headers: { "User-Agent": "coder-panel" }, signal: AbortSignal.timeout(12000), cache: "no-store" }).catch(() => null);
  if ((!r || (!r.ok && r.status !== 404)) && token()) {
    r = await f(`https://api.github.com/repos/${REPO}/contents/status.json?ref=${encodeURIComponent(branch)}`, {
      headers: { Accept: "application/vnd.github.raw+json", "User-Agent": "coder-panel", Authorization: `Bearer ${token()}` }, signal: AbortSignal.timeout(12000), cache: "no-store",
    }).catch(() => null);
  }
  if (!r) return { model, available: false, why: "GitHub did not answer", status: null };
  if (r.status === 404) return { model, available: false, why: `no round has been published yet (branch ${branch} has no status.json)`, status: null };
  if (!r.ok) return { model, available: false, why: `GitHub answered ${r.status}`, status: null };
  const st = parseStatus(model, await r.json().catch(() => null));
  return st ? { model, available: true, why: "", status: st } : { model, available: false, why: "status.json is not this model's", status: null };
}

export async function selfTrainBoth(f: F = fetch): Promise<{ nova: SelfTrainView; sham_pro: SelfTrainView }> {
  const [nova, sham_pro] = await Promise.all([selfTrainStatus("nova", f), selfTrainStatus("sham_pro", f)]);
  return { nova, sham_pro };
}
