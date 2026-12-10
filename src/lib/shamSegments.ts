// Sham's own copy of Nova's long-task segments (coderSegments.ts, owner's order 2026-10-21: a task never ends because it is long). Nova is retired; its technique lives here.
// Sham's loop shows the body the END of the transcript (shamToolConversation bounds it by characters). On a long task the start fell out of that window, and with it the
// owner's request itself: the body then went on from the last tool result without knowing what it was asked (or repeated reads it had already done).
// Here, when the window has to drop earlier turns, it starts with a checkpoint written by the ENGINE from what really happened (no model call: a summary call costs
// minutes on the Oracle CPU): the original request pinned (GOAL), the calls already made (DONE, "do not repeat"), the facts their results carried (FINDINGS) and
// the body's own last conclusions. The newest turns follow unchanged. Nothing is stored: the run's own messages already persist across legs.
import type { ShamMessage, ShamToolCall } from "@/lib/shamTypes";

/** The task's request: the newest user turn that the person wrote (engine notes start with "[" : [harness], [تصحيح من المحرك], [مهمة وكيل] keeps its text). */
export function shamTaskGoal(messages: ShamMessage[]): string {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i];
    if (m.role !== "user") continue;
    const c = String(m.content || "").trim();
    if (!c) continue;
    if (/^\[(?:harness|تصحيح من المحرك|من سجلّك)/.test(c)) continue;
    return c;
  }
  return "";
}

/** One line for a call: its name and the argument that says what it looked at (query, url, repo:path, command). */
export function shamCallLine(name: string, argsJson: string): string {
  let a: Record<string, unknown> = {};
  try { a = JSON.parse(argsJson || "{}") || {}; } catch { /* keep empty */ }
  const what = a.query ?? a.question ?? a.url ?? (a.repo ? `${a.repo}${a.path ? `:${a.path}` : ""}` : undefined) ?? a.command ?? a.path ?? a.text ?? a.title;
  return `${name}${what !== undefined ? `: ${String(what).replace(/\s+/g, " ").slice(0, 140)}` : ""}`;
}

function excerpt(name: string, content: string): string {
  const t = String(content || "").replace(/\r/g, "").trim();
  if (!t || /^error|^DENIED|^NOT PERMITTED|^\[تصحيح من المحرك\]/i.test(t)) return "";
  const n = /^(web_fetch|fetch_page|deep_research)$/.test(name) ? 500 : /^(web_search|github_search_code|github_search_repos)$/.test(name) ? 350 : /^(computer_run|computer_job|sandbox_exec)$/.test(name) ? 350 : /read_file|computer_read/.test(name) ? 260 : 180;
  return t.slice(0, n).replace(/\n{2,}/g, "\n");
}

/** The checkpoint for turns that no longer fit the window: GOAL / DONE / FINDINGS / CONCLUSIONS, bounded by `maxChars` (newest findings kept first). */
export function shamCheckpoint(goal: string, dropped: ShamMessage[], maxChars: number): string {
  const byId = new Map<string, { name: string; line: string }>();
  const done: string[] = [];
  for (const m of dropped) for (const c of ((m as { tool_calls?: ShamToolCall[] }).tool_calls || [])) {
    if (!c?.function?.name) continue;
    const line = shamCallLine(c.function.name, c.function.arguments);
    done.push(line);
    if (c.id) byId.set(c.id, { name: c.function.name, line });
  }
  const finds: string[] = [];
  for (const m of dropped) {
    if (m.role !== "tool") continue;
    const meta = byId.get(String((m as { tool_call_id?: string }).tool_call_id || ""));
    const name = meta?.name || String((m as { name?: string }).name || "tool");
    const ex = excerpt(name, String(m.content || ""));
    if (ex && !/^(memory_save|memory_search|conversation_search|ask_user)$/.test(name)) finds.push(`• ${meta?.line || name}\n  ${ex.replace(/\n/g, "\n  ")}`);
  }
  const mine = dropped.filter((m) => m.role === "assistant" && String(m.content || "").trim().length > 60).slice(-2).map((m) => String(m.content).trim().slice(0, 400));
  const goalPart = `[نقطة حفظ من المحرك: بداية هذه المهمة الطويلة لم تعد تتسع، وهذا ملخّصها الحقيقي]\nالمهمة الأصلية (مثبّتة):\n${goal.slice(0, 1500) || "(انظر الطلب أدناه)"}`;
  const donePart = done.length ? `ما نُفِّذ قبل ذلك (${done.length} نداء؛ لا تكرّرها، ابنِ على نتائجها):\n${done.slice(-20).map((d) => `- ${d}`).join("\n")}` : "";
  const minePart = mine.length ? `استنتاجاتك السابقة:\n${mine.join("\n---\n")}` : "";
  const fixed = [goalPart, donePart, minePart].filter(Boolean).join("\n\n");
  let budget = Math.max(0, maxChars - fixed.length - 40);
  const kept: string[] = [];
  for (const f of finds.reverse()) { if (f.length > budget) continue; budget -= f.length + 1; kept.push(f); }
  const findPart = kept.length ? `ما وجدته النداءات (الأحدث أولًا):\n${kept.join("\n")}` : "";
  return [goalPart, donePart, findPart, minePart].filter(Boolean).join("\n\n").slice(0, Math.max(200, maxChars));
}
