// Sham's OWN agent loop (owner, 2026-10-26: "Sham must own everything"). It lives with Sham, not with Nova's engine:
//   - its own conversation format (shamTools.ts: the tool block + "المستخدم: … / شام: <tool_call>… / نتيجة الأداة …"),
//   - its own tool selection (SHAM_TOOL_NAMES below: what Sham may use, chosen here, not by Nova's tool-group loader),
//   - its own correction rounds (a wrong call goes back to Sham with the reason: validateShamCall), its own time budget and step limit,
//   - its own Studio (shamGenerateAny: the old or the new body, whichever the chat chose; its thinking / accuracy / speed settings ride with every call).
// Its tools and their executors are Sham's own too (shamExec.ts): the guarded web fetch, the VM driver, memory and schedules are called as plain libraries,
// GitHub is spoken to directly; the VM, memory scope and run id are Sham's (`sham:<chat>` / `sham-<chat>`), never Nova's. No Nova engine, prompt, Studio or run state is touched.
// A write to the user's repository (push, open / merge a pull request) ends the round with kind "confirm": the user taps before anything runs.
import { loadShamPrefs, shamPolicyFor, CATEGORY_AR, type PrefRule } from "@/lib/shamPrefs";
import { isActionGoal, isSayGoal } from "@/lib/shamFinishGate";
import { computerFirstRedirect, markRepoFailed, markRepoOnComputer, repoFromRequest, repoTaskNote } from "@/lib/shamComputerFirst";
import { routesNote } from "@/lib/shamRoutes";
import { docsHintsAfterRepo } from "@/lib/shamGoalHints";
import { afterCall as stallAfterCall, afterText as stallAfterText, beforeCall as stallBeforeCall, logStall as stallLog, newStallState, recoveryMessage as stallRecovery } from "@/lib/shamStall";
import type { ShamMessage as CoderMessage, ShamTool as CoderTool, ShamToolCall as CoderToolCall } from "@/lib/shamTypes";
import { SHAM_GITHUB_READ_TOOLS, SHAM_NEEDS_OK, shamNeedsOk, SHAM_TOOLS, resolveShamRepo, shamContext, shamRunTool, shamTools, type ShamCtx } from "@/lib/shamExec";
import { clockAnswer } from "@/lib/shamClock";
import { isRepoAnalysisRequest, pageBriefTurn, pageToRead, repoBriefTurn, repoNameCandidates, wantsShortBrief } from "@/lib/shamRepoBrief";
import { ownAbilityTurn, isOwnAbilityQuestion, isProjectQuestion, projectBriefTurn, projectDocPaths } from "@/lib/shamProjectBrief";
import { shamGenerateAgentStep, shamGenerateAny, shamGenerateChat, shamGenerateChatStream, shamGenerateTldm, shamLastFailure, shamModeCtx, shamNoteFailure, shamOpenUserPage, shamTldmOn, shamTldmSession, shamTldmSessionId, shamVariant, type ShamReply } from "@/lib/shamStudio";
import { claimsPresentIsFuture, historyFromTurns, isEchoedPriorReply, isTrainingStatusReply, lastUserContent, shamDirectChatMessages, shamRecentChatTurns, STALE_REPLY_USER, STORED_FACTS_LEAD } from "@/lib/shamReplyGuard";
import { shamAdminNotice } from "@/lib/shamAdminNotice";
import { shamClockLine } from "@/lib/shamPrompt";
import { isPlainQuestion, needsFreshFacts, requiresProgressCard, resolveProfile } from "@/lib/modes";
import { forcedMode } from "@/lib/modeForce";
import { generateShamMediaThroughRoute } from "@/lib/shamMediaRoutes";
import { SHAM_CODE_NOTE, brokenCallAttempt, codeNotTried, normaliseShamArgs, parseShamToolCalls, shamCorrectionNote, shamToolBlock, shamToolConversation, validateShamCall } from "@/lib/shamTools";
import { shamKnobs, type ShamMode } from "@/lib/shamModes";
import { isSelfDevelopmentRequest, ownerAnswerFromTool, savedSkillsNote, stripInternal } from "@/lib/shamSkills";
import { SHAM_HELPER_IDS, SHAM_TESTER_TOOLS, normalizeShamTasks, shamHelperPrompt, shamHelperSteps } from "@/lib/shamHelpers";

/** What Sham may use: its own tools (shamExec.ts). */
export const SHAM_TOOL_NAMES = SHAM_TOOLS.map((t) => t.function.name);
/** What a helper agent may use: reading and research only (no writes, no VM, no media, no user questions, no further delegation). Enforced here, not only in the prompt. */
export const SHAM_HELPER_TOOLS: ReadonlySet<string> = new Set(["web_search", "fetch_page", "deep_research", "github_list_files", "github_read_file", "github_search_code", "github_repo_scan", "github_prs", "github_ci", "memory_search"]);
export const SHAM_HELPERS_MAX = 3;
/** The tool definitions Sham is shown: GitHub ones only when this chat can use it. */
export const shamToolDefs = shamTools;

export type ShamAgentResult =
  | { kind: "text"; text: string; used: string[]; steps: number }
  | { kind: "ask"; question: string; used: string[]; steps: number }
  | { kind: "reply"; reply: ShamReply; used: string[]; steps: number }       // Sham answered with a picture / sound / clip of its own: the caller sends it
  | { kind: "confirm"; call: CoderToolCall; used: string[]; steps: number }   // a write to the user's repository: the user is asked before it runs
  | { kind: "more"; messages: CoderMessage[]; used: string[]; steps: number }   // not finished inside this leg: the state goes to the next leg (the shared background runner)
  | { kind: "none"; used: string[]; steps: number }
  | { kind: "stopped"; used: string[]; steps: number };                      // user-requested cancellation

export type ShamStepEvent = { type: "think" } | { type: "queue"; text: string } | { type: "tool_start"; name: string; args: string } | { type: "tool_end"; name: string; ok: boolean };
export type ShamAsk = (prompt: string, maxNew: number, timeoutMs: number) => Promise<ShamReply | null>;

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n) + "…" : s);

// «هل تستطيع فتح الحاسوب»: a capability question that names the computer, the terminal, the browser or the desktop (a request to use it, not a chat guess).
function computerCapabilityAsked(text: string): boolean {
  const t = String(text);
  return /(?:هل\s+(?:تستطيع|تقدر|يمكنك|بإمكانك|تجيد)|can\s+you|could\s+you|are\s+you\s+able)/i.test(t) && /(?:حاسوب|كمبيوتر|الطرفي|ترمنال|المتصفح|سطح\s*المكتب|computer|terminal|browser|desktop)/i.test(t) && t.length <= 120;
}

// Keep technical capability questions on ordinary chat; never rewrite user content.
function isCapabilityQuestion(text: string): boolean {
  const t = String(text || "").normalize("NFKC").replace(/[\u064B-\u065F\u0670\u0640]/g, "").toLocaleLowerCase("ar");
  return /(?:هل\s+(?:لديك|عندك)\s+(?:خبرة|معرفة|قدرة|مهارة)|(?:ماذا|ما)\s+(?:(?:الذي\s+)?(?:تستطيع|تتقن|تفعل|وظيفتك|قدراتك)|تقدر|تجيد)|(?:تستطيع|تقدر|تجيد)\s+(?:البرمجة|الكود|الشرح))/i.test(t);
}

/** The text only repeats the user's request (same words, punctuation and spacing aside). */
export function isEchoOfRequest(text: string, request: string): boolean {
  const norm = (x: string) => String(x || "").normalize("NFKC").replace(/[\u064B-\u065F\u0670\u0640]/g, "").replace(/[\s\p{P}\p{S}]+/gu, "").toLocaleLowerCase("ar");
  const a = norm(text), b = norm(request);
  return Boolean(a && b && (a === b || (a.length >= 6 && b.includes(a) && a.length >= b.length * 0.8)));
}

/** The tool-conversation format ends its prompt with «شام:»; the body sometimes repeats that speaker label at the start of its answer
 *  (live probe 2026-11-25: «شام: بايثون هو لغة…»). The label is not part of the answer. */
export function stripSpeakerLabel(text: string): string {
  return String(text || "").replace(/^\s*(?:شام(?:\s*برو)?|sham(?:\s*pro)?)\s*[:：]\s*/i, "");
}

/** The longest answer (or call) one non-streamed step writes after it has a tool result to read. */
export const SHAM_AFTER_TOOL_TOKENS = 700;

/** The last failure says the host itself was unreachable (tunnel or server down), not that the model answered badly or slowly. */
export const hostAway = (why: string): boolean => /HTTP (502|503|530) on (submit|result)|fetch failed|ECONNREFUSED|ENOTFOUND|ECONNRESET/i.test(why);

const squash = (t: string): string => String(t || "").replace(/\s+/g, " ").trim();

/** «Change this file» answered with the file itself, no change made (live 2026-12-30, three runs): the words are one of the tool results, not an answer. */
export function echoedInsteadOfEdit(text: string, results: string[], editTried: boolean): boolean {
  if (!editTried || results.some((r) => /^edited /.test(r))) return false;
  const head = squash(text).slice(0, 150);
  return head.length >= 150 && results.some((r) => squash(r).includes(head));
}

export async function shamAgentRun(opts: Parameters<typeof shamAgentRunInner>[0]): Promise<ShamAgentResult> {
  const results: string[] = (opts.resume || []).filter((m) => (m as { role?: string }).role === "tool").map((m) => String((m as { content?: unknown }).content || ""));
  let r = await shamAgentRunInner({ ...opts, onEvent: (kind, text) => { if (kind === "info") results.push(text); opts.onEvent?.(kind, text); } });
  const tried = (r.kind !== "stopped" && "used" in r && r.used.includes("computer_edit")) || results.some((x) => /^error: text not found/.test(x));
  if (r.kind === "text" && echoedInsteadOfEdit(r.text, results, tried)) r = { ...r, text: CHANGE_NOT_MADE };
  if (r.kind === "text" && opts.takeNotes) {
    const late = (await opts.takeNotes().catch(() => [])) || [];
    if (late.length) {
      const next = await shamAgentRunInner({ ...opts, resume: undefined, text: late.join("\n"), history: [...(opts.history || []), { q: opts.text, a: r.text }] });
      const added = next.kind === "text" ? next.text : "وصلتني رسالتك أثناء العمل ولم أستطع إكمالها الآن؛ أعد إرسالها.";
      r = { ...r, text: `${r.text}\n\n— بخصوص رسالتك أثناء العمل —\n${added}`, used: [...r.used, ...next.used], steps: r.steps + next.steps };
    }
  }
  if (r.kind === "text") return { ...r, text: stripSpeakerLabel(r.text) || r.text };
  if (r.kind === "ask") return { ...r, question: stripSpeakerLabel(r.question) || r.question };
  return r;
}

async function shamAgentRunInner(opts: {
  text: string;
  history?: { q: string; a: string }[];
  ctx: ShamCtx;
  tools: CoderTool[];
  budgetMs: number;
  maxSteps?: number;
  /** The host tells whether the user's message asked for a picture / sound / clip (Sham modules never import Nova's media detector); absent = no check. */
  mediaAsked?: (userText: string) => boolean;
  maxNew?: number;
  mode?: ShamMode;
  ask?: ShamAsk;
  /** Test injection for the typed agent-step protocol; production v2 uses its dedicated Studio endpoint. */
  agentAsk?: ShamAsk;
  /** Optional injectable verifier; production verifies from recorded tool results via the plain-answer endpoint. */
  verifyAsk?: ShamAsk;
  media?: (kind: "image" | "audio" | "video", prompt: string, opts?: { scenes?: string[]; narration?: string; seconds?: number }) => Promise<ShamReply | null>;      // injectable override; default uses the selected three-route router
  exec?: (call: CoderToolCall, ctx: ShamCtx) => Promise<string>;
  now?: () => number;
  resume?: CoderMessage[];                  // the earlier legs' conversation (tool calls and results so far)
  onEvent?: (kind: "tool" | "info" | "text" | "screen", text: string) => void;   // what the terminal shows of this run (the shared task log)
  onDelta?: (text: string) => void;         // each streamed piece of the direct-chat answer as the model writes it (live view)
  onReplace?: (text: string) => void;       // replace the typist with a retried answer (never append a stale stream)
  onStep?: (e: ShamStepEvent) => void;      // REAL events for the Telegram card: the model is thinking / a tool starts / a tool ended (ok or failed)
  askMs?: number;                           // the longest wait for one Studio answer (default 30 s inside the webhook; the background legs wait much longer)
  queueNote?: (attempt: number) => Promise<string | null>;   // the line shown while every Studio is busy with others (queue position / estimate)
  continuable?: boolean;
  takeNotes?: () => Promise<string[]>;        // messages the user sent while this task works (runSteer.ts): read before each step
  shouldStop?: () => Promise<boolean>;        // model-specific cooperative cancellation check                    // true: out of time / steps with work still going = hand over to the next leg instead of answering now
}): Promise<ShamAgentResult> {
  const now = opts.now || Date.now;
  const t0 = now();
  const left = () => opts.budgetMs - (now() - t0);
  const isStopped = async (): Promise<boolean> => { try { return Boolean(await opts.shouldStop?.()); } catch { return false; } };
  // ONE mode system (src/lib/modes.ts): this request's class (greeting / chat / code / agent / media) and the user's mode + Auto decide the answer budget, sampling, correction
  // rounds and whether the body writes a thought first. A greeting or a media request never thinks; the user's "thinking" switch applies to code / agent work, first step.
  const variant = shamVariant.getStore();
  if (variant !== "v1" && variant !== "v2") throw new Error("Missing selected Sham variant; refusing to route through a default model.");
  const prof = resolveProfile({ model: variant === "v2" ? "sham_v2" : "sham", pref: opts.mode?.accuracy, auto: opts.mode?.auto, thinkSwitch: opts.mode?.think, policy: opts.mode?.policy, text: opts.text, force: forcedMode(variant === "v2" ? "sham_v2" : "sham"), canThink: variant === "v2" });
  const effMode: ShamMode = { ...(opts.mode || {}), accuracy: prof.mode, think: prof.think || prof.thinkAct, thinkCap: prof.thinkTokens * 3 || undefined, temperature: opts.mode?.temperature };
  const k = shamKnobs(effMode, variant);
  const maxNew = Math.max(20, opts.maxNew ?? (variant === "v2" ? 4096 : 160));
  const v2 = variant === "v2";
  const rawAsk: ShamAsk = opts.ask || ((p, n, t) => shamModeCtx.run(effMode, () => shamGenerateAny(p, n, t, { bypassContentHeuristics: Boolean(opts.ctx.owner) })));
  // A real thought only when the profile allows it (modes.ts). Any request that is actual work still
  // gets one "working" beat, so a lazily-opened progress card has a first real event even when no tool is called.
  const announceThinking = () => { if (prof.think || prof.thinkAct || requiresProgressCard(opts.text)) opts.onStep?.({ type: "think" }); };
  const ask: ShamAsk = (p, n, t) => { announceThinking(); return rawAsk(p, n, t); };      // direct conversation path
  const rawAgentAsk: (p: string, n: number, t: number, activeTools?: CoderTool[]) => Promise<ShamReply | null> =
    opts.agentAsk || (!opts.ask && v2
      ? ((p, n, t, activeTools = opts.tools) => shamModeCtx.run(effMode, async () => {
          // Keep a compatibility fallback during Studio redeploys; the new endpoint is preferred and never routes to v1/Nova.
          const deadline = Date.now() + t;
          const structured = await shamGenerateAgentStep(p, activeTools, n, t, `${opts.ctx.chatId}:${opts.ctx.modelId}`);
          const remaining = deadline - Date.now();
          return structured || (remaining > 1500 ? shamGenerateAny(p, n, remaining, { bypassContentHeuristics: Boolean(opts.ctx.owner) }) : null);
        }))
      : rawAsk);
  const stepAsk = (p: string, n: number, t: number, activeTools: CoderTool[] = opts.tools): Promise<ShamReply | null> => {
    announceThinking();
    return rawAgentAsk(p, n, t, activeTools);
  };
  const unpackToolReply = (reply: ShamReply | null, availableTools: CoderTool[] = opts.tools): { text: string; calls: CoderToolCall[] } => {
    if (reply?.type === "tool_calls") {
      return {
        text: String(reply.text || reply.message?.content || ""),
        calls: (Array.isArray(reply.tool_calls) ? reply.tool_calls : reply.message?.tool_calls || []).map((call) => {
          try {
            const args = JSON.parse(call.function.arguments || "{}");
            return { ...call, function: { ...call.function, arguments: JSON.stringify(normaliseShamArgs(args)) } };
          } catch { return call; }
        }) as CoderToolCall[],
      };
    }
    return parseShamToolCalls(String(reply?.text || ""), availableTools);
  };
  const exec = opts.exec || ((c, x) => shamRunTool(c, x));
  // Owner 2026-12-17: a tool error is never the answer. When no valid call could be made, the body answers the request in words (no tools, the same model); when even that
  // fails, the user reads one clear line, never the engine's words about calls and formats.
  const PLAIN_FALLBACK_LINE = "لم أستطع إتمام هذا الطلب بالأدوات الآن. أعد إرساله بعد قليل، أو اذكر تفاصيل أكثر (مثل الاسم الكامل للمستودع أو الرابط).";
  const plainFallback = async (): Promise<string> => {
    if (left() < 8000) return PLAIN_FALLBACK_LINE;
    try {
      const said = await ask(`${opts.text}\n\n[ملاحظة من المحرك: الأدوات لم تعمل لهذا الطلب الآن. أجب بما تعرفه بدقة وصدق، وقل بإيجاز ما لم تستطع التحقق منه. لا تكتب أي استدعاء أداة.]`, Math.min(maxNew, 700), Math.min(60000, left() - 1500));
      const text = said?.type === "text" ? String(said.text || "").trim() : "";
      if (text && !brokenCallAttempt(text)) return text;
    } catch { /* the clear line below */ }
    return PLAIN_FALLBACK_LINE;
  };
  const maxSteps = opts.maxSteps ?? (v2 ? 8 : 4);
  const used: string[] = [];
  const messages: CoderMessage[] = opts.resume ? [...opts.resume] : [];
  if (!opts.resume) {
    // (owner 2026-12-23: «هل تستطيع استخدام الحاسوب» right after a promotion talk was answered about promotion: that question stands alone, no earlier turns.)
    const earlier = computerCapabilityAsked(opts.text) ? [] : (opts.history || []);
    for (const h of earlier.slice(shamVariant.getStore() === "v2" ? -12 : -4)) { messages.push({ role: "user", content: h.q }, { role: "assistant", content: h.a }); }
    messages.push({ role: "user", content: opts.text });
  }

  // A capability question is ordinary chat only when it is genuinely about capabilities.
  // When a GitHub repo / Vercel workspace is named, the task classifier must be allowed to
  // select the permission-checked agent route instead of answering from the model's guess.
  const hasWorkspaceTarget = /github|git\s*hub|جيت\s*هب|جيتهوب|vercel|فيرسيل|\b(?:repo|repository|branch|commit|pull request|workflow|deploy|pr)\b|مستودع|ريبو|فرع|كوميت|طلب دمج/i.test(opts.text);
  const hasWorkspaceAction = /تحليل|حلل|افحص|راجع|اقرأ|تصفح|اعمل على|نفذ|نفّذ|ارفع|ادفع|انشر|نشر|دمج|افتح|أنشئ|أنشاء|analy[sz]e|inspect|review|read|scan|deploy|push|merge|create|open pull request|run workflow/i.test(opts.text);
  const hasRepositoryLocator = /\b[\w.-]+\x2f[\w.-]+\b/i.test(opts.text);
  const requiresWorkspaceAgent = hasRepositoryLocator || (hasWorkspaceTarget && hasWorkspaceAction);
  // Owner 2026-12-12 (bot screenshot): «هل تستطيع فتح الحاسوب» was answered as chat («لا أستطيع فتح الحاسوب بذاتي…») and nothing opened. A capability question that names the computer, the
  // terminal, the browser or the desktop is a request to use it: it goes to the tool loop, where the tool exists, instead of a guess about itself.
  const computerCapabilityAsk = computerCapabilityAsked(opts.text);
  const directCapability = isCapabilityQuestion(opts.text) && prof.klass !== "agentic" && !requiresWorkspaceAgent && !hasWorkspaceTarget && !computerCapabilityAsk;
  // Sham Pro: a plain knowledge question that only MENTIONS code words («ما الفرق بين بايثون وجافاسكربت؟») is conversation. Classed as code it went to the
  // tool loop and timed out with no answer after ~150 s (live repeat probe 2026-11-25). Sham-only rule: the shared classifier (modes.ts) is not changed.
  const plainKnowledgeQuestion = v2 && prof.klass === "code" && isPlainQuestion(opts.text) && !/```|\n/.test(opts.text) && opts.text.length <= 240;
  // Sham Pro: writing, fixing or explaining a piece of code that the user does NOT ask to run, save or put in a project is answered in words, the code in the reply (streamed).
  // Live matrix 2026-12-17 (C1 «اكتب دالة بايثون تتحقق هل العدد أولي، مع مثال تشغيل»): the tool loop ran the same snippet twice on the 2-core Studio and the run failed at 273 s
  // with no answer. A request to run it («شغّل / نفّذ / على حاسوبك»), a file, a folder or a repository still goes to the tools.
  const asksToRun = /شغّ?ل|نفّ?ذ|على\s+(?:حاسوبك|جهازك)|في\s+(?:الطرفية|حاسوبك)|\b(?:run|execute|on\s+your\s+(?:computer|machine)|in\s+the\s+terminal)\b/i.test(opts.text);
  const touchesFiles = /ملف|ملفات|مجلد|مشروع|احفظ|ارفع|\b(?:file|files|folder|directory|project|save|upload)\b/i.test(opts.text);
  // ...and only when the code is IN the message or the user asks to WRITE / explain some: «صلّح الأخطاء في الكود» / «أصلح البوت» mean their own project (tools).
  const codeInMessage = /```|\n\s*(?:def |class |function |const |let |var |import |from |#include|public |return |for |while |if )|\bdef\s+\w+\s*\(|\bfunction\s+\w+\s*\(/.test(opts.text);
  const writeAsk = /اكتب|أكتب|\bwrite\b|اشرح|\bexplain\b/i.test(opts.text) && !/البوت|بوتي|موقعي|الموقع|مشروعي|تطبيقي|التطبيق|\b(?:my\s+(?:bot|site|app|project))\b/i.test(opts.text);
  const codeInWords = v2 && prof.klass === "code" && !asksToRun && !touchesFiles && (codeInMessage || writeAsk) && opts.text.length <= 4000;
  // «طوّر نفسك / أضف لنفسك مهارة / حلّل نفسك» is not ordinary chat: it must reach the loop where skill_save and self_review really exist
  // (live chat 2026-11-26: Sham Pro listed eight skills it had "added" and nothing was stored anywhere).
  const selfDev = isSelfDevelopmentRequest(opts.text);
  // A self-development answer is read by a person, never by the engine: the tool's owner section replaces its diagnostic report, and any
  // directive line / JSON / tool name the model echoes is stripped (live 2026-11-26: the owner received «اختر أضعف رقم أعلاه… skill_save»).
  const answer = (t: string): string => {
    if (!selfDev) return t;
    return ownerAnswerFromTool(t) || stripInternal(t) || SELF_REVIEW_UNREADABLE;
  };
  // «حلّل نفسك / أضف لنفسك مهارة» is answered from the real record even when the Studio never emits a tool call:
  // the engine runs its own self_review FIRST (once per request, before the model's first step), so the reply has
  // the table numbers to stand on. Live 2026-11-26: the agent-step endpoint returned nothing for this prompt, every leg
  // handed over with no work done, and one request chained legs for ~50 minutes while the owner got no answer at all.
  const selfReviewCall: CoderToolCall = { id: "engine-self-review", type: "function", function: { name: "self_review", arguments: "{}" } };
  if (selfDev && !opts.resume && !opts.ask) {
    let real = "";
    opts.onEvent?.("tool", "self_review {}");
    opts.onStep?.({ type: "tool_start", name: "self_review", args: "{}" });
    try { real = await exec(selfReviewCall, opts.ctx); }
    catch (e) { real = `error: ${String((e as Error)?.message || e).slice(0, 300)}`; }
    opts.onStep?.({ type: "tool_end", name: "self_review", ok: !/^error/i.test(real) });
    opts.onEvent?.("info", clip(real, 300));
    if (real && !/^error/i.test(real)) {
      used.push("self_review");
      messages.push({ role: "assistant", content: "", tool_calls: [selfReviewCall] } as CoderMessage);
      messages.push({ role: "tool", name: "self_review", tool_call_id: selfReviewCall.id, content: clip(real, 5000) } as CoderMessage);
    }
  }
  // Sham Pro's own clock (src/lib/shamClock.ts): a plain «ما تاريخ اليوم / كم الساعة» is answered from the server clock, at once and without a typo (matrix 2026-12-17: «2626»).
  if (v2 && !opts.resume && !opts.ask) {
    const said = clockAnswer(opts.text);
    if (said) return { kind: "text", text: said, used, steps: 0 };
  }
  // A request about a GitHub repository can always READ public repositories, linked account or not (gh() in shamExec.ts reads without a token): the read-only tools are
  // offered for this request only, so ordinary chat keeps its short tool block.
  if (v2 && (requiresWorkspaceAgent || hasWorkspaceTarget) && !opts.tools.some((t) => SHAM_GITHUB_READ_TOOLS.has(t.function.name))) {
    opts = { ...opts, tools: [...opts.tools, ...SHAM_TOOLS.filter((t) => SHAM_GITHUB_READ_TOOLS.has(t.function.name))] };
  }
  // «حلّل مستودعي ttbik واعطني اقتراحات» (owner 2026-12-17): the engine resolves the repository (owner/name, the chat's repos, this site's repo, GitHub search), reads it
  // itself, and the body writes the analysis from a short prompt; the tool loop below stays the fallback (it then starts with these results in hand).
  if (v2 && !opts.resume && !opts.ask && !opts.agentAsk && isRepoAnalysisRequest(opts.text)) {
    let repo = "";
    for (const name of repoNameCandidates(opts.text)) {
      repo = await resolveShamRepo(opts.ctx, name).catch(() => "");
      if (repo) break;
    }
    if (repo) {
      const read = async (name: string, args: Record<string, unknown>): Promise<string> => {
        const call: CoderToolCall = { id: `engine-${name}`, type: "function", function: { name, arguments: JSON.stringify(args) } };
        opts.onEvent?.("tool", `${name} ${call.function.arguments}`);
        opts.onStep?.({ type: "tool_start", name, args: call.function.arguments });
        let out = "";
        try { out = String(await exec(call, opts.ctx)); } catch (e) { out = `error: ${String((e as Error)?.message || e).slice(0, 200)}`; }
        opts.onStep?.({ type: "tool_end", name, ok: !/^error/i.test(out) });
        opts.onEvent?.("info", clip(out, 300));
        if (out && !/^error/i.test(out)) {
          used.push(name);
          messages.push({ role: "assistant", content: "", tool_calls: [call] } as CoderMessage);
          messages.push({ role: "tool", name, tool_call_id: call.id, content: clip(out, 6000) } as CoderMessage);
        }
        return out;
      };
      const scan = await read("github_repo_scan", { repo });
      const prs = /^error/i.test(scan) ? "" : await read("github_prs", { repo, state: "open" });
      if (scan && !/^error/i.test(scan) && left() > 20000) {
        const turns = [{ role: "user" as const, content: repoBriefTurn(opts.text, repo, scan, /^error/i.test(prs) ? "" : prs) }];
        const budget = Math.max(1000, left() - 1500);
        const maxTokens = wantsShortBrief(opts.text) ? 260 : 700;
        const spoken = opts.onDelta
          ? await shamGenerateChatStream(turns, maxTokens, budget, opts.onDelta, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true })
          : await shamGenerateChat(turns, maxTokens, budget, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true });
        const said = spoken?.type === "text" ? String(spoken.text || "").trim() : "";
        if (said && !brokenCallAttempt(said)) return { kind: "text", text: said, used, steps: 1 };
        if (opts.continuable) return { kind: "more", messages, used, steps: 1 };
      }
    }
  }
  // «هل تستطيع استخدام الحاسوب؟»: a question about its OWN abilities is answered from the fact sheet alone, with no earlier turns, so a previous topic cannot take over (src/lib/shamProjectBrief.ts).
  if (v2 && !opts.resume && !opts.ask && !opts.agentAsk && !selfDev && isOwnAbilityQuestion(opts.text) && !computerCapabilityAsk && left() > 15000) {
    const turns = [{ role: "user" as const, content: ownAbilityTurn(opts.text) }];
    const budget = Math.max(1000, left() - 1500);
    const spoken = opts.onDelta
      ? await shamGenerateChatStream(turns, 500, budget, opts.onDelta, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true })
      : await shamGenerateChat(turns, 500, budget, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true });
    const said = spoken?.type === "text" ? String(spoken.text || "").trim() : "";
    if (said && !brokenCallAttempt(said)) return { kind: "text", text: said, used, steps: 1 };
    if (opts.continuable) return { kind: "more", messages, used, steps: 1 };
  }
  // «كيف يعمل نظامك الترويجي لمواقعنا؟» (owner 2026-12-23): a question about OUR systems is answered from the repository's own documents, read by the engine first (src/lib/shamProjectBrief.ts).
  if (v2 && !opts.resume && !opts.ask && !opts.agentAsk && !selfDev && isProjectQuestion(opts.text)) {
    const home = `${(process.env.VERCEL_GIT_REPO_OWNER || "jonsnow-org").trim()}/${(process.env.VERCEL_GIT_REPO_SLUG || "Ttbik").trim()}`;
    const call: CoderToolCall = { id: "engine-github_read_files", type: "function", function: { name: "github_read_files", arguments: JSON.stringify({ repo: home, paths: projectDocPaths(opts.text) }) } };
    opts.onEvent?.("tool", `github_read_files ${call.function.arguments}`);
    opts.onStep?.({ type: "tool_start", name: "github_read_files", args: call.function.arguments });
    let docs = "";
    try { docs = String(await exec(call, opts.ctx)); } catch (e) { docs = `error: ${String((e as Error)?.message || e).slice(0, 200)}`; }
    opts.onStep?.({ type: "tool_end", name: "github_read_files", ok: !/^error/i.test(docs) });
    opts.onEvent?.("info", clip(docs, 300));
    if (docs && !/^error/i.test(docs) && left() > 15000) {
      used.push("github_read_files");
      messages.push({ role: "assistant", content: "", tool_calls: [call] } as CoderMessage);
      messages.push({ role: "tool", name: "github_read_files", tool_call_id: call.id, content: clip(docs, 8000) } as CoderMessage);
      const turns = [{ role: "user" as const, content: projectBriefTurn(opts.text, docs) }];
      const budget = Math.max(1000, left() - 1500);
      const spoken = opts.onDelta
        ? await shamGenerateChatStream(turns, 700, budget, opts.onDelta, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true })
        : await shamGenerateChat(turns, 700, budget, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true });
      const said = spoken?.type === "text" ? String(spoken.text || "").trim() : "";
      if (said && !brokenCallAttempt(said)) return { kind: "text", text: said, used, steps: 1 };
      if (opts.continuable) return { kind: "more", messages, used, steps: 1 };
    }
  }
  // A page the user hands over to read is read by the engine (fetch_page), and the body answers from it (src/lib/shamRepoBrief.ts pageToRead).
  const pageUrl = v2 && !opts.resume && !opts.ask && !opts.agentAsk && !selfDev ? pageToRead(opts.text) : "";
  if (pageUrl) {
    const call: CoderToolCall = { id: "engine-fetch_page", type: "function", function: { name: "fetch_page", arguments: JSON.stringify({ url: pageUrl, max_chars: 8000 }) } };
    opts.onEvent?.("tool", `fetch_page ${call.function.arguments}`);
    opts.onStep?.({ type: "tool_start", name: "fetch_page", args: call.function.arguments });
    let page = "";
    try { page = String(await exec(call, opts.ctx)); } catch (e) { page = `error: ${String((e as Error)?.message || e).slice(0, 200)}`; }
    opts.onStep?.({ type: "tool_end", name: "fetch_page", ok: !/^error/i.test(page) });
    opts.onEvent?.("info", clip(page, 300));
    if (page && !/^error/i.test(page)) {
      used.push("fetch_page");
      messages.push({ role: "assistant", content: "", tool_calls: [call] } as CoderMessage);
      messages.push({ role: "tool", name: "fetch_page", tool_call_id: call.id, content: clip(page, 8000) } as CoderMessage);
      if (left() > 15000) {
        const turns = [{ role: "user" as const, content: pageBriefTurn(opts.text, pageUrl, page) }];
        const budget = Math.max(1000, left() - 1500);
        const spoken = opts.onDelta
          ? await shamGenerateChatStream(turns, 600, budget, opts.onDelta, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true })
          : await shamGenerateChat(turns, 600, budget, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true });
        const said = spoken?.type === "text" ? String(spoken.text || "").trim() : "";
        if (said && !brokenCallAttempt(said)) return { kind: "text", text: said, used, steps: 1 };
        if (opts.continuable) return { kind: "more", messages, used, steps: 1 };
      }
    }
  }
  const directChatIntent = !requiresWorkspaceAgent && !selfDev && !computerCapabilityAsk &&
    (prof.klass === "chat" || prof.klass === "trivial" || directCapability || plainKnowledgeQuestion || codeInWords);
  // 2026-11-24 (live probe run 45475040881): every message went to the T-LDM head first (~3.4 s), and on ordinary questions the 4.5M head wrote broken commands
  // («python3 -c "pornt iu…"») whose garbled text («الخرج: 811») became the reply; a plain answer then waited for the WHOLE non-streamed body answer (~17 s mean,
  // up to 41 s). A greeting / question / explanation is conversation: it goes straight to the body's streamed chat below (first words in ~2.4 s). Work
  // (code, computer, files, web, repositories) still goes through the T-LDM head first.
  const tldmComputerTask = /(?:حاسوب|كمبيوتر|الطرفية|ترمنال|terminal|shell|bash|سطر\s*الأوامر|نفذ|نفّذ|شغل|شغّل|ثبت|ثبّت|اعرض\s+(?:الملفات|المجلد|محتو)|ملف|ملفات|مجلد|المجلد|احذف|أنشئ\s+(?:ملف|مجلد)|\b(?:run|execute|install|ls|cd|mkdir|rm|cat|pip|npm|git|curl|wget|python3?|node)\b|\bfiles?\b|\bfolders?\b|\bdirector(?:y|ies)\b|ابحث|بحث|تصفح|الإنترنت|الانترنت|الويب|موقع|رابط|https?:\/\/|\b(?:search|browse|research|web|online|website|url)\b)/i.test(opts.text);
  const tldmPlainTurn = v2 && !opts.resume && directChatIntent && !needsFreshFacts(opts.text) && !tldmComputerTask;
  // LIVE FACTS lane (owner screenshot 2026-12-17, «لماذا لم تبحث عن سعر الذهب اليوم»): the tool loop spent ~95 s deciding to search, its search returned a Syrian
  // dollar page, a verify round took ~70 s more, and the answer called 2026 "the future". A price / rate / weather question is now answered from the free live
  // sources first (markets.ts, ~0.5 s): Sham Pro's own body writes the reply from those numbers in ONE short call; when it cannot (busy, slow, or its text
  // contradicts the numbers or the date), the sourced facts themselves are the answer. Never a guess from memory, never "the future".
  if (v2 && !opts.resume && !opts.ask && !opts.agentAsk && !selfDev && !requiresWorkspaceAgent) {
    const M = await import("@/lib/markets");
    if (M.isLiveFactsAsk(opts.text)) {
      const args = JSON.stringify({ query: opts.text.slice(0, 200), live: true });
      opts.onEvent?.("tool", "web_search " + args);
      opts.onStep?.({ type: "tool_start", name: "web_search", args });
      const facts = await M.liveFacts(opts.text, { fetchImpl: opts.ctx.fetchImpl }).catch(() => null);
      const got = Boolean(facts && facts.items.length);
      opts.onStep?.({ type: "tool_end", name: "web_search", ok: got });
      if (facts && got) {
        const block = M.formatLiveFacts(facts);
        opts.onEvent?.("info", clip(block, 300));
        used.push("web_search");
        const arabic = /[\u0600-\u06FF]/.test(opts.text);
        const facts_text = M.liveFactsAnswer(facts, arabic);
        // Sham Pro's body writes the conversational lead (a greeting back, what was fetched) in a short call; the numbers, the source and the time are the
        // sourced block itself, exactly as fetched. Live suite 2026-12-17: letting the 4B body copy the table cost ~25 s of writing and garbled a label
        // («عمر 21» for «عيار 21»), so the body never rewrites the numbers.
        const turns = shamDirectChatMessages(opts.history, opts.text).slice(-6);
        if (lastUserContent(turns) !== opts.text) turns.push({ role: "user", content: opts.text });
        turns[turns.length - 1] = { role: "user", content: opts.text + "\n\n" + shamClockLine() + "\n[جلب المحرك الآن هذه البيانات الحية وستُعرض بعد كلامك كما هي]\n" + block + "\n\n" +
          (arabic ? "اكتب جملة أو جملتين فقط تمهيدًا للجواب: ردّ على تحيتي أو سؤالي إن وُجد، وقل إنك جلبت البيانات الحية الآن. لا تكتب أي رقم ولا جدولًا، ولا تقل إن التاريخ مستقبلي."
                  : "Write only one or two sentences to lead into the answer: reply to my greeting or question if any, and say you fetched the live data now. Write no numbers and no table. Never say the date is in the future.") };
        const budget = Math.min(Number(process.env.SHAM_LIVE_LEAD_MS) || 25000, Math.max(1000, left() - 1000));
        const stream = opts.onDelta && opts.onReplace ? opts.onDelta : undefined;
        let lead = "";
        try {
          const r = await shamModeCtx.run(effMode, () => stream
            ? shamGenerateChatStream(turns, 120, budget, stream, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true })
            : shamGenerateChat(turns, 120, budget, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true }));
          lead = r?.type === "text" ? stripSpeakerLabel(String(r.text || "").trim()) : "";
        } catch { lead = ""; }
        const goodLead = Boolean(lead) && lead.length <= 400 && !/[0-9٠-٩]/.test(lead) && !claimsPresentIsFuture(lead) && !/<tool_call>|\{"name"/.test(lead);
        const text = goodLead ? lead + "\n\n" + facts_text : facts_text;
        if (stream) {
          if (goodLead) stream("\n\n" + facts_text);
          else opts.onReplace?.(text);
        }
        if (!goodLead) opts.onEvent?.("info", lead ? "live lane: the body's lead was dropped (numbers, a future-date claim or markup); the sourced facts answer alone" : "live lane: no lead from the body in time; the sourced facts answer alone");
        return { kind: "text", text, used, steps: 1 };
      }
    }
  }
  // T-LDM, when on, is the tool loop: commands run on Sham 2's existing internal computer.
  // Sensitive commands return kind "confirm" so THIS chat (not a global owner inbox) can allow or deny.
  let tldmHandedOff = false;
  tldmHead: if (v2 && shamTldmOn() && !tldmPlainTurn && !selfDev) {
    const session = shamTldmSessionId(opts.ctx.chatId);
    const timeout = Math.min(opts.askMs ?? 180000, Math.max(1000, left() - 1000));
    const rawChat = messages
      .filter((message): message is CoderMessage & { role: "user" | "assistant"; content: string } =>
        (message.role === "user" || message.role === "assistant") && typeof message.content === "string");
    const chatMessages = shamRecentChatTurns(rawChat).map((message) => ({ role: message.role, content: message.content }));
    if (await isStopped()) return { kind: "stopped", used, steps: 0 };
    let direct = await shamTldmSession.run(session, () => shamGenerateTldm(chatMessages, session, timeout, { bypassContentHeuristics: Boolean(opts.ctx.owner), owner: Boolean(opts.ctx.owner) }));
    let tldmSteps = 1;
    const tldmReadTools = new Set(["web_search", "fetch_page", "deep_research", "github_list_files", "github_read_file", "github_read_files", "github_search_code", "github_repo_scan", "github_prs", "github_ci"]);
    // GitHub read tools return whole files / trees: the T-LDM head decided to ask for them (trained: data/trajectories.make_open_episode), and Sham Pro's own BODY writes the answer
    // from the FULL result (a 4.5M head cannot summarise a file). Web tools keep the head's own loop.
    const bodyAnswers = new Set(["github_list_files", "github_read_file", "github_read_files", "github_search_code", "github_repo_scan", "github_prs", "github_ci"]);
    let bodyAnswer: { name: string; args: Record<string, unknown>; result: string } | null = null;
    while (direct?.type === "tool_request" && tldmSteps < 7 && left() > 2500) {
      if (await isStopped()) return { kind: "stopped", used, steps: tldmSteps };
      const toolName = String(direct.tool_name || "");
      const rawArgs = direct.tool_arguments && typeof direct.tool_arguments === "object" ? direct.tool_arguments as Record<string, unknown> : {};
      const available = tldmReadTools.has(toolName) && opts.tools.some((item) => item.function?.name === toolName);
      const call: CoderToolCall = {
        id: "tldm-tool-" + tldmSteps,
        type: "function",
        function: { name: toolName, arguments: JSON.stringify(rawArgs) },
      };
      let result = "";
      if (!available || shamNeedsOk(call)) {
        result = "error: T-LDM requested an unavailable or non-read-only tool: " + (toolName || "(missing name)");
      } else {
        used.push(toolName);
        opts.onEvent?.("tool", toolName + " " + JSON.stringify(rawArgs).slice(0, 200));
        opts.onStep?.({ type: "tool_start", name: toolName, args: JSON.stringify(rawArgs) });
        try { result = await exec(call, opts.ctx); }
        catch (e) { result = "error: " + String((e as Error)?.message || e).slice(0, 300); }
        opts.onStep?.({ type: "tool_end", name: toolName, ok: !/^error/i.test(result) });
        opts.onEvent?.("info", clip(result, 300));
      }
      if (await isStopped()) return { kind: "stopped", used, steps: tldmSteps };
      if (available && bodyAnswers.has(toolName) && result && !/^error/i.test(result)) { bodyAnswer = { name: toolName, args: rawArgs, result }; break; }
      const previousBase = String(direct.tldmBase || "");
      const requestId = String(direct.tool_request_id || "");
      tldmSteps++;
      direct = await shamTldmSession.run(session, () => shamGenerateTldm(
        chatMessages,
        session,
        Math.max(1000, Math.min(timeout, left() - 1000)),
        {
          bypassContentHeuristics: Boolean(opts.ctx.owner),
          owner: Boolean(opts.ctx.owner),
          resumeTool: {
            requestId,
            name: toolName,
            arguments: rawArgs,
            result: String(result || "").slice(0, 7000),
            error: /^error/i.test(result),
            routeBase: previousBase,
          },
        },
      ));
    }
    if (await isStopped()) return { kind: "stopped", used, steps: tldmSteps };
    if (bodyAnswer) {
      const last = chatMessages.length ? chatMessages[chatMessages.length - 1] : null;
      const asked = last && last.role === "user" ? last.content : String(opts.text || "");
      const handed = [
        ...chatMessages.slice(0, -1),
        { role: "user" as const, content: `${asked}\n\n[نتيجة الأداة ${bodyAnswer.name} ${JSON.stringify(bodyAnswer.args).slice(0, 200)}]\n${bodyAnswer.result.slice(0, 6000)}\n\nأجب عن طلبي أعلاه اعتمادًا على هذه النتيجة وحدها، بالعربية وباختصار.` },
      ];
      const written = await shamGenerateChat(handed, 640, Math.max(1000, Math.min(timeout, left() - 1000)), { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true });
      const text = written?.type === "text" ? String(written.text || "").trim() : "";
      if (text) return { kind: "text", text, used, steps: tldmSteps + 1 };
      // the body could not answer: hand the result back to the head, as before (the same model, never another one)
      const resumed = await shamTldmSession.run(session, () => shamGenerateTldm(chatMessages, session, Math.max(1000, Math.min(timeout, left() - 1000)), {
        bypassContentHeuristics: Boolean(opts.ctx.owner), owner: Boolean(opts.ctx.owner),
        resumeTool: { requestId: String(direct?.tool_request_id || ""), name: bodyAnswer.name, arguments: bodyAnswer.args, result: bodyAnswer.result.slice(0, 7000), error: false, routeBase: String(direct?.tldmBase || "") },
      }));
      if (resumed?.type === "text" && String(resumed.text || "").trim()) return { kind: "text", text: String(resumed.text).trim(), used, steps: tldmSteps + 1 };
      return { kind: "text", text: "قرأتُ النتيجة لكن تعذّرت صياغة الجواب الآن. أعد إرسال الطلب.", used, steps: tldmSteps + 1 };
    }
    if (direct?.type === "tool_request") {
      return { kind: "text", text: "لم تكتمل خطوات البحث في الوقت المتاح. أعد إرسال الطلب لمتابعته.", used, steps: tldmSteps };
    }
    if (direct?.type === "confirm") {
      const command = String(direct.command || "");
      return {
        kind: "confirm",
        call: { id: "tldm-confirm", type: "function", function: { name: "tldm_confirm", arguments: JSON.stringify({ command, session: String(direct.session || session), question: String(direct.text || command) }) } },
        used,
        steps: tldmSteps,
      };
    }
    if (direct?.type === "text") {
      // commands the model ran on its OWN computer inside the Studio (T-LDM's computer is a shell): shown as computer_run steps, like every other tool the app sees
      const allRan = Array.isArray(direct.computer_steps) ? direct.computer_steps.slice(0, 8) : [];
      // only commands that worked count as the head's work; a broken command (bash syntax error) is not shown as a step and never becomes the answer
      const ran = allRan.filter((step) => step?.ok !== false);
      if (allRan.length > ran.length) opts.onEvent?.("info", `T-LDM: ${allRan.length - ran.length} failed command(s) dropped`);
      for (const step of ran) {
        const command = String(step?.command || "").slice(0, 300);
        if (!command) continue;
        used.push("computer_run");
        opts.onEvent?.("tool", "computer_run " + command.slice(0, 200));
        opts.onStep?.({ type: "tool_start", name: "computer_run", args: JSON.stringify({ command }) });
        opts.onStep?.({ type: "tool_end", name: "computer_run", ok: step?.ok !== false });
        opts.onEvent?.("info", clip(String(step?.result || ""), 300));
      }
      const answer = String(direct.text || "").trim();
      // The head decided: no command, no tool. A plain conversation is then spoken by Sham Pro's BODY (the 4.5M head writes short command lines, not conversation: live 2026-11-22
      // its greeting came out doubled and cut mid-word, «...والبحثمرحبا! أنا شام برو...»). Same model, same Studio; the head's text stays the fallback.
      // The body writes the reply the user reads, streamed when the caller shows a live view: plainly when the head ran nothing that worked, or from the
      // results of the commands that did work (the head's own text is a short, often garbled command log, kept only as the last fallback).
      // a head reply that is readable and backed by commands that worked stands as it is (fast); garbled bytes (U+FFFD) or no working command -> the body writes it
      const headReadable = answer.length >= 2 && !/\uFFFD/.test(answer);
      // The head did no working step at all (live probe 2026-11-24: on «اعرض الملفات في المجلد الحالي» it wrote garbled bytes and ran nothing): the work is handed to
      // Sham Pro's body's own permission-checked tool loop below (computer_run, files, web: agent_step), the same model, instead of a tool-less chat answer.
      if (!ran.length && !used.length && tldmSteps === 1 && !opts.resume) {
        opts.onEvent?.("info", "T-LDM: the head ran no working step; Sham Pro's body continues with its own tools");
        tldmHandedOff = true;
        break tldmHead;
      }
      // live repeat probe 2026-11-25: «اشرح لي التمثيل الضوئي» -> the head ran a working but unrelated command and its log «الخرج: 221» stood as the answer.
      // The head's own text stands only for an explicit computer task (the user asked to run / list / install something); otherwise the body writes the reply.
      const headStands = ran.length > 0 && headReadable && tldmComputerTask;
      if (!headStands && !used.filter((name) => name !== "computer_run").length && tldmSteps === 1 && chatMessages.length) {
        const last = chatMessages[chatMessages.length - 1];
        const turns = ran.length && last?.role === "user"
          ? [...chatMessages.slice(0, -1), { role: "user" as const, content: `${last.content}\n\n[ما نُفّذ على حاسوبي الآن]\n${ran.map((step) => `$ ${String(step?.command || "").slice(0, 300)}\n${String(step?.result || "").slice(0, 1200)}`).join("\n").slice(0, 6000)}\n\nهذه أوامر نفذتُها على حاسوبي ونتائجها؛ استعملها فقط إن كانت صحيحة ومتعلقة بطلبي، ثم أجب عن طلبي أعلاه بلغة طلبي وباختصار.` }]
          : chatMessages;
        const budget = Math.max(1000, Math.min(timeout, left() - 1000));
        const spoken = opts.onDelta
          ? await shamGenerateChatStream(turns, Math.max(maxNew, 4096), budget, opts.onDelta, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true })
          : await shamGenerateChat(turns, Math.max(maxNew, 4096), budget, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true });
        const said = spoken?.type === "text" ? String(spoken.text || "").trim() : "";
        if (said) return { kind: "text", text: said, used, steps: tldmSteps + 1 };
      }
      return answer ? { kind: "text", text: answer, used, steps: tldmSteps } : { kind: "none", used, steps: tldmSteps };
    }
    // the head itself could not be reached (timeout, busy lock, unreadable answer) on a fresh turn: Sham Pro's own BODY (same model, same Studio) continues with its own tools,
    // exactly as when the head ran nothing. Owner 2026-11-29: a plain «ماهو تاريخ اليوم» ended on «تعذّر مسار T-LDM» instead of an answer. Sham 1 is still never used.
    if (direct?.type === "error" && direct.reason === "no-fallback" && tldmSteps === 1 && !opts.resume && !bodyAnswer) {
      opts.onEvent?.("info", "T-LDM: the head did not answer; Sham Pro's body continues with its own tools");
      tldmHandedOff = true;
      break tldmHead;
    }
    if (direct && direct.type !== "busy" && direct.type !== "loading") return { kind: "reply", reply: direct, used, steps: tldmSteps };
    if (opts.continuable) return { kind: "more", messages, used, steps: tldmSteps };
    return { kind: "none", used, steps: tldmSteps };
  }

  // Ordinary Sham v2 chat sends native user/assistant roles. No hidden system prompt,
  // prompt rewriting, echo detector, content-triggered retry or canned answer is applied.
  // Tool/code/fresh-fact work stays in the separate permission-checked agent route.
  const resumeMessages = messages as Array<{ role?: string; content?: unknown; tool_calls?: CoderToolCall[] }>;
  const lastResumeMessage = resumeMessages[resumeMessages.length - 1];
  const canResumeDirectChat = !opts.resume || (
    lastResumeMessage?.role === "user" &&
    !resumeMessages.some((message) => message.role === "tool" || Boolean(message.tool_calls?.length))
  );
  if (v2 && canResumeDirectChat && directChatIntent && !needsFreshFacts(opts.text) && !tldmHandedOff) {
    const chatMessages = shamDirectChatMessages(opts.history, opts.text);
    if (lastUserContent(chatMessages) !== opts.text) {
      chatMessages.push({ role: "user", content: opts.text });
    }
    const timeout = Math.min(opts.askMs ?? 90000, Math.max(1000, left() - 1000));
    // Streaming is v2-only (its Studio has the endpoint); v1 has no stream, so it must still take the one-shot chat.
    const stream = variant === "v2" ? opts.onDelta : undefined;
    const runDirect = (turns: typeof chatMessages, onDelta = stream) => opts.ask
      ? ask(turns[turns.length - 1]?.content || opts.text, maxNew, timeout)
      : shamModeCtx.run(effMode, () => onDelta
        ? shamGenerateChatStream(turns, maxNew, timeout, onDelta, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: tldmPlainTurn })
        : shamGenerateChat(turns, maxNew, timeout, { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: tldmPlainTurn }));
    const directAsk = () => runDirect(chatMessages);
    if (await isStopped()) return { kind: "stopped", used, steps: 0 };
    let direct = await directAsk();
    if (await isStopped()) return { kind: "stopped", used, steps: 1 };
    let waited = 0;
    while (direct && (direct.type === "busy" || direct.type === "loading") && left() > 12000 && waited < 2) {
      if (await isStopped()) return { kind: "stopped", used, steps: waited };
      waited++;
      const info = opts.queueNote ? await opts.queueNote(waited).catch(() => null) : null;
      opts.onEvent?.("info", info || `⏳ طلبك في الدور وسيبدأ تلقائياً (محاولة ${waited})`);
      opts.onStep?.({ type: "queue", text: info || `في الدور (محاولة ${waited})` });
      await new Promise((res) => setTimeout(res, process.env.NODE_ENV === "test" ? 0 : 2500));
      direct = await directAsk();
    }
    if (await isStopped()) return { kind: "stopped", used, steps: 1 + waited };
    if (direct?.type === "text") {
      let answer = String(direct.text || "").trim();
      const prior = [...(opts.history || []), ...historyFromTurns(chatMessages.slice(0, -1))];
      // A question about the user with the stored facts inside it: repeating an earlier «your favourite colour is blue» IS the answer. Taken as a copy, the retry
      // asked the bare question again and got «لا أعرف» (live 2026-12-27, the request trace).
      const fromMemory = lastUserContent(chatMessages).startsWith(STORED_FACTS_LEAD);
      const stale = isTrainingStatusReply(answer) || (!fromMemory && isEchoedPriorReply(answer, prior, opts.text));
      if (stale && answer && left() > 8000) {
        // The new user turn was ignored (copied previous reply) or the body recited a training report.
        // Retry once with only this question so a cached/truncated prompt cannot be reused.
        opts.onEvent?.("info", isTrainingStatusReply(answer) ? "dropped a training-status reply; retrying the current question only" : "dropped a copied previous reply; retrying the current question only");
        if (isTrainingStatusReply(answer)) void shamAdminNotice(answer, opts.ctx.chatId).catch(() => null);
        const retry = await runDirect([{ role: "user", content: opts.text }], undefined);
        const again = String(retry?.type === "text" ? retry.text || "" : "").trim();
        if (again && !isTrainingStatusReply(again) && !isEchoedPriorReply(again, prior, opts.text)) {
          // Do not stream(again) through onDelta: that callback appends, so the typist would
          // show the copied first answer plus the retry. Replace the live text instead.
          if (opts.onReplace) opts.onReplace(again);
          else if (stream) stream(again);
          answer = again;
        } else {
          if (isTrainingStatusReply(again)) void shamAdminNotice(again, opts.ctx.chatId).catch(() => null);
          answer = STALE_REPLY_USER;
        }
      } else if (isTrainingStatusReply(answer)) {
        void shamAdminNotice(answer, opts.ctx.chatId).catch(() => null);
        answer = STALE_REPLY_USER;
      }
      return answer
        ? { kind: "text", text: answer, used, steps: 1 + waited }
        : { kind: "none", used, steps: 1 + waited };
    }
    if (direct && direct.type !== "busy" && direct.type !== "loading") return { kind: "reply", reply: direct, used, steps: 1 + waited };
    if (opts.continuable) return { kind: "more", messages, used, steps: waited };
    return { kind: "none", used, steps: waited };
  }

  // Sham Pro's Studio window is 16,384 (native 32,768). These limits fill that window; they are not a second, tighter cap.
  const lim = v2 ? { turns: 40, turnChars: 4000, maxChars: 48000, toolChars: 6000, webChars: 3000, goal: opts.text } : { turns: 6, turnChars: 400, maxChars: 3600, goal: opts.text };
  const toolClip = v2 ? 16000 : 1800;
  let recoveries = 0;
  let mediaRefused = false;
  let steps = 0;
  let outOfTime = false;
  // A model that repeats the SAME call verbatim learns nothing new: the result is already in the transcript. Live self-review probe 2026-11-26:
  // skill_list ran five times in a row, ate the whole webhook window, and the owner got «no answer from Sham in time» instead of a report.
  const callSig = (c: CoderToolCall) => `${c.function.name}:${String(c.function.arguments || "").trim()}`;
  const seenCalls = new Set<string>();
  for (const m of messages) {
    const calls = (m as { tool_calls?: CoderToolCall[] }).tool_calls;
    if (Array.isArray(calls)) for (const c of calls) seenCalls.add(callSig(c));
  }
  let repeatRounds = 0;
  let finishNudges = 0;
  let futureNudges = 0;
  let prefRules: PrefRule[] | null = null;
  const embeddedRepeats = new Map<string, number>(); // live 2026-12-27: the same successful command ran nine times in one task, the note alone did not stop it
  const embeddedRuns = new Map<string, string>();   // computer / browser steps the model ran inside its own loop: signature -> its result (a repeat is not progress)
  // live 2026-12-27: the browser answered «unavailable» and the body made the same call 13 times until the task's 900 s were gone. A call that failed 3 times takes its tool out of this task.
  const failCount = new Map<string, number>();
  // A long task runs in legs, each a new run over the saved transcript: what already ran is counted from it (live 2026-12-27: one command ran nine times across legs,
  // because every leg started counting from zero).
  const okRun = (r: string) => !/^error/i.test(r) && !/^exit code [1-9]/i.test(r);
  for (const [i, m] of messages.entries()) {
    const c = (m as { tool_calls?: CoderToolCall[] }).tool_calls?.[0];
    const t = messages[i + 1] as { role?: string; content?: unknown } | undefined;
    if (!c || t?.role !== "tool") continue;
    const sig = callSig(c), r = String(t.content ?? "");
    if (okRun(r) && embeddedRuns.get(sig) === r) embeddedRepeats.set(sig, (embeddedRepeats.get(sig) || 0) + 1);
    embeddedRuns.set(sig, r);
  }
  const deadTools = new Set<string>();
  const stallState = newStallState();   // Nova's loop/stall rules (shamStall.ts): reflection and a new plan instead of the same step again
  let forcedFinal = false;
  const runMedia = async (call: CoderToolCall, usedNow: string[], stepNow: number): Promise<ShamAgentResult> => {
    let a: { kind?: string; prompt?: string; scenes?: unknown; narration?: unknown; seconds?: number } = {};
    try { a = JSON.parse(call.function.arguments || "{}"); } catch { /* validated already */ }
    const kind = (["image", "audio", "video"].includes(String(a.kind)) ? a.kind : "image") as "image" | "audio" | "video";
    const scenes = Array.isArray(a.scenes) ? a.scenes.map((x) => String(x).trim().slice(0, 300)).filter(Boolean).slice(0, 6) : undefined;
    const narration = String(a.narration || "").trim().slice(0, 1500) || undefined;
    opts.onEvent?.("tool", "make_media " + kind + " via selected route: " + String(a.prompt || "").slice(0, 80));
    opts.onStep?.({ type: "tool_start", name: "make_media", args: JSON.stringify({ kind }) });
    const r = await (opts.media || defaultMedia)(kind, String(a.prompt || "").slice(0, 600), { scenes, narration, seconds: typeof a.seconds === "number" ? a.seconds : undefined });
    opts.onStep?.({ type: "tool_end", name: "make_media", ok: Boolean(r && r.type !== "error" && r.b64) });
    if (r?.type === "error") {
      opts.onEvent?.("info", "Media route " + (r.route || "unknown") + " FAILED: " + String(r.text || "unknown error").slice(0, 220));
      return { kind: "text", text: "Media generation failed on selected route " + (r.route || "unknown") + ": " + (r.text || "no details") + ". No automatic route switch was performed.", used: usedNow, steps: stepNow };
    }
    if (r && (r.type === "image" || r.type === "audio" || r.type === "video") && r.b64) {
      opts.onEvent?.("info", "Media route " + (r.route || "unknown") + " SUCCEEDED (" + r.type + ").");
      return { kind: "reply", reply: r, used: usedNow, steps: stepNow };
    }
    return { kind: "text", text: "Selected media route " + (r?.route || "unknown") + " did not return a usable file (" + (r?.text || r?.type || "no answer") + "). No automatic route switch was performed.", used: usedNow, steps: stepNow };
  };
  const defaultMedia = async (k: "image" | "audio" | "video", pr: string, mediaOpts: { scenes?: string[]; narration?: string; seconds?: number } = {}): Promise<ShamReply | null> =>
    generateShamMediaThroughRoute(k, pr, { ...mediaOpts, timeoutMs: Math.min(240000, Math.max(20000, left() - 3000)), bypassContentHeuristics: Boolean(opts.ctx.owner) });
  // what Sham Pro already taught ITSELF: one short line, so a saved skill is reachable (and claimable truthfully) instead of being guessed.
  // Read lazily: it is only used when a step actually sends tools, so a greeting/plain-answer first step (bare, no tool block) does not
  // pay a database round-trip before the model call. One read per request, at the first step that needs it.
  let selfNote: string | null = null;
  const selfNoteOf = async (): Promise<string> => {
    if (selfNote !== null) return selfNote;
    let n = "";
    try { n = await savedSkillsNote(opts.ctx.db, opts.ctx.modelId); } catch { n = ""; }
    // A self-review request must read its own record: live probe 2026-11-26 called skill_list (twice) and never reached self_review, so the report the owner
    // asked for never existed. The routing line is only for these turns; the tool list itself is unchanged.
    if (selfDev) n = ["طلب عمل على نفسك: نفّذ self_review مرة واحدة للأرقام الحقيقية ثم اكتب التقرير، ولا تستدعِ الأداة نفسها مرتين.", n].filter(Boolean).join("\n");
    selfNote = n;
    return n;
  };
  const tail = messages[messages.length - 1] as { role?: string; tool_calls?: CoderToolCall[] } | undefined;
  const pendingMedia = opts.resume && tail?.role === "assistant" ? tail.tool_calls?.find((c) => c.function.name === "make_media") : undefined;
  if (pendingMedia) return runMedia(pendingMedia, ["make_media"], 1);       // the earlier leg asked for it: run it now, with the long wait

  /** delegate: up to 3 independent investigations, each a small Sham agent loop of its own, run at the same time; their reports come back as the tool result.
   *  Roles and preset jobs are Nova's (shamHelpers.ts): a reader reads only, one tester per call also gets its own disposable sandbox; a preset {helper, arg} gets a proven recipe. */
  const runDelegate = async (call: CoderToolCall): Promise<string> => {
    let a: Record<string, unknown> = {};
    try { a = JSON.parse(call.function.arguments || "{}"); } catch { /* validated already */ }
    const tasks = normalizeShamTasks(a, SHAM_HELPERS_MAX);
    if (!tasks.length) return `error: delegate needs tasks: [{title, task}] with a complete instruction in each task, or a preset [{helper, arg}] (helpers: ${SHAM_HELPER_IDS.join(", ")}).`;
    if (left() < 22000) return "error: not enough time left to delegate; do the check yourself with one tool.";
    const readerTools = opts.tools.filter((t) => SHAM_HELPER_TOOLS.has(t.function.name));
    const testerTools = opts.tools.filter((t) => SHAM_HELPER_TOOLS.has(t.function.name) || SHAM_TESTER_TOOLS.has(t.function.name));
    if (!readerTools.length) return "error: no read-only tools are available for helpers.";
    // one model step alone took over 70 s on the 4-core host, so a 70 s helper never finished (live 2026-12-27); the rest of the leg stays for the answer
    const budget = Math.max(20000, Math.min(170000, left() - 45000));
    const reports = await Promise.all(tasks.map(async (t, i) => {
      try {
        // a job that already names its read tool and inputs runs at once: no helper model turn is spent on choosing it
        if (t.direct && SHAM_HELPER_TOOLS.has(t.direct.tool)) {
          const c: CoderToolCall = { id: `helper-${i}`, type: "function", function: { name: t.direct.tool, arguments: JSON.stringify(t.direct.args) } };
          opts.onEvent?.("info", `وكيل ${i + 1} «${t.title}»: ${t.direct.tool} ${c.function.arguments.slice(0, 120)}`);
          const out = String(await exec(c, opts.ctx));
          return { ...t, ok: !/^error/i.test(out), text: clip(out, 900), used: [t.direct.tool] };
        }
        const r = await shamAgentRun({ text: shamHelperPrompt(t), ctx: opts.ctx, tools: t.role === "tester" ? testerTools : readerTools, budgetMs: budget, maxSteps: shamHelperSteps(t.role), maxNew, mode: opts.mode, ask: opts.ask, exec: opts.exec, now: opts.now, askMs: Math.min(opts.askMs ?? 30000, budget - 2000),
          onEvent: (k, tx) => { if (k === "tool") opts.onEvent?.("info", `وكيل ${i + 1} «${t.title}»: ${tx.slice(0, 160)}`); } });
        if (r.kind === "text") return { ...t, ok: true, text: r.text.slice(0, 900), used: r.used };
        if (r.kind === "ask") return { ...t, ok: false, text: `needs information it cannot ask for: ${r.question.slice(0, 200)}`, used: r.used };
        return { ...t, ok: false, text: "the helper did not finish in time", used: r.used };
      } catch (e) { return { ...t, ok: false, text: `error: ${String((e as Error)?.message || e).slice(0, 200)}`, used: [] as string[] }; }
    }));
    opts.onEvent?.("info", `وصلت تقارير الوكلاء (${reports.filter((r) => r.ok).length}/${reports.length})`);
    return reports.map((r, i) => `## وكيل ${i + 1} (${r.role}): ${r.title} — ${r.ok ? "DONE" : "NOT DONE"}${r.used.length ? ` (tools: ${r.used.join(", ")})` : ""}\n${r.text}`).join("\n\n");
  };

  for (; steps < maxSteps; steps++) {
    if (await isStopped()) return { kind: "stopped", used, steps };
    if (left() < 6000) { outOfTime = true; break; }
    for (const note of (await opts.takeNotes?.().catch(() => [])) || []) {
      messages.push({ role: "user", content: `[رسالة من المستخدم أثناء العمل على المهمة] ${note}` });
      opts.onEvent?.("info", "📌 قرأ شام رسالتك الجديدة وسيأخذها في الخطوة التالية.");
    }
    // a greeting or a plain code question: no tool block in the prompt (about 1,000 tokens fewer to read); only on the very first step of a fresh request
    const bare = prof.lite && !selfDev && steps === 0 && !opts.resume && recoveries === 0;
    const toolsNow = bare ? [] : opts.tools.filter((t) => !deadTools.has(t.function.name));
    const repoNote = v2 && toolsNow.some((t) => t.function?.name === "computer_repo") ? repoTaskNote(opts.text, opts.ctx.runId) : "";
    const head = [k.note, toolsNow.length && v2 ? await selfNoteOf() : "", repoNote].filter(Boolean).join("\n");
    // 2026-12-11 (speed): the tool block comes FIRST and is the same text every step of a request, so the body's llama.cpp cache keeps it (identity + tools are read once);
    // the notes and the conversation, which change, follow it.
    const block = toolsNow.length ? shamToolBlock(toolsNow) + "\n\n" : "";
    const conv = shamToolConversation(messages, [], { ...lim, maxChars: Math.max(4000, lim.maxChars - block.length) });
    const prompt = `${block}${head ? `${head}\n` : ""}${conv}`;
    // A step that has tool results to read (a file, a command's output) takes this CPU host well over 90 s; cutting it there also left the cut call running on
    // the host, so every retry queued behind it (live 2026-12-29: the github code edit died after eleven such steps).
    const stepWait = opts.askMs ?? (messages.some((m) => (m as { role?: string }).role === "tool") ? 180000 : 90000);
    // The step is not streamed: asked for up to 4,096 tokens, an answer about a file never came back before its limit on this CPU (a few tokens a second;
    // live 2026-12-29/30: every «analyse this file» ended «no answer in time»). After a tool result the step writes at most this much.
    const stepNew = messages.some((m) => (m as { role?: string }).role === "tool") ? Math.min(maxNew, SHAM_AFTER_TOOL_TOKENS) : maxNew;
    let askT = Math.min(stepWait, left() - 1000);        // what this call was really given (the leg's budget may be what limits it)
    let reply = await stepAsk(prompt, stepNew, askT, toolsNow);
    if (await isStopped()) return { kind: "stopped", used, steps: steps + 1 };
    // every Studio is on other people's work: the request WAITS in line (the user sees the position, never "busy") and is asked again; out of time it moves to the next background leg
    for (let q = 1; (reply?.type === "busy" || reply?.type === "loading") && left() > 14000 && q <= 12; q++) {
      const info = opts.queueNote ? await opts.queueNote(q).catch(() => null) : null;
      opts.onEvent?.("info", info || `⏳ طلبك في الدور وسيبدأ تلقائياً (محاولة ${q})`);
      opts.onStep?.({ type: "queue", text: info || `في الدور (محاولة ${q})` });
      await new Promise((res) => setTimeout(res, process.env.NODE_ENV === "test" ? 0 : 4000 + Math.floor(Math.random() * 3000)));
      reply = await stepAsk(prompt, stepNew, Math.min(stepWait, left() - 1000), toolsNow);
    }
    if (opts.continuable && (reply?.type === "busy" || reply?.type === "loading") && (!opts.resume || used.length > 0 || steps > 0)) return { kind: "more", messages, used, steps };
    // The model's host is not there (its free studio restarts itself every few hours and takes ~15 minutes to come back at a NEW address: HTTP 530 from the old
    // tunnel). A durable task waits for it and keeps its saved state instead of ending in an error (live 2026-12-29: a code edit died this way mid-task).
    if (!reply && opts.continuable && hostAway(shamLastFailure())) {
      opts.onEvent?.("info", "⏳ خادم النموذج يعيد التشغيل؛ أنتظره ثم أكمل من الخطوة نفسها.");
      while (!reply && hostAway(shamLastFailure()) && left() > 45000) {
        await new Promise((res) => setTimeout(res, process.env.NODE_ENV === "test" ? 0 : 30000));
        if (await isStopped()) return { kind: "stopped", used, steps };
        reply = await stepAsk(prompt, stepNew, Math.min(opts.askMs ?? 90000, left() - 1000), toolsNow);
      }
      if (!reply) return { kind: "more", messages, used, steps };
    }
    if (reply?.type === "busy" || reply?.type === "loading") return { kind: "none", used, steps };
    // The Studio is slow (CPU) and can take minutes per call: a leg that already ran a tool answers with that real result instead of leaving the
    // owner with silence or «no answer from Sham in time» (live 2026-11-26: self_review's real report never reached him). With no work done yet,
    // the background leg is still the right place to wait longer.
    if (!reply) {
      // The call was cut by THIS leg's time budget, not by a silent host (a step reads its new tokens at ~12 tok/s on the Studio's CPU): after real tool work the
      // next leg asks again, and what the host already read stays cached there. Live 2026-12-26: file-read and code-run failed «no answer» at 270 s with their
      // tool results in hand. The leg chain stays bounded (SHAM_V2_LEGS).
      const askMs = stepWait;
      if (opts.continuable && askT < askMs * 0.8 && messages.some((m) => (m as { role?: string }).role === "tool") && !answersDirectly(lastToolAnswer(messages, 1500), used, selfDev, true))
        return { kind: "more", messages, used, steps };
      // a self-development turn already carries its real report in the transcript (the engine ran self_review first):
      // it answers even on a resumed leg that used no tool itself
      const fromTool = used.length || selfDev ? lastToolAnswer(messages, 1500) : "";
      if (fromTool && answersDirectly(fromTool, used, selfDev, Boolean(opts.continuable))) return { kind: "text", text: answer(fromTool), used, steps };
      // Nothing came back and nothing ran: another leg would wait on the same silence (a leg chain is how one request
      // stayed "running" for ~50 minutes). The caller reports honestly instead of handing over an empty leg.
      return { kind: "none", used, steps };
    }
    if (reply.type === "tool_call_error" && left() > 6000) {
      opts.onEvent?.("info", "استدعاء الأداة لم يجتز فحص الصيغة؛ طلبت من شام تصحيحه ولم أنفّذ شيئاً.");
      const retry = await stepAsk(`${prompt.replace(/\nشام:$/, "")}\n[تصحيح من المحرك] لم يُنفّذ أي استدعاء. أعد بناء استدعاء واحد لأداة موجودة في القائمة بصيغة JSON صحيحة، أو أجب نصياً إذا لم تحتج أداة.\nشام:`, stepNew, Math.min(stepWait, left() - 1000), toolsNow);
      if (retry) reply = retry;
    }
    if (reply.type === "tool_call_error") return { kind: "text", text: await plainFallback(), used, steps: steps + 1 };
    if (reply.type === "handoff") {
      const H = await import("@/lib/computerHandoff");
      const raw = reply.handoff || (() => { try { return JSON.parse(String(reply.result || "{}")); } catch { return {}; } })();
      const h = H.cleanHandoff(raw);
      if (!h || reply.ok === false) {
        const c = reply.tool_call as CoderToolCall | undefined;
        const err = String(reply.result || "error: the page could not be opened");
        if (c) {
          used.push("computer_handoff");
          messages.push({ role: "assistant", content: String(reply.text || ""), tool_calls: [c] } as CoderMessage);
          messages.push({ role: "tool", name: "computer_handoff", tool_call_id: c.id, content: clip(/^error/i.test(err) ? err : `error: ${err}`, toolClip) } as CoderMessage);
        }
        continue;
      }
      if (reply.desktop) opts.onEvent?.("info", "🖥 شام فتح الصفحة على شاشته؛ التحكم معك.");
      opts.onEvent?.("screen", H.handoffEvent(opts.ctx.modelId, h, "chat"));
      return { kind: "ask", question: H.handoffChatText(h, opts.ctx.modelId === "sham_v2" ? "شام برو" : "شام"), used: [...used, "computer_handoff"], steps: steps + 1 };
    }
    if (reply.type === "embedded_step" && reply.tool_call) {
      // The model ran its OWN computer/browser call inside its loop: the app records it exactly like a tool it ran itself (progress card, streamed report line, the
      // step counted, the task carried on across legs), then asks again. One short Studio call per step, so the connection is never held open.
      const c = reply.tool_call as CoderToolCall;
      used.push(c.function.name);
      opts.onEvent?.("tool", `${c.function.name} ${String(c.function.arguments || "").slice(0, 200)}`);
      opts.onStep?.({ type: "tool_start", name: c.function.name, args: String(c.function.arguments || "") });
      const result = String(reply.result || "");
      opts.onStep?.({ type: "tool_end", name: c.function.name, ok: !/^error/i.test(result) });
      opts.onEvent?.("info", clip(result, 300));
      if (reply.desktop) {
        opts.onEvent?.("info", "🖥 شام يعرض لك شاشته الآن.");
        opts.onEvent?.("screen", JSON.stringify({ model: opts.ctx.modelId }));      // the Mini App opens the screen by itself when it sees this
      }
      messages.push({ role: "assistant", content: String(reply.text || ""), tool_calls: [c] } as CoderMessage);
      messages.push({ role: "tool", name: c.function.name, tool_call_id: c.id, content: clip(result, toolClip) } as CoderMessage);
      // Live suite 2026-12-12 (computer-file, code-run): the body ran the SAME command three times and never answered, so the steps ran out. These steps never pass the stall check below
      // (they ran inside the Studio), so a repeat of an identical call that already succeeded is answered here: the result is in the transcript, finish or do something different.
      const sig = callSig(c);
      const failed = /^error/i.test(result) || /^exit code [1-9]/i.test(result);       // a command that exits non-zero failed, whatever its text starts with
      if (embeddedRuns.has(sig) && failed) {
        messages.push({ role: "user", content: "[تصحيح من المحرك] هذا الأمر نفسه فشل قبل قليل بالخطأ نفسه؛ لا تكرره. غيّر الأمر: في بايثون لا تأتي for أو while أو if بعد «;» في سطر واحد، فاكتب البرنامج في ملف بـ computer_write ثم شغّله، أو استعمل تعبيرًا واحدًا مثل print(sum(i*i for i in range(1, 11)))." } as CoderMessage);
      } else if (embeddedRuns.has(sig)) {
        messages.push({ role: "user", content: "[تصحيح من المحرك] نفّذتَ هذا الاستدعاء نفسه قبل قليل وحصلت على النتيجة نفسها. لا تكرره: اكتب الجواب النهائي للمستخدم الآن من نتائج الأدوات أعلاه، أو استدعِ أداة مختلفة إن بقي ما ينقص." } as CoderMessage);
      }
      // The same rule for a clone the host ran itself (live 2026-12-30: four clones, then «already cloned into …» as the answer): take the tool away, keep working.
      if (c.function.name === "computer_repo" && !failed && embeddedRuns.has(sig)) {
        deadTools.add("computer_repo");
        messages.push({ role: "user", content: "The repository is already cloned on your computer. It is not the task's result: now work on its files (read, edit, run) until the request is done." });
        continue;
      }
      const kept = clip(result, toolClip);                      // as the transcript keeps it, so that a resumed leg compares the same text
      if (!failed && embeddedRuns.get(sig) === kept) {          // the same answer again (a job log that moved on is progress, not a repeat)
        embeddedRepeats.set(sig, (embeddedRepeats.get(sig) || 0) + 1);
        if (embeddedRepeats.get(sig)! >= 2) { forcedFinal = true; break; }      // the third identical success: answer from what is in the transcript
      }
      embeddedRuns.set(sig, kept);
      if (failed) {
        failCount.set(sig, (failCount.get(sig) || 0) + 1);
        if (failCount.get(sig)! >= 3) {
          deadTools.add(c.function.name);
          messages.push({ role: "user", content: `[تصحيح من المحرك] الأداة ${c.function.name} فشلت ثلاث مرات ولن تُستدعى ثانية في هذه المهمة. أكمل بأداة أخرى، أو أخبر المستخدم أنها لا تعمل الآن ولا تدّعِ أنك استعملتها.${routesNote(c.function.name, opts.tools.map((t) => t.function.name), deadTools)}` });
          continue;
        }
      }
      // a step that ended in an error: fix THAT call (live mission 2026-12-12: the clone failed on a mistyped URL and the model went to four web searches instead). A repository clone gets the exact URL.
      if (failed && c.function.name === "computer_repo") markRepoFailed(opts.ctx.runId);
      if (failed && (messages[messages.length - 1] as { role?: string }).role !== "user") {
        const named = c.function.name === "computer_repo" ? repoFromRequest(opts.text) : "";
        messages.push({ role: "user", content: `[تصحيح من المحرك] فشلت الخطوة الأخيرة (${c.function.name}) بخطأ. اقرأ رسالة الخطأ وأعد الاستدعاء مصحّحًا؛ لا تتجه إلى بحث الويب بدل إصلاحه.${named ? ` العنوان الصحيح بالضبط: computer_repo(url="https://github.com/${named}")` : ""}${routesNote(c.function.name, opts.tools.map((t) => t.function.name), deadTools)}` } as CoderMessage);
      }
      continue;
    }
    if (reply.type !== "text" && reply.type !== "tool_calls") return { kind: "reply", reply, used, steps };
    let text = String(reply.text || "");
    let p = unpackToolReply(reply, toolsNow);
    // a wrong or incomplete call goes back to Sham with the reason (its own correction rounds, set by the user's accuracy mode)
    for (let fix = 0; fix < k.corrections && left() > 8000; fix++) {
      const problems = p.calls.map((c) => validateShamCall(c, toolsNow)).filter((e): e is string => Boolean(e));
      if (!p.calls.length && brokenCallAttempt(p.text)) problems.push("الصيغة غير صحيحة (JSON مكسور أو أداة غير محمّلة).");
      const note = problems.length ? shamCorrectionNote(problems) : !p.calls.length && codeNotTried(p.text, messages, toolsNow) ? SHAM_CODE_NOTE : "";
      if (!note) break;
      const again = await stepAsk(`${prompt.replace(/\nشام:$/, "")}\nشام: ${text.slice(0, 600)}\n${note}\nشام:`, stepNew, Math.min(stepWait, left() - 1000), toolsNow);
      if (!again || (again.type !== "text" && again.type !== "tool_calls")) break;
      text = String(again.text || "");
      p = unpackToolReply(again, toolsNow);
    }
    // the last tool answered with an error and the model now writes prose with no call: give it the error back (twice at most) instead of ending the task on an apology
    const lastMsg = messages[messages.length - 1] as { role?: string; content?: string } | undefined;
    // («this exact call already ran» is a notice, not a tool failure: live 2026-12-29 the model then wrote the right answer and this branch threw it away and asked for the call again)
    if (lastMsg?.role === "tool" && /^error/i.test(String(lastMsg.content || "")) && !/^error: this exact call already ran/.test(String(lastMsg.content || "")) && !p.calls.some((c) => !validateShamCall(c, toolsNow)) && recoveries < 2 && left() > 10000) {
      recoveries++;
      const again = await stepAsk(`${prompt.replace(/\nشام:$/, "")}\nشام: ${text.slice(0, 300)}\n[تصحيح من المحرك] الأداة أعادت خطأً (انظر نتيجة الأداة أعلاه). أعد الاستدعاء بمعاملات صحيحة، أو أجب نصياً إذا لم تحتج أداة.\nشام:`, stepNew, Math.min(stepWait, left() - 1000), toolsNow);
      if (again && (again.type === "text" || again.type === "tool_calls")) { text = String(again.text || ""); p = unpackToolReply(again, toolsNow); }
    }
    if (await isStopped()) return { kind: "stopped", used, steps: steps + 1 };
    const valid = p.calls.filter((c) => !validateShamCall(c, toolsNow));
    // A self-development turn answered in words without running anything is inventing its own record (live 2026-11-26: «14 مهام محفوظة، 100%» while
    // self_review had never run). The engine runs self_review itself, then the model may put the real numbers in its own words; otherwise the report is the answer.
    if (!valid.length && selfDev && !used.length && text.trim()) {
      const call: CoderToolCall = { id: "engine_self_review", type: "function", function: { name: "self_review", arguments: "{\"type\":\"real\"}" } };
      let report = "";
      try { report = String(await exec(call, opts.ctx)); } catch (e) { report = `error: ${(e as Error).message || "self_review failed"}`; }
      if (report && !/^error/i.test(report)) {
        used.push("self_review");
        opts.onEvent?.("tool", "self_review {\"type\":\"real\"}");
        opts.onEvent?.("info", clip(report, 300));
        messages.push({ role: "assistant", content: text, tool_calls: [call] } as CoderMessage);
        messages.push({ role: "tool", name: "self_review", tool_call_id: call.id, content: clip(report, toolClip) } as CoderMessage);
        if (left() > 8000) {
          const again = await stepAsk(`${shamToolConversation(messages, [], lim).replace(/\nشام:$/, "")}\n[من سجلّك الحقيقي أعلاه — اكتب تقريرك النهائي بأرقامه كما هي، بلا استدعاء أدوات.]\nشام:`, maxNew, Math.min(30000, left() - 500), []);
          const said = again && again.type === "text" ? String(again.text || "").trim() : "";
          if (said) return { kind: "text", text: answer(said), used, steps: steps + 1 };
        }
        return { kind: "text", text: answer(report), used, steps: steps + 1 };
      }
      // The record could not be read: the model's words here are its own guess at numbers it never saw, so they are not sent.
      return { kind: "text", text: SELF_REVIEW_UNREADABLE, used, steps: steps + 1 };
    }
    if (!valid.length) {
      if (p.calls.length || brokenCallAttempt(p.text)) {
        // A broken call must not throw away what the tools already returned: live 2026-11-26, self_review
        // reported its real numbers, the next call was invalid, and the owner got "لم يُنفّذ الاستدعاء الأخير"
        // instead of the report. With recorded results, ask once for the final answer from them and return it.
        const salvage = opts.verifyAsk || (!opts.ask ? ask : undefined);
        if (used.length && salvage && left() > 6500) {
          opts.onEvent?.("info", "لم تُنفّذ الأداة الأخيرة (طلب غير صالح)؛ أطلب الجواب النهائي من نتائج الأدوات المسجلة.");
          const salvagePrompt = [
            shamToolConversation(messages, [], lim).replace(/\nشام:$/, ""),
            "[تصحيح من المحرك — ليست مهمة جديدة]",
            "لم يُنفَّذ الاستدعاء الأخير لأنه غير صالح. اكتب الآن الجواب النهائي للمستخدم من نتائج الأدوات المسجلة أعلاه فقط، بلا أي أداة وبلا خطة.",
          ].join("\n\n");
          try {
            const saved = await salvage(salvagePrompt, maxNew, Math.min(25000, left() - 500));
            const savedText = saved?.type === "text" ? String(saved.text || "").trim() : "";
            if (savedText && !brokenCallAttempt(savedText)) return { kind: "text", text: savedText, used, steps: steps + 1 };
          } catch { /* keep the honest error line below rather than lose the turn */ }
        }
        return { kind: "text", text: await plainFallback(), used, steps: steps + 1 };
      }
      const final = p.text.trim();
      // Finish gate (Nova's rule, owner order 2026-11-15, moved here so it survives Nova's removal): for the OWNER an action request is already an authorisation. An answer that
      // ends in a menu of options, or claims a fix that no tool call made, goes back to work (at most twice); the harness line comes from shamFinishGate.ts.
      if (opts.ctx.owner && final && finishNudges < 2 && left() > 12000) {
        const G = await import("@/lib/shamFinishGate");
        const nudge = G.isChitChat(opts.text) || G.isQuestionLike(opts.text) ? "" : G.finishNudge(opts.text, G.toolNamesIn(messages as never), final, finishNudges, messages as never);
        if (nudge) {
          finishNudges++;
          opts.onEvent?.("info", "بوابة الإنهاء: الإجابة لم تُنفّذ شيئًا؛ أُعيدها إلى العمل.");
          messages.push({ role: "assistant", content: final } as CoderMessage);
          messages.push({ role: "user", content: nudge.replace(/^\[harness\]\s*/, "[تصحيح من المحرك] ") } as CoderMessage);   // the Sham prompt drops lines that start with [harness]
          continue;
        }
      }
      // owner screenshot 2026-12-17: «لا توجد معلومات عن 2026 لأن هذا التاريخ مستقبلي». Today is never the future: once, the answer goes back with the real clock
      // and the tool to use, instead of reaching the user.
      if (final && futureNudges < 1 && claimsPresentIsFuture(final) && left() > 15000) {
        futureNudges++;
        opts.onEvent?.("info", "بوابة التاريخ: الإجابة عدّت التاريخ الحالي مستقبلًا؛ أعيدها مع الوقت الحقيقي.");
        messages.push({ role: "assistant", content: final } as CoderMessage);
        messages.push({ role: "user", content: "[تصحيح من المحرك] " + shamClockLine() + " إجابتك عدّت هذا التاريخ مستقبلًا، وهذا خطأ: إنه اليوم الحالي. إن احتجت معلومة حالية فاستدعِ web_search ثم أجب بالأرقام والمصدر، وإلا فأجب مباشرة." } as CoderMessage);
        continue;
      }
      if (!final) shamNoteFailure("the Studio answered with empty text (raw: " + JSON.stringify(text).slice(0, 80) + ")");
      // Explicit VERIFY phase: cross-check the proposed final answer against tool outputs.
      // Never claim a write, test, or deployment succeeded without a successful tool result.
      // Tests injecting only ask preserve deterministic scripts unless a verifier is explicitly supplied.
      const verifier = opts.verifyAsk || (!opts.ask ? ask : undefined);
      // An answer that quotes the live numbers its search returned has nothing to verify (no write, test or deployment claimed; the numbers are the tool's own):
      // the ~70 s verify round is skipped for it (owner 2026-12-17: the bots are slow).
      const liveBacked = used.every((n) => n === "web_search" || n === "fetch_page") && messages.some((m) => m.role === "tool" && /بيانات حية الآن/.test(String(m.content || ""))) && /d{2,}/.test(final) && !claimsPresentIsFuture(final);
      if (final && used.length && verifier && !liveBacked && left() > 6500) {
        opts.onEvent?.("info", "مرحلة التحقق: مراجعة الإجابة مقابل نتائج الأدوات المنفذة.");
        const verifyPrompt = [
          shamToolConversation(messages, [], lim).replace(/\nشام:$/, ""),
          "[مرحلة التحقق — ليست مهمة جديدة]",
          "راجع الإجابة المقترحة مقابل نتائج الأدوات المسجلة في المحادثة فقط. صحّح أي معلومة لا تدعمها النتائج، ولا تدّعِ نجاح تنفيذ أو اختبار أو نشر إلا إذا ظهر نجاح صريح في نتيجة أداة. إذا فشلت أداة، اذكر الفشل بوضوح. أعد الجواب النهائي للمستخدم فقط، بلا أدوات أو خطة.",
          "الإجابة المقترحة: " + final.slice(0, 1800),
        ].join("\n\n");
        try {
          const checked = await verifier(verifyPrompt, maxNew, Math.min(25000, left() - 500));
          if (checked?.type === "text" && String(checked.text || "").trim()) {
            return { kind: "text", text: answer(String(checked.text).trim()), used, steps: steps + 1 };
          }
        } catch { /* keep the proposed answer rather than lose recorded tool results */ }
      }
      if (final && opts.ctx.owner && used.length) {      // Nova's "lessons" (kept after Nova): the owner's clean, successful tool runs become training examples; secret-looking runs are never kept
        const snap = [...messages, { role: "assistant", content: final } as CoderMessage];
        void import("@/lib/shamFinishGate").then((G) => (G.worthALesson(opts.text, G.toolNamesIn(messages as never), snap as never)
          ? import("@/lib/shamLessons").then((m) => m.recordLessonStatus(opts.ctx.runId || "run", steps + 1, snap)) : null)).catch(() => null);
      }
      return final ? { kind: "text", text: answer(final), used, steps: steps + 1 } : { kind: "none", used, steps: steps + 1 };
    }
    const made = valid.find((c) => c.function.name === "make_media");
    if (made) {
      // Live task suite 2026-11-12: Sham v1 answered "what is the capital of Egypt", a web search and a file read by calling make_media (a blank picture). The model may make a
      // picture / sound / clip only when the user's own message asks for one (the same detector the fast lane uses); otherwise it is told to answer in words, once.
      const lastUser = String([...messages].reverse().find((m) => m.role === "user")?.content || "");
      if (opts.mediaAsked && !opts.mediaAsked(lastUser.slice(0, 300)) && !mediaRefused) {
        mediaRefused = true;
        messages.push({ role: "assistant", content: p.text, tool_calls: [made] } as CoderMessage);
        messages.push({ role: "tool", name: "make_media", tool_call_id: made.id, content: "error: the user did not ask for a picture, sound or video. Answer their message in words." } as CoderMessage);
        continue;
      }
    }
    if (made) {
      // a picture / sound / clip takes minutes on the CPU Studio (measured: 123 s for a 256x256 picture): inside the webhook it goes to the background leg, which waits long
      if (opts.continuable && left() < 160000) {
        messages.push({ role: "assistant", content: p.text, tool_calls: [made] } as CoderMessage);
        return { kind: "more", messages, used: [...used, "make_media"], steps: steps + 1 };
      }
      return runMedia(made, [...used, "make_media"], steps + 1);
    }
    const secret = valid.find((c) => c.function.name === "request_secret");
    if (secret) {
      // the secure box: the app shows a masked field; the value never enters the chat, and the model only learns the name. The round ends with the request.
      let nm = "", why = "";
      try { const a = JSON.parse(secret.function.arguments || "{}") as { name?: string; purpose?: string }; nm = String(a.name || "").trim(); why = String(a.purpose || "").trim(); } catch { /* the validator already checked it */ }
      const V = await import("@/lib/secretVault");
      if (!V.isSecretName(nm)) {
        messages.push({ role: "assistant", content: p.text, tool_calls: [secret] } as CoderMessage);
        messages.push({ role: "tool", name: "request_secret", tool_call_id: secret.id, content: "error: name must be letters, digits, - or _ (2-40 characters, starting with a letter)" } as CoderMessage);
        continue;
      }
      V.requestSecret(opts.ctx.chatId, nm, why);
      return { kind: "ask", question: `🔐 ${why || nm}\n\nافتح «الخانة الآمنة» في التطبيق المصغر وأدخل القيمة هناك (لا تكتبها في المحادثة). اسمها: ${nm}`, used, steps: steps + 1 };
    }
    const handed = valid.find((c) => c.function.name === "computer_handoff");
    if (handed) {
      // the user takes over Sham's own screen (sign-in, code, captcha): the Mini App opens it with the control bar; Done continues the chat with a short follow-up
      const H = await import("@/lib/computerHandoff");
      let raw: unknown = {};
      try { raw = JSON.parse(handed.function.arguments || "{}"); } catch { /* checked below */ }
      const h = H.cleanHandoff(raw);
      if (!h) {
        messages.push({ role: "assistant", content: p.text, tool_calls: [handed] } as CoderMessage);
        messages.push({ role: "tool", name: "computer_handoff", tool_call_id: handed.id, content: "error: give kind and a short reason (what the user should do on the screen)" } as CoderMessage);
        continue;
      }
      if (h.url) {
        const opened = await shamOpenUserPage(h.url, `${opts.ctx.chatId}:${opts.ctx.modelId}`, Math.min(60000, Math.max(3000, left() - 500)));
        if (!opened.ok) {
          messages.push({ role: "assistant", content: p.text, tool_calls: [handed] } as CoderMessage);
          messages.push({ role: "tool", name: "computer_handoff", tool_call_id: handed.id, content: `error: could not open the page (${opened.error || "unknown"}). Give a reachable http(s) url, or hand off without url.` } as CoderMessage);
          continue;
        }
      }
      opts.onEvent?.("screen", H.handoffEvent(opts.ctx.modelId, h, "chat"));
      return { kind: "ask", question: H.handoffChatText(h, opts.ctx.modelId === "sham_v2" ? "شام برو" : "شام"), used: [...used, "computer_handoff"], steps: steps + 1 };
    }
    const asked = valid.find((c) => c.function.name === "ask_user");
    if (asked) {
      let q = "";
      try { q = String((JSON.parse(asked.function.arguments || "{}") as { question?: string }).question || ""); } catch { /* the validator already checked it */ }
      // live repeat probe 2026-11-25: «ما الفرق بين بايثون وجافاسكربت؟» came back as ask_user with the user's OWN question, i.e. the user's words echoed as
      // Sham Pro's reply. An echo is not a clarifying question: Sham Pro's body answers the request directly (same model, same Studio).
      if (v2 && isEchoOfRequest(q, opts.text) && left() > 4000) {
        const turns = shamDirectChatMessages(opts.history, opts.text);
        if (lastUserContent(turns) !== opts.text) turns.push({ role: "user", content: opts.text });
        const said = await shamModeCtx.run(effMode, () => shamGenerateChat(turns, maxNew, Math.max(1000, Math.min(opts.askMs ?? 90000, left() - 1000)), { bypassContentHeuristics: Boolean(opts.ctx.owner), direct: true }));
        const text = said?.type === "text" ? String(said.text || "").trim() : "";
        if (text && !isEchoOfRequest(text, opts.text)) return { kind: "text", text, used, steps: steps + 1 };
      }
      return { kind: "ask", question: q, used, steps: steps + 1 };
    }
    // The user's own confirmation policy (Nova's coderPrefs, kept): an "allow" rule runs without asking, "deny" refuses and tells the model, "ask" always asks; no rule = the standing behaviour.
    prefRules ||= await loadShamPrefs(opts.ctx.db, opts.ctx.prefsKey);
    const decided = valid.map((c) => ({ c, ...shamPolicyFor(c, prefRules!) }));
    const denied = decided.find((d) => d.policy === "deny");
    if (denied) {
      messages.push({ role: "assistant", content: p.text, tool_calls: [denied.c] } as CoderMessage);
      messages.push({ role: "tool", name: denied.c.function.name, tool_call_id: denied.c.id, content: `error: the user's own rule denies "${CATEGORY_AR[denied.category as keyof typeof CATEGORY_AR] || denied.category}" actions; this call was not run. Adapt: do not retry it, do the rest or say so.` } as CoderMessage);
      continue;
    }
    const write = decided.find((d) => d.policy === "ask" || (d.policy === "default" && shamNeedsOk(d.c)))?.c;
    if (write) return { kind: "confirm", call: write, used, steps: steps + 1 };
    // Cloning again is not an answer and not an end: the repository is there. The tool is taken off the table so the next step has to work on the files
    // (live 2026-12-29: three identical clones, then «already cloned into …» went out as the answer of an «edit this file and show the diff» task).
    if (valid.every((c) => c.function.name === "computer_repo" && seenCalls.has(callSig(c))) && !deadTools.has("computer_repo")) {
      deadTools.add("computer_repo");
      opts.onEvent?.("info", "المستودع مستنسخ من قبل؛ الخطوة التالية على ملفاته.");
      messages.push({ role: "assistant", content: p.text, tool_calls: valid.slice(0, 1) } as CoderMessage);
      messages.push({ role: "tool", name: "computer_repo", tool_call_id: valid[0].id, content: "The repository is already cloned on your computer. It is not the task's result: now work on its files (read, edit, run) until the request is done." });
      continue;
    }
    if (valid.every((c) => seenCalls.has(callSig(c)))) {
      repeatRounds++;
      opts.onEvent?.("info", "استدعاء مكرر حرفياً: نتيجته موجودة أعلاه؛ لن يُنفَّذ مرة ثانية.");
      messages.push({ role: "assistant", content: p.text, tool_calls: valid.slice(0, 3) } as CoderMessage);
      for (const c of valid.slice(0, 3)) messages.push({ role: "tool", name: c.function.name, tool_call_id: c.id, content: "error: this exact call already ran above and its result is in the transcript. Do not repeat it — call a different tool, or write the final answer now from the results you already have." } as CoderMessage);
      if (repeatRounds > 1 && left() > 8000) { forcedFinal = true; break; }
      continue;
    }
    messages.push({ role: "assistant", content: p.text, tool_calls: valid.slice(0, 3) } as CoderMessage);
    for (const c of valid.slice(0, 3)) {
      if (await isStopped()) return { kind: "stopped", used, steps: steps + 1 };
      seenCalls.add(callSig(c));
      used.push(c.function.name);
      opts.onEvent?.("tool", `${c.function.name} ${String(c.function.arguments || "").slice(0, 200)}`);
      opts.onStep?.({ type: "tool_start", name: c.function.name, args: String(c.function.arguments || "") });
      let result: string;
      const skipped = stallBeforeCall(stallState, c);
      let cfArgs: Record<string, unknown> = {};
      try { cfArgs = JSON.parse(c.function.arguments || "{}") as Record<string, unknown>; } catch { /* the validator already accepted the call */ }
      // computer first (Nova's owner rule): when the owner asks for WORK on a repository (fix, develop, publish), its reads run on Sham's own computer, not as GitHub API calls; a question about a repository still reads it directly
      const toComputer = !skipped && v2 && isActionGoal(opts.text) && !isSayGoal(opts.text) ? computerFirstRedirect(c.function.name, cfArgs, opts.ctx.owner ? "owner" : "user", opts.ctx.runId, true) : "";
      if (skipped) result = skipped.skip.replace(/^\[harness\]\s*/, "[تصحيح من المحرك] ");
      else if (toComputer) result = toComputer.replace(/^\[harness\]\s*/, "[تصحيح من المحرك] ");
      else try { result = c.function.name === "delegate" ? await runDelegate(c) : await exec(c, opts.ctx); } catch (e) { result = `error: ${(e as Error).message || "tool failed"}`; }
      if (await isStopped()) return { kind: "stopped", used, steps: steps + 1 };
      if (c.function.name === "computer_repo" && !skipped && !toComputer && /^error/i.test(String(result))) markRepoFailed(opts.ctx.runId);
      if (c.function.name === "computer_repo" && !skipped && !toComputer && typeof result === "string" && /repository ready in/.test(result)) {
        markRepoOnComputer(opts.ctx.runId);
        if (v2 && opts.ctx.owner) {           // which project does the owner mean? his own words searched over the repository docs, appended to the result (no model step)
          const hints = await docsHintsAfterRepo(result, opts.text, async (a) => String(await exec({ id: "engine_goal_hints", type: "function", function: { name: "computer_search", arguments: JSON.stringify(a) } } as CoderToolCall, opts.ctx)));
          if (hints) result += hints.replace(/\[harness\]/g, "[تصحيح من المحرك]");
        }
      }
      opts.onStep?.({ type: "tool_end", name: c.function.name, ok: !/^error/i.test(String(result)) });
      opts.onEvent?.("info", clip(String(result), 300));
      messages.push({ role: "tool", name: c.function.name, tool_call_id: c.id, content: clip(String(result), toolClip) } as CoderMessage);
      if (!skipped) {
        const seen = stallAfterCall(stallState, c, String(result), steps);
        const loopText = seen.stall ? null : stallAfterText(stallState, p.text, steps);
        const stall = seen.stall || loopText;
        if (stall) {
          stallLog(opts.ctx.runId || "", steps, stall, stallState.level);
          opts.onEvent?.("info", "حلقة مكتشفة: أطلب منه التأمل وخطة جديدة بدل تكرار الخطوة نفسها.");
          messages.push({ role: "user", content: stallRecovery(stall, stallState, "").replace(/^\[harness\]\s*/, "[تصحيح من المحرك] ") } as CoderMessage);
          break;
        }
      }
    }
  }

  // out of time with a report already recorded (self-review, its skill list): the owner gets that real result now
  if (outOfTime && used.length) {
    const fromTool = lastToolAnswer(messages, 1500);
    if (fromTool && answersDirectly(fromTool, used, selfDev, Boolean(opts.continuable))) return { kind: "text", text: answer(fromTool), used, steps };
  }
  // out of steps or time with the work still going: the next leg continues it (long tasks, many steps), instead of cutting it short
  // a repeated-call round also hands over: the next leg starts from the results already recorded. Not once the repeats were stopped (live 2026-12-28: the next leg ran the
  // same command again until the task died with no answer): then the answer is asked for now.
  if (opts.continuable && used.length && !forcedFinal) return { kind: "more", messages, used, steps };
  // out of steps or time: ask for the final answer from what was found, with no tools shown
  if (left() > 5000 && used.length) {
    const prompt = shamToolConversation(messages, [], lim).replace(/\nشام:$/, "\n[اكتب الجواب النهائي الآن مما وجدتَه، بلا استدعاء أدوات.]\nشام:");
    const r = await ask(prompt, maxNew, Math.min(25000, left() - 500));
    if (r && r.type === "text" && (r.text || "").trim()) {
      let final = String(r.text).trim();
      const verifier = opts.verifyAsk || (!opts.ask ? ask : undefined);
      if (verifier && left() > 6500) {
        opts.onEvent?.("info", "مرحلة التحقق: مراجعة الإجابة مقابل نتائج الأدوات المنفذة.");
        const verifyPrompt = [
          shamToolConversation(messages, [], lim).replace(/\nشام:$/, ""),
          "[مرحلة التحقق — ليست مهمة جديدة]",
          "راجع الإجابة المقترحة مقابل نتائج الأدوات المسجلة فقط. لا تدّعِ نجاح تنفيذ أو اختبار أو نشر ما لم تظهر نتيجة نجاح صريحة. صحّح الإجابة إن تجاوزت ما تدعمه النتائج، ثم أعد الجواب النهائي فقط.",
          "الإجابة المقترحة: " + final.slice(0, 1800),
        ].join("\n\n");
        try {
          const checked = await verifier(verifyPrompt, maxNew, Math.min(25000, left() - 500));
          if (checked?.type === "text" && String(checked.text || "").trim()) final = String(checked.text).trim();
        } catch { /* retain the best available final response */ }
      }
      return { kind: "text", text: final, used, steps };
    }
  }
  // the last leg ran out with a real tool result: an honest report beats «no answer from Sham in time»
  const leftover = used.length ? lastToolAnswer(messages, 1500) : "";
  // a file that was read for a change is not the answer to «change it»: say plainly that the change was not made (live 2026-12-30: the whole source file went out)
  if (leftover && used.includes("computer_edit") && /^(computer_read|github_read_file)$/.test(used[used.length - 1])) return { kind: "text", text: CHANGE_NOT_MADE, used, steps };
  return leftover ? { kind: "text", text: answer(leftover), used, steps } : { kind: "none", used, steps };
}

/** The edit failed and only the file was read again: the user is told so. */
export const CHANGE_NOT_MADE = "لم أستطع تنفيذ التعديل على الملف: النص الذي حاولتُ استبداله لم يطابق ما فيه. لم يتغيّر شيء. أعد الطلب بذكر السطر المقصود.";

/** What the owner reads when the real record cannot be read: no figure is ever invented in its place. */
const SELF_REVIEW_UNREADABLE = "تعذّر قراءة سجلّي الآن، فلا أستطيع إعطاء أرقام حقيقية بدل الأرقام. أعد المحاولة بعد قليل.";

/** Tools whose own output IS what the owner asked for (a report), not a step on the way to one. */
const REPORT_TOOLS = new Set(["self_review", "skill_list", "skill", "skill_delete", "skill_history", "skill_restore", "github_repo_scan", "github_prs"]);

/** A recorded tool result can be handed over as the answer when the leg cannot write one: a report the owner asked for, the last leg, or a self-development turn. */
function answersDirectly(result: string, used: string[], selfDev: boolean, continuable: boolean): boolean {
  if (!result) return false;
  return !continuable || selfDev || used.some((n) => REPORT_TOOLS.has(n));
}


/** The newest tool result, used as the owner's answer when the model cannot write one in time: it is real data, not a guess. */
function lastToolAnswer(messages: CoderMessage[], max: number): string {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i] as { role?: string; content?: string } | undefined;
    if (m?.role !== "tool") continue;
    const text = String(m.content || "").trim();
    if (!text || /^error/i.test(text)) return "";
    return text.length > max ? text.slice(0, max) + "…" : text;
  }
  return "";
}

/** Is Sham's agent loop on for the Sham in use? SHAM_AGENT=on / off; unset = the new body only (the old body is switched on once its tool calls prove reliable). */
export function shamAgentOn(): boolean {
  const e = (process.env.SHAM_AGENT || "").trim().toLowerCase();
  if (e === "off" || e === "0") return false;
  if (e === "on" || e === "1") return true;
  return shamVariant.getStore() === "v2";
}

/** The executor context for this chat: its own linked GitHub token (the owner's for the owner), its own VM and memory scope. */
export const shamToolCtx = shamContext;
