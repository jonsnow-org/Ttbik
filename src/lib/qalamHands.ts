// Qalam's hand on the site. Qalam's own server decides (qalam/serve/server.py) and hands back a call it wants run in the USER's places; this file runs it with that
// user's permissions, in Qalam's own workspace, and sends the result back to go on from. It writes no prompt and imports no other model's loop.
import { qalamChat, type QalamAnswer } from "@/lib/qalamHost";
import { qalamToSite } from "@/lib/mediaEdit";
import { cleanHandoff, handoffChatText, type Handoff } from "@/lib/computerHandoff";

/** The site always offers the tools; Qalam's own host opens them only for weights that passed its agent exam (qalam/serve/server.py). QALAM_TOOLS=0 turns the offer off. */
export const qalamToolsOn = (): boolean => process.env.QALAM_TOOLS !== "0";

/** The same names the server knows (EXTERNAL_TOOLS). */
export const QALAM_EXTERNAL_TOOLS = ["computer_run", "computer_read", "computer_write", "computer_edit", "computer_search", "browser", "github_list_files", "github_read_file", "computer_handoff", "memory_save", "ask_user", "image_edit", "av_edit",
  "connector_api", "mcp_list_tools", "mcp_call"] as const;

export async function qalamWithHands(
  text: string,
  o: { history?: { q: string; a: string }[]; user?: string; owner?: boolean; resume?: { stream: number[]; result: string; ok: boolean } },
  deps: { needsOk?: (name: string, args: Record<string, unknown>) => boolean; chat?: typeof qalamChat; exec: (name: string, args: Record<string, unknown>) => Promise<string>; onTool?: (name: string) => void },
): Promise<QalamAnswer & { handoff?: Handoff; confirm?: { name: string; args: Record<string, unknown> } }> {
  const chat = deps.chat || qalamChat;
  const tools = [...QALAM_EXTERNAL_TOOLS];
  const made = new Map<string, string>();      // the files it wrote on its own host, over all the legs of this task
  const ask: typeof chat = async (...a) => {
    const got = await chat(...a);
    if (got.ok) for (const f of got.files || []) made.set(f.name, f.b64);
    return got;
  };
  const done = <T extends object>(x: T) => (made.size ? { ...x, files: [...made].map(([name, b64]) => ({ name, b64 })) } : x);
  let r = await ask(text, { history: o.history, tools, user: o.user, ...(o.owner ? { owner: true } : {}), ...(o.resume ? { resume: o.resume } : {}) }, globalThis.fetch); // resume: after the user's tap
  const failed = new Set<string>(); // a call that failed is not run again
  for (let i = 0; i < 16 && r.ok && r.call && r.stream; i++) {
    const { name, args } = r.call;
    if (!(tools as string[]).includes(name)) break;
    if (name === "ask_user") return done({ ...r, call: undefined, reply: String(args.question || "") });
    const same = `${name} ${JSON.stringify(args)}`;
    if (failed.has(same)) {
      r = await ask(text, { tools, user: o.user, resume: { stream: r.stream, result: "error: this exact call already failed; take another way", ok: false } }, globalThis.fetch);
      continue;
    }
    const site = qalamToSite(name, args);
    if (deps.needsOk?.(site.name, site.args)) return done({ ...r, call: undefined, reply: "", confirm: site }); // a write outside the chat waits for the user's tap
    deps.onTool?.(name);
    let ok = true;
    let run: Promise<string> | null = null;
    if (name === "computer_handoff") {
      // Qalam hands its screen to the user (sign-in, code, captcha): the page is opened on ITS OWN desktop first, then the answer ends and waits for them.
      const h = cleanHandoff(args);
      const opened = h?.url ? await deps.exec("desktop", { action: "start" }).then(() => deps.exec("browser", { action: "open", url: h.url })).catch((e) => `error: ${String(e)}`) : "";
      if (h && !/^\s*error/i.test(opened)) return done({ ...r, call: undefined, reply: handoffChatText(h, "قلم"), handoff: h });
      run = Promise.resolve(h ? opened : "error: give kind and a short reason (what the user should do on the screen)");
    }
    const result = await (run ?? Promise.resolve().then(() => { const c = qalamToSite(name, args); return deps.exec(c.name, c.args); })).then(
      (out) => { ok = !/^\s*error/i.test(out); return out; },
      (e) => { ok = false; return `error: ${String((e as Error)?.message || e).slice(0, 200)}`; },
    );
    if (!ok) failed.add(same);
    r = await ask(text, { tools, user: o.user, resume: { stream: r.stream, result: result.slice(0, 4000), ok } }, globalThis.fetch);
  }
  return done(r.ok && r.call ? { ...r, call: undefined, reply: r.reply || "(لم يكمل قلم المهمة ضمن حد الخطوات)" } : r);
}
