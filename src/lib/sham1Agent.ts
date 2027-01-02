// The hand of Sham 1's agent. Every decision is made by the model's own code (ai-system/colab/sham_small/sham_one_agent.py, served as `sham1_agent`):
// this file only runs the tool it asks for, with the user's own permissions, and sends the result back. It imports no other model's loop or prompts.
import { cleanHandoff, handoffChatText, type Handoff } from "@/lib/computerHandoff";
import type { ShamMessage as CoderMessage, ShamToolCall as CoderToolCall } from "@/lib/shamTypes";

export type Sham1Move =
  | { type: "call"; name: string; arguments: Record<string, unknown> }
  | { type: "did"; name: string; arguments: Record<string, unknown>; result: string; file?: { name: string; b64: string } } // the model's host did it itself (its own sub-agents, a file from its own computer)
  | { type: "final"; text: string }
  | { type: "media"; file: { name: string; b64: string }; text?: string } // what it made itself (a picture, a sound, a clip) is the answer
  | { type: "handoff"; arguments: Record<string, unknown>; result: { ok?: boolean; error?: string } } // its screen is the user's now
  | { type: "stuck" | "error" | "notice" | "busy" | "loading"; text: string };
export type Sham1Step = { name: string; arguments: Record<string, unknown>; result: string };
export type Sham1Result =
  | { kind: "text"; text: string; used: string[]; steps: number }
  | { kind: "ask"; question: string; used: string[]; steps: number }
  | { kind: "more"; messages: CoderMessage[]; used: string[]; steps: number }
  | { kind: "stopped"; used: string[]; steps: number }
  | { kind: "confirm"; call: CoderToolCall; used: string[]; steps: number; messages: CoderMessage[] }; // a write outside the chat: the user is asked first; `messages` = where to go on from

export const SHAM1_STUCK_LINE = "لم أستطع إتمام هذا الطلب بالأدوات الآن. أعد إرساله بعد قليل، أو اذكر تفاصيل أكثر.";
const RESULT_MAX = 1500; // the training examples cut a result too (build_tool_example, max_result_tokens)

/** The steps done so far, in the shared runner's saved form, so a task cut off by a restart goes on from where it was. */
export const stepsToMessages = (steps: Sham1Step[]): CoderMessage[] =>
  steps.flatMap((s, i) => [
    { role: "assistant", content: "", tool_calls: [{ id: `s1_${i}`, type: "function", function: { name: s.name, arguments: JSON.stringify(s.arguments) } }] },
    { role: "tool", tool_call_id: `s1_${i}`, content: s.result },
  ]) as CoderMessage[];

export function messagesToSteps(messages: CoderMessage[]): Sham1Step[] {
  const all = messages as { role?: string; content?: unknown; tool_call_id?: string; tool_calls?: CoderToolCall[] }[];
  const results = new Map(all.filter((m) => m.role === "tool").map((m) => [m.tool_call_id, String(m.content ?? "")]));
  return all.flatMap((m) => m.tool_calls || []).map((c) => {
    let args: Record<string, unknown> = {};
    try { args = JSON.parse(c.function.arguments || "{}"); } catch { /* kept empty */ }
    return { name: c.function.name, arguments: args, result: results.get(c.id) ?? "" };
  });
}

export async function sham1AgentRun(opts: {
  text: string;
  budgetMs: number;
  offered: string[];
  session?: string;
  onHandoff?: (h: Handoff) => void;
  move: (body: { user: string; steps: Sham1Step[]; offered: string[]; session?: string }, timeoutMs: number) => Promise<Sham1Move | null>;
  exec: (call: CoderToolCall) => Promise<string>;
  resume?: CoderMessage[];
  continuable?: boolean;
  sendFile?: (name: string, bytes: Buffer) => Promise<void>;
  needsOk?: (call: CoderToolCall) => boolean;
  takeNotes?: () => Promise<string[]>;
  shouldStop?: () => Promise<boolean>;
  onStep?: (e: { type: "think" } | { type: "tool_start"; name: string; args: string } | { type: "tool_end"; name: string; ok: boolean }) => void;
  now?: () => number;
}): Promise<Sham1Result> {
  const now = opts.now || Date.now;
  const t0 = now();
  const steps = messagesToSteps(opts.resume || []);
  const used = () => steps.map((s) => s.name);
  let user = opts.text;
  for (;;) {
    if (await opts.shouldStop?.().catch(() => false)) return { kind: "stopped", used: used(), steps: steps.length };
    const late = (await opts.takeNotes?.().catch(() => [])) || [];
    if (late.length) user = `${user}\n${late.join("\n")}`; // what the user added while it worked is part of the request
    const left = opts.budgetMs - (now() - t0);
    if (left < 20000) {
      if (opts.continuable && steps.length) return { kind: "more", messages: stepsToMessages(steps), used: used(), steps: steps.length };
      return { kind: "text", text: SHAM1_STUCK_LINE, used: used(), steps: steps.length };
    }
    opts.onStep?.({ type: "think" });
    const move = await opts.move({ user, steps, offered: opts.offered, session: opts.session }, Math.min(left, 200000));
    if (move?.type === "did" && steps.length < 24) {
      if (move.file) {
        const sent = opts.sendFile ? await opts.sendFile(move.file.name, Buffer.from(move.file.b64, "base64")).then(() => true, () => false) : false;
        if (!sent) move.result = "error: the file could not be delivered to this chat";
      }
      steps.push({ name: move.name, arguments: move.arguments, result: String(move.result).slice(0, RESULT_MAX) });
      continue;
    }
    if (move?.type === "handoff" && steps.length < 24) {
      const h = move.result?.ok === false ? null : cleanHandoff(move.arguments);
      if (h) {
        opts.onHandoff?.(h);
        return { kind: "ask", question: handoffChatText(h, "شام"), used: [...used(), "computer_handoff"], steps: steps.length + 1 };
      }
      steps.push({ name: "computer_handoff", arguments: move.arguments, result: `error: ${String(move.result?.error || "the screen could not be handed over").slice(0, 200)}` });
      continue;
    }
    if (move?.type === "media") {
      const sent = opts.sendFile ? await opts.sendFile(move.file.name, Buffer.from(move.file.b64, "base64")).then(() => true, () => false) : false;
      return { kind: "text", text: sent ? String(move.text || "").trim() || "هذا ما صنعته." : SHAM1_STUCK_LINE, used: used(), steps: steps.length };
    }
    if (!move || move.type !== "call") {
      // what it really did is shown: its own words, or what it wrote that could not be run
      const tried = move?.type === "stuck" && move.text?.trim() ? `${SHAM1_STUCK_LINE}\n(ما حدث: ${move.text.trim().slice(0, 300)})` : "";
      const text = move?.type === "final" ? move.text.trim() : tried;
      return { kind: "text", text: text || SHAM1_STUCK_LINE, used: used(), steps: steps.length };
    }
    if (move.name === "ask_user") return { kind: "ask", question: String(move.arguments.question || "").trim() || SHAM1_STUCK_LINE, used: used(), steps: steps.length };
    const call = { id: `s1_${steps.length}`, type: "function", function: { name: move.name, arguments: JSON.stringify(move.arguments) } } as CoderToolCall;
    if (opts.needsOk?.(call)) return { kind: "confirm", call, used: used(), steps: steps.length, messages: stepsToMessages(steps) };
    opts.onStep?.({ type: "tool_start", name: move.name, args: call.function.arguments });
    const result = await opts.exec(call).catch((e) => `error: ${String((e as Error)?.message || e).slice(0, 200)}`);
    opts.onStep?.({ type: "tool_end", name: move.name, ok: !/^\s*error/i.test(result) });
    steps.push({ name: move.name, arguments: move.arguments, result: result.slice(0, RESULT_MAX) });
  }
}
