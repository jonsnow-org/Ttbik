// Qalam's hand on the site. Qalam's own server decides (qalam/serve/server.py) and hands back a call it wants run in the USER's places; this file runs it with that
// user's permissions, in Qalam's own workspace, and sends the result back to go on from. It writes no prompt and imports no other model's loop.
import { qalamChat, type QalamAnswer } from "@/lib/qalamHost";

/** Off until Qalam passes its exam: its answers are not sensible yet (QALAM_TOOLS=1 turns it on). */
export const qalamToolsOn = (): boolean => process.env.QALAM_TOOLS === "1";

/** The same names the server knows (EXTERNAL_TOOLS). */
export const QALAM_EXTERNAL_TOOLS = ["computer_run", "computer_read", "computer_write", "computer_edit", "computer_search", "browser", "github_list_files", "github_read_file", "memory_save", "ask_user"] as const;

export async function qalamWithHands(
  text: string,
  o: { history?: { q: string; a: string }[] },
  deps: { chat?: typeof qalamChat; exec: (name: string, args: Record<string, unknown>) => Promise<string>; onTool?: (name: string) => void },
): Promise<QalamAnswer> {
  const chat = deps.chat || qalamChat;
  const tools = [...QALAM_EXTERNAL_TOOLS];
  let r = await chat(text, { history: o.history, tools }, globalThis.fetch);
  for (let i = 0; i < 8 && r.ok && r.call && r.stream; i++) {
    const { name, args } = r.call;
    if (!(tools as string[]).includes(name)) break;
    if (name === "ask_user") return { ...r, call: undefined, reply: String(args.question || "") };
    deps.onTool?.(name);
    let ok = true;
    const result = await deps.exec(name, args).then(
      (out) => { ok = !/^\s*error/i.test(out); return out; },
      (e) => { ok = false; return `error: ${String((e as Error)?.message || e).slice(0, 200)}`; },
    );
    r = await chat(text, { tools, resume: { stream: r.stream, result: result.slice(0, 4000), ok } }, globalThis.fetch);
  }
  return r.ok && r.call ? { ...r, call: undefined, reply: r.reply || "(لم يكمل قلم المهمة ضمن حد الخطوات)" } : r;
}
