// Sham's OWN tool bridge: Sham is shown the tools it can use (GitHub, its own embedded computer / terminal, web, memory, schedules, sub-agents, connectors...) and runs them through its own modules (shamExec.ts, shamAgent.ts). Nothing here goes through Nova's engine.
// Sham has no OpenAI-style tool calling and its vocabulary is fixed (a live model), so the bridge is plain text in both directions:
//   - Sham's own loop shows Sham the tools that are LOADED in the conversation (a short list, never all of them at once) and the call format;
//   - Sham writes a call as text:  <tool_call>{"name": "...", "arguments": {...}}</tool_call>  (also accepted: a ```json fence, a bare JSON object whose "name" is a loaded tool,
//     or the Qwen XML form <function=name><parameter=k>v</parameter></function> that other donors write: shamXmlToolCalls.ts);
//   - Sham's own loop runs it (its own permissions, sandbox and stall guard, no Nova code) and shows Sham the result next turn.
// Nothing is decided here by rule: if Sham writes no call, its words are the answer. Off until SHAM_TOOLS=on or SHAM_LIMITS=open (an untrained Sham should not be
// shown a format it cannot follow); SHAM_TOOLS=off always wins. The training side is ai-system/colab/sham_small/sham_tools_data.py (same text format).
import type { ShamMessage as CoderMessage, ShamTool as CoderTool, ShamToolCall as CoderToolCall } from "@/lib/shamTypes";
import { shamVariant } from "@/lib/shamStudio";
import { shamClockLine } from "@/lib/shamPrompt";
import { rescueShamXmlToolCalls } from "@/lib/shamXmlToolCalls";
import { shamCheckpoint, shamTaskGoal } from "@/lib/shamSegments";

export function shamToolsEnabled(): boolean {
  const t = (process.env.SHAM_TOOLS || "").trim().toLowerCase();
  if (t === "off" || t === "0") return false;
  if (shamVariant.getStore() === "v2") return true;             // the new body is made for tools: on whenever it is the model in use. The old body: SHAM_TOOLS=on (its untrained format following would otherwise hide the research sources the engine hands it)
  return t === "on" || t === "1" || (process.env.SHAM_LIMITS || "").trim().toLowerCase() === "open";
}

const FORMAT_BASE = 'لاستعمال أداة اكتب سطراً واحداً بهذا الشكل ثم انتظر النتيجة: <tool_call>{"name": "اسم_الأداة", "arguments": {...}}</tool_call>. إن لم تحتج أداة فأجب مباشرة.';
const FORMAT_ASK = " إن كانت معلومة ناقصة عند المستخدم (أي مستودع؟ أي فرع؟ أي ملف؟ أو أي خادم MCP؟) فاسأله بـ ask_user ولا تخمّن. إذا طلب المستخدم عملاً على GitHub أو Vercel أو خدمة مرتبطة، فاستعمل الأداة الفعلية ولا تكتفِ بإجابة عامة عن القدرة. استخدم connector_api لقراءة خدمات الحساب المرتبط، وmcp_list_tools لمعرفة أدوات خادم MCP، ولا تخمّن المعرّفات أو أسماء الأدوات. طلبات الكتابة عبر الموصلات أو MCP تتطلب تأكيد المستخدم؛ لا تعرضها كأنها نُفذت قبل ظهور نتيجة تنفيذ مؤكدة.";
// The owner asked Sham Pro to develop ITSELF and it listed skills nothing stored (live chat 2026-11-26): a skill is a row, and only a tool result says so
const FORMAT_SELF = " إذا طلب المستخدم أن تطوّر نفسك أو تضيف لنفسك مهارة: لا تكتفِ بوصفها. خزّنها فعلاً بـ skill_save (name, title, when, steps بأسماء الأدوات الحقيقية) ثم قل ما خُزِّن بالاسم. مهارة لم تُرجِع لها skill_save «حُفظت» لم تُضَف، ولا تدّعِ مهارة أو إصلاحاً غير مذكور في قائمة مهاراتك أو في نتيجة أداة. ولتحليل نفسك استخدم self_review (أرقام حقيقية) بدل التخمين.";
const FORMAT_CODE = " وإذا كتبت كوداً أو عدّلت مشروعاً فاعمل في حاسوبك الدائم: اكتب الملف بـ computer_write أو computer_edit، ثم شغّله فعلياً بـ computer_run. للأوامر التي تتجاوز 90 ثانية استخدم computer_job وانتظر نتيجته. لا تستخدم مساحة sandbox المؤقتة للعمل العادي.";

/** Sham 1 as an agent stays off until it passes its exam (task-suite-live with sham1_agent=1); the owner or the supervisor turns it on with SHAM1_AGENT=1. */
export const sham1AgentOn = (): boolean => process.env.SHAM1_AGENT === "1";

/** The tools offered to Sham 1: a small set, like the lists its tool training shows (it chooses among a handful, not seventy). */
export const SHAM1_CORE_TOOLS: ReadonlySet<string> = new Set(["web_search", "fetch_page", "computer_run", "computer_read", "computer_write", "computer_edit", "github_list_files", "github_read_file", "memory_save", "ask_user", "skill_list", "skill_save", "self_review", "delegate", "computer_handoff", "view_image", "browser", "image_edit", "av_edit", "generate_media", "connector_api", "mcp_list_tools", "mcp_call", "send_file"]);

/** Sham 1's window is small: names only and one format line, the SAME text its tool training shows (sham_tools_data.compact_tool_block). */
export function shamCompactToolBlock(names: string[]): string {
  return `الأدوات المتاحة لك:\n${names.map((n) => `- ${n}()`).join("\n")}\nللأداة اكتب: <tool_call>{"name": "...", "arguments": {...}}</tool_call>`;
}

/** The loaded tools as short lines: name(arg, optional?) — the first words of what it does. */
/** Which tool fits which request (measured on the new body: it read a GitHub file with the VM tool, did not save a memory, and opened a PR instead of pushing). Shown only for tools that are loaded. */
const EXAMPLES: [string, string][] = [
  ["github_repo_scan", "بدء تحليل مستودع GitHub ← github_repo_scan(repo)"],
  ["github_read_files", "قراءة ملفات المشروع الأساسية معاً ← github_read_files(repo, paths)"],
  ["github_ci", "التحقق من نتائج البناء والاختبارات ← github_ci(repo, ref)"],
  ["github_prs", "فحص طلبات الدمج ← github_prs(repo, state)"],
  ["connector_api", "قراءة نشر Vercel المرتبط ← connector_api(service, GET, path)"],
  ["mcp_list_tools", "معرفة الأدوات الفعلية لخادم MCP ← mcp_list_tools(server)"],
  ["mcp_call", "استدعاء أداة MCP بعد التأكيد ← mcp_call(server, tool, arguments)"],
  ["github_read_file", "قراءة ملف من مستودع GitHub ← github_read_file(repo, path)"],
  ["memory_save", "«تذكّر أن…» ← memory_save(text)"],
  ["computer_publish", "نشر التعديلات من الحاسوب الدائم إلى GitHub بعد تأكيد المستخدم ← computer_publish(repo, branch, message)"],
  ["web_search", "معلومة حديثة ← web_search(query)"],
  ["computer_write", "كتابة ملف في الحاسوب الدائم ← computer_write ثم computer_run لتشغيله"],
  ["desktop", "تشغيل سطح المكتب الرسومي والنقر والكتابة عليه ← desktop(action, x, y)"],
  ["make_media", "صورة أو صوت أو فيديو ← make_media(kind, prompt)"],
  ["delegate", "عدة تحقيقات مستقلة (قراءة/بحث/CI/تشغيل اختبارات) تتم معاً ← delegate(tasks=[{helper, arg}])، مثل ci_doctor أو runner"],
  ["github_ci", "لماذا فشل الاختبار ← github_ci(repo)"],
];

export function shamToolBlock(tools: CoderTool[], maxChars = 2600): string {
  if (shamVariant.getStore() === "v1") return shamCompactToolBlock(tools.map((t) => t.function.name));
  // EVERY tool is listed (2026-10-28: with connectors on, the old cut at 2400 characters silently dropped make_media and ask_user, which the model was then never shown):
  // when the full lines are too long, the descriptions get shorter, never the list.
  const line = (t: CoderTool, d: number) => {
    const f = t.function;
    const props = ((f.parameters as { properties?: Record<string, unknown> })?.properties || {}) as Record<string, unknown>;
    const req = new Set(((f.parameters as { required?: string[] })?.required || []) as string[]);
    const args = Object.keys(props).map((k) => (req.has(k) ? k : `${k}?`)).join(", ");
    const desc = d > 0 ? ` — ${String(f.description || "").split(/[.\n]/)[0].slice(0, d)}` : "";
    return `- ${f.name}(${args})${desc}`;
  };
  let lines: string[] = [];
  for (const d of [70, 48, 32, 18, 0]) {
    lines = tools.map((t) => line(t, d));
    if (lines.join("\n").length <= maxChars) break;
  }
  const has = new Set(tools.map((t) => t.function.name));
  const ex = EXAMPLES.filter(([n]) => has.has(n)).map(([, text]) => text);
  // the new body (room for ~1200 prompt tokens) also gets the two details its real CPU run got wrong; the old 384-token body has no spare room
  if (shamVariant.getStore() === "v2") {
    const i = ex.findIndex((t) => t.includes("github_read_file")), j = ex.findIndex((t) => t.includes("computer_write"));
    if (i >= 0) ex[i] += ' (repo="owner/name")';
    if (j >= 0) ex[j] += "؛ الاختبارات: python3 -m unittest -v f (اسم الوحدة بلا .py)";
  }
  return `الأدوات المتاحة لك:\n${lines.join("\n")}\n${FORMAT_BASE}${has.has("skill_save") ? FORMAT_SELF : ""}${has.has("ask_user") ? FORMAT_ASK : ""}${has.has("computer_run") && has.has("computer_write") ? FORMAT_CODE : ""}${ex.length ? `\nأمثلة على اختيار الأداة: ${ex.join("؛ ")}.` : ""}`;
}

/** Harmless spelling of an argument the model gets "almost" right is fixed here instead of failing the call: a GitHub URL / `.git` / trailing slash in `repo`. */
export function normaliseShamArgs(a: unknown): unknown {
  if (!a || typeof a !== "object" || Array.isArray(a)) return a;
  const o = { ...(a as Record<string, unknown>) };
  // `python3 -m unittest -v stack.py` runs nothing (unittest wants the module name): the real CPU run showed the model writing it that way every time
  if (typeof o.command === "string") o.command = o.command.replace(/(-m\s+unittest(?:\s+-[\w-]+)*\s+)((?:[\w-]+\/)*[\w-]+)\.py\b/g, (_m, pre: string, mod: string) => pre + mod.replace(/\//g, "."));
  if (typeof o.repo === "string") o.repo = o.repo.trim().replace(/^(?:https?:\/\/)?(?:www\.)?github\.com\//i, "").replace(/\.git$/i, "").replace(/\/+$/, "").split("/").slice(0, 2).join("/");
  // the owner and the repo name split across `repo` and `path` ("octocat" + "Hello-World/README.md") are put back together
  if (typeof o.repo === "string" && /^[\w.-]+$/.test(o.repo) && typeof o.path === "string" && /^[\w.-]+\/.+/.test(o.path)) {
    const i = o.path.indexOf("/");
    o.repo = `${o.repo}/${o.path.slice(0, i)}`;
    o.path = o.path.slice(i + 1);
  }
  return o;
}

/** Sham's text → a tool call, only for a tool that is really loaded. Returns the words around the call too. */
export function parseShamToolCalls(text: string, tools: CoderTool[]): { text: string; calls: CoderToolCall[] } {
  const known = new Set(tools.map((t) => t.function.name));
  const calls: CoderToolCall[] = [];
  // the body goes on to INVENT the tool's result ("نتيجة الأداة x: ...") and even further calls after a real one: everything after the first such line is its own fiction, never real
  const inv = text.search(/\n\s*نتيجة الأداة/);
  let rest = inv >= 0 ? text.slice(0, inv) : text;
  const take = (raw: string): boolean => {
    try {
      const o = JSON.parse(raw);
      const name = String(o?.name ?? o?.tool ?? "");
      if (!known.has(name)) return false;
      const rawArgs = o.arguments ?? o.args ?? o.parameters ?? {};
      // `arguments` can itself be a JSON string; normalize the decoded fields just as for structured calls.
      let args = rawArgs;
      if (typeof rawArgs === "string") { try { args = JSON.parse(rawArgs); } catch { /* validator handles malformed JSON */ } }
      const a = normaliseShamArgs(args);
      calls.push({ id: `sham_${Date.now().toString(36)}_${calls.length}`, type: "function", function: { name, arguments: typeof a === "string" ? a : JSON.stringify(a) } });
      return true;
    } catch { return false; }
  };
  // the XML form some donors write (<function=name><parameter=k>v</parameter></function>), also cut mid-closer: rescued for loaded tools only (Nova's rescue, Sham's copy)
  if (/<function=/.test(rest)) {
    const x = rescueShamXmlToolCalls(rest);
    const mine = x.calls.filter((c) => known.has(c.function.name));
    if (mine.length) {
      for (const c of mine) {
        let a: unknown = {};
        try { a = normaliseShamArgs(JSON.parse(c.function.arguments || "{}")); } catch { /* the validator reports it */ }
        calls.push({ id: `sham_${Date.now().toString(36)}_${calls.length}`, type: "function", function: { name: c.function.name, arguments: JSON.stringify(a) } });
      }
      rest = x.text;
    }
  }
  rest = rest.replace(/<tool_call>\s*([\s\S]*?)\s*<\/tool_call>/g, (m, raw) => (take(raw) ? "" : m));
  if (!calls.length) rest = rest.replace(/```(?:json)?\s*(\{[\s\S]*?\})\s*```/g, (m, raw) => (take(raw) ? "" : m));
  // the body often echoes its own speaker label in front of a bare call ("شام: {"name": ...}"): the label is not part of the call
  if (!calls.length) { const bare = rest.replace(/^\s*(?:شام|sham)\s*[:：]\s*/i, ""); if (/^\s*\{[\s\S]*\}\s*$/.test(bare) && take(bare.trim())) rest = ""; }
  return { text: rest.trim(), calls: calls.slice(0, 4) };
}

/** Pages and search results are the longest text a step reads; `webChars` bounds them (live 2026-12-28: a 14,000-character prompt on 4 CPU cores ended past the step's time limit). */
const WEB_RESULT = /^(?:fetch_page|web_search|deep_research)$/;

/** The conversation as Sham reads it, with the tool block first and earlier calls / results as plain lines. Bounded by `maxChars` (the END is kept).
 *  When earlier turns do not fit, the window starts with the engine's checkpoint (shamSegments.ts: the request pinned, the calls already made, what they found). */
export function shamToolConversation(messages: CoderMessage[], tools: CoderTool[], opts: { turns: number; turnChars: number; maxChars: number; toolChars?: number; webChars?: number; goal?: string; clock?: boolean }): string {
  const all = messages.filter((x) => x.role !== "system");
  const shown = all.slice(-(opts.turns * 2 + 4));
  const lineOf = (m: CoderMessage): string => {
    const c = String((m as { content?: string }).content || "").trim();
    if (m.role === "user" && c.startsWith("[harness]")) return "";
    if (m.role === "user") return `المستخدم: ${c.slice(0, opts.turnChars)}`;
    if (m.role === "tool") return `نتيجة الأداة ${(m as { name?: string }).name || ""}:\n${c.slice(0, opts.webChars && WEB_RESULT.test((m as { name?: string }).name || "") ? opts.webChars : Math.max(opts.toolChars || 0, opts.turnChars, 1200))}`;
    if (m.role === "assistant") {
      const calls = ((m as { tool_calls?: CoderToolCall[] }).tool_calls || []).map((k) => `<tool_call>{"name": "${k.function.name}", "arguments": ${k.function.arguments || "{}"}}</tool_call>`);
      if (c || calls.length) return `شام: ${[c.slice(0, opts.turnChars), ...calls].filter(Boolean).join(" ")}`;
    }
    return "";
  };
  const lines = shown.map(lineOf);
  const head = tools.length ? shamToolBlock(tools) + "\n\n" : "";
  // the real clock rides next to the newest turn (owner screenshot 2026-12-17: «2026 تاريخ مستقبلي»); at the end, so the cached history before it never changes
  const clock = opts.clock === false ? "" : `\n${shamClockLine()}`;
  const body = lines.filter(Boolean).join("\n");
  const room = Math.max(400, opts.maxChars - head.length - clock.length - 6);
  if (body.length <= room && shown.length === all.length) return `${head}${body}${clock}\nشام:`;
  const goal = (opts.goal || shamTaskGoal(all)).trim();
  // the request is still in the window: nothing is lost, the old cut stays
  const tailOnly = body.length > room ? body.slice(-room) : body;
  if (!goal || room < 2400 || tailOnly.includes(goal.slice(0, Math.min(200, goal.length)))) return `${head}${tailOnly}${clock}\nشام:`;
  // keep whole newest turns in ~3/4 of the room, the checkpoint of everything before them in the rest
  const keepRoom = Math.floor(room * 0.75);
  let used = 0, from = shown.length;
  while (from > 0) {
    const l = lines[from - 1];
    const add = l ? l.length + 1 : 0;
    if (used + add > keepRoom && from < shown.length) break;
    used += add; from--;
  }
  const keptBody = lines.slice(from).filter(Boolean).join("\n");
  const tail = keptBody.length > keepRoom ? keptBody.slice(-keepRoom) : keptBody;
  const dropped = [...all.slice(0, all.length - shown.length), ...shown.slice(0, from)];
  const cp = shamCheckpoint(goal, dropped, room - tail.length - 2);
  return `${head}${cp}\n\n${tail}${clock}\nشام:`;
}


type Schema = { type?: string; enum?: unknown[]; pattern?: string };
const typeOk = (v: unknown, t?: string): boolean => {
  if (!t) return true;
  if (t === "string") return typeof v === "string";
  if (t === "number" || t === "integer") return typeof v === "number" && (t === "number" || Number.isInteger(v));
  if (t === "boolean") return typeof v === "boolean";
  if (t === "array") return Array.isArray(v);
  if (t === "object") return typeof v === "object" && v !== null && !Array.isArray(v);
  return true;
};

/** Checks a call BEFORE it runs: a loaded tool, a JSON object of arguments, every required argument present and non-empty, types and enums right, no unknown names.
 *  Returns the error to hand back to Sham (it corrects itself) or null when the call is sound. */
export function validateShamCall(call: CoderToolCall, tools: CoderTool[]): string | null {
  const tool = tools.find((t) => t.function.name === call.function.name);
  if (!tool) return `الأداة ${call.function.name} غير محمّلة.`;
  let args: unknown;
  try { args = JSON.parse(call.function.arguments || "{}"); } catch { return `معاملات ${call.function.name} ليست JSON صحيحاً.`; }
  if (typeof args !== "object" || args === null || Array.isArray(args)) return `معاملات ${call.function.name} يجب أن تكون كائناً {…}.`;
  const a = args as Record<string, unknown>;
  const params = tool.function.parameters as { properties?: Record<string, Schema>; required?: string[] } | undefined;
  const props = params?.properties || {};
  const problems: string[] = [];
  for (const k of params?.required || []) {
    const v = a[k];
    if (v === undefined || v === null || (typeof v === "string" && !v.trim())) problems.push(`المعامل المطلوب «${k}» ناقص`);
  }
  for (const [k, v] of Object.entries(a)) {
    const sch = props[k];
    if (!sch) { if (Object.keys(props).length) problems.push(`المعامل «${k}» غير موجود في ${call.function.name}`); continue; }
    if (!typeOk(v, sch.type)) problems.push(`المعامل «${k}» يجب أن يكون من نوع ${sch.type}`);
    else if (sch.enum && !sch.enum.includes(v)) problems.push(`المعامل «${k}» يقبل فقط: ${sch.enum.join(" | ")}`);
    else if (sch.pattern && typeof v === "string" && !new RegExp(sch.pattern).test(v)) problems.push(`المعامل «${k}» غير صحيح («${v.slice(0, 40)}»): الصيغة المطلوبة ${k === "repo" ? "owner/name مثل octocat/Hello-World" : sch.pattern}`);
  }
  return problems.length ? `${call.function.name}: ${problems.join("؛ ")}.` : null;
}

/** A `<tool_call>` that is still in the words after parsing is a call Sham tried to write and did not get right (bad JSON, unknown tool). */
export function brokenCallAttempt(leftover: string): boolean {
  // the tool list's own line given back as the answer («computer_run(command, cwd?)», live 2026-12-29 on a desktop request): a call named, never made
  if (/^[\s"'`«]*(?:[a-z]+_[a-z_]+|desktop|browser|delegate)\([^()\n"']*\)[\s"'`».]*$/.test(leftover)) return true;
  // also a call that was CUT OFF by the Studio's answer limit (`{"name": "sandbox_write_file", "arguments": {"path": ...` with no end): it is shown to the user as raw JSON otherwise
  return /<tool_call>|<function=[\w.-]+>/.test(leftover) || /^\s*(?:(?:شام|sham)\s*[:：]\s*)?(?:```(?:json)?\s*)?\{\s*"(?:name|tool)"\s*:\s*"[A-Za-z_][\w-]*"/i.test(leftover);
}

/** What the engine tells Sham when its call cannot run. Not an answer to the user: only the reason, so the model rewrites the call (or asks the user for what is missing). */
export function shamCorrectionNote(problems: string[]): string {
  return `[تصحيح من المحرك] لم يُنفَّذ الاستدعاء: ${problems.join(" ")} أعد كتابته صحيحاً بالصيغة <tool_call>{"name": "...", "arguments": {...}}</tool_call>. وإن كانت المعلومة الناقصة عند المستخدم فاسأله بـ ask_user بدل التخمين.`;
}

const CODE_FENCE = /```(?:python|py|js|javascript|ts|typescript|bash|sh|java|c|cpp|go|rust)\b[\s\S]{20,}?```/i;

/** Sham wrote code in its answer but never ran it in the computer during this request, although the computer's tools are loaded. */
export function codeNotTried(text: string, messages: CoderMessage[], tools: CoderTool[]): boolean {
  if (!CODE_FENCE.test(text)) return false;
  const names = new Set(tools.map((t) => t.function.name));
  if (!names.has("computer_run") || !names.has("computer_write")) return false;
  let i = messages.length - 1;
  while (i >= 0 && !(messages[i].role === "user" && !String((messages[i] as { content?: string }).content || "").startsWith("[harness]"))) i--;
  const executed = messages.slice(Math.max(0, i)).some((m) => {
    if (m.role !== "tool") return false;
    const name = (m as { name?: string }).name || "";
    if (name === "computer_run") return true;
    if (name !== "computer_job") return false;
    const output = typeof m.content === "string" ? m.content : JSON.stringify(m.content ?? "");
    return /finished with exit -?\d+/.test(output);
  });
  return !executed;
}

export const SHAM_CODE_NOTE = "[تصحيح من المحرك] كتبتَ كوداً ولم تجرّبه. استخدم الحاسوب الدائم نفسه: اكتب الملف بـ computer_write أو عدّله بـ computer_edit، ثم نفّذ أمراً حقيقياً بـ computer_run (وللمهام الأطول استخدم computer_job). بعد التنفيذ اقرأ النتيجة وأصلح أي فشل قبل الإجابة. لا تنقل العمل إلى sandbox مؤقت.";
