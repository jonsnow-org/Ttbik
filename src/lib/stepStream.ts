/**
 * The steps of a task, shown THROUGH the live stream instead of a separate progress card (owner 2026-12-07: «no card; the steps appear through the stream the way the natural reply
 * does, and the steps update»). One tiny list per run: a step starts (▫️), then ends (✅ / ❌). The caller puts `renderSteps(...)` into the same live draft / streamed message the
 * model's words use; when the model's own text starts it replaces the list, and the final answer is an ordinary message. Nothing here talks to Telegram.
 */
export type StepItem = { label: string; ok?: boolean };
export type StepLog = StepItem[];
const MAX_SHOWN = 6;

/** A step label without its leading emoji / marks, one line, short. */
export const cleanStepLabel = (label: string): string => String(label || "").replace(/^[^\p{L}\p{N}]+/u, "").replace(/\s+/g, " ").trim().slice(0, 90);

export function stepStart(log: StepLog, label: string): StepLog {
  const l = cleanStepLabel(label);
  if (l) log.push({ label: l });
  return log;
}

/** The running step ended: ok / failed (the tool's own result decides). */
export function stepEnd(log: StepLog, ok: boolean): StepLog {
  for (let i = log.length - 1; i >= 0; i--) if (log[i].ok === undefined) { log[i].ok = ok; break; }
  return log;
}

export function renderSteps(log: StepLog): string {
  return log.slice(-MAX_SHOWN).map((s) => `${s.ok === undefined ? "▫️" : s.ok ? "✅" : "❌"} ${s.label}`).join("\n");
}
