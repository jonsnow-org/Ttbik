import type { Db } from "@/lib/runSteer";
import { addRunNote, isStopMessage, runningShamRun, stopRunningRun, takeRunNotes } from "@/lib/runSteer";
import { shamCheckpoint, shamClaimLostRuns, shamClearCheckpoint, shamConfirmText, shamNeedsOk, shamPreferences, shamRunTool, shamSavePending, shamSaveRun, shamTakePending, type ShamRun } from "@/lib/shamExec";
import { stepStart, stepEnd, renderSteps, type StepLog } from "@/lib/stepStream";
import type { ShamAgentResult, ShamStepEvent } from "@/lib/shamAgent";
import type { ShamReply } from "@/lib/shamStudio";
import { shamChatAuto, shamGenerate, shamGenerateTldm, shamModeCtx, shamTldmCtx, shamTldmSession, shamVariant, type ShamReply as ShamReplyT } from "@/lib/shamStudio";
import { understandingPrompt, stepLabel } from "@/lib/agentCard";
import { generateShamMediaThroughRoute } from "@/lib/shamMediaRoutes";
import { shamTakeRun, type ShamMediaJob } from "@/lib/shamExec";
import { saveChatTurn } from "@/lib/shamThreads";
import { shamAdminNotice } from "@/lib/shamAdminNotice";
import { postShamContinuation } from "@/lib/shamContinuation";
import { shamVisibleOutput } from "@/lib/shamOutput";
import { shamAgentRun, shamToolCtx, shamToolDefs } from "@/lib/shamAgent";
import { handoffEvent } from "@/lib/computerHandoff";
import { SHAM1_STUCK_LINE, sham1AgentRun, type Sham1Move } from "@/lib/sham1Agent";
import { SHAM1_CORE_TOOLS } from "@/lib/shamTools";
import { historyWithFacts, type loadMemory } from "@/lib/shamMemory";
import { shamLastFailure, shamReplyTokens, sham1AgentReady, shamSham1Move, shamStudioEnabled } from "@/lib/shamStudio";
import { loadChatMemory } from "@/lib/shamThreads";
import { shamV1Reply } from "@/lib/shamV1Reply";

/**
 * Sham Pro's run, in Sham's own code (docs/MODEL_CODE_BOUNDARY.md, step 2).
 *
 * What the model's run DECIDES lives here: stop, nothing came back, carry on in the background (save the state, hand over to the next leg), ask the user to approve a write,
 * what the user may see (shamOutput.ts), what is remembered of the turn, and what is written to the task rows the Mini App reads. WHERE the answer is shown does not: the
 * Telegram bot (cards, live edits, keyboards) and the Mini App implement `ShamSurface`; this module never imports Telegram.
 */

/** What a front must be able to show for a Sham run. The Mini App's own display is the task rows written below; its surface shows nothing in Telegram. */
export interface ShamSurface {
  /** remove any progress card (the run is over or hands over) */
  drop(): Promise<void>;
  /** a short plain notice in the chat (not part of the model's words) */
  notice(text: string): Promise<void>;
  /** a notice that replaces the progress card's text when there is one, else a plain message */
  say(text: string): Promise<void>;
  /** «carrying on in the background, the result comes here» (first leg only) */
  background(): Promise<void>;
  /** a write to the user's repository needs approval: show the question with approve / cancel for pending id `id` */
  confirm(text: string, id: string): Promise<void>;
  /** A button in the chat that opens the model's screen over the conversation (it handed it to the user). */
  screen?(): Promise<void>;
  /** the model's reply of any kind (words, picture, sound, clip). Returns true when the words were shown by finishing the live draft: then the turn is remembered. */
  deliverReply(reply: ShamReply | null): Promise<boolean>;
  /** the model's final words */
  deliverWords(text: string): Promise<void>;
  /** what the next leg needs to carry on showing in the same place */
  snapshot(): { card?: ShamRun["card"]; live?: ShamRun["live"] };
  /** a file made on the model's own computer goes to the user */
  sendFile(name: string, bytes: Buffer, caption?: string): Promise<void>;
  /** «typing…» while the model works */
  typing(): Promise<void>;
  /** the live draft the words grow in as they are written (none in the Mini App: its task rows are the live view) */
  stream(): ShamStream | null;
  /** the progress shown while the model thinks and uses tools (a card in Telegram; nothing in the Mini App) */
  steps(request: string): ShamSteps;
  /** open the ONE progress message for a request (the model's own one-line understanding plus real progress) */
  begin(request: string, understand?: () => Promise<string | null>): Promise<void>;
  /** «uploading a picture / a video…» while a file is being made */
  mediaAction(kind: "image" | "video"): Promise<void>;
  /** a step of work started / ended on the progress message */
  tool(label: string): Promise<void>;
  stepDone(ok: boolean): Promise<void>;
  /** a notice that goes into the progress message exactly as written (else a plain message) */
  sayPlain(text: string): Promise<void>;
  /** a plain text answer sent in checked chunks (one retry per chunk); true = every chunk was accepted */
  sendChecked(text: string): Promise<boolean>;
  /** a one-line trace of the path taken (for the delivery log) */
  trace(label: string): void;
  /** the finished picture / clip, alone (no prompt as a caption), closing the progress message */
  sendMedia(kind: "image" | "video", bytes: Buffer): Promise<void>;
}
export interface ShamStream { push(text: string): void; flush(): void | Promise<void>; pulse(): void | Promise<void>; text(): string }
export interface ShamSteps { onStep?: (e: ShamStepEvent) => void; open?: () => void; flush?: () => Promise<void> }

/** Platform services a run needs (the task rows of the Mini App, the signed hand-over to the next leg). Implemented once, in shamHost.ts. */
export interface ShamRunHost {
  task: { event(runId: string, kind: string, text: string, db?: unknown): Promise<void>; status(runId: string, status: string, steps?: number, db?: unknown): Promise<void>; touch(runId: string): Promise<void>; isActive(runId: string): Promise<boolean> };
  /** open a task row for this run (the Mini App lists it); close the chat's own tasks that went silent for 15 minutes or outlived their last leg (50 minutes) */
  startTask(chatId: number, t: { runId: string; variant: "v1" | "v2"; title: string; botId?: string; threadId?: string }, db?: unknown): Promise<void>;
  /** may this chat start a Sham task with this model (usable by its tier, settings loaded, daily task limit not used up)? Counts the task. Throws the user-facing reason. */
  appTaskGate(chatId: number, modelId: string, tz: string | undefined, db?: unknown): Promise<{ variant: "v1" | "v2"; mode: Record<string, unknown> }>;
  closeStaleTasks(chatId: number): Promise<void>;
  /** the conversation (thread) the Mini App shows this run under */
  threadId(chatId: number, variant: "v1" | "v2", db?: unknown): Promise<string | null>;
  /** the user pressed stop on the live draft / the platform wants no new run to start from a stale stop */
  draftStopped(chatId: number): boolean;
  clearStopped(chatId: number): void;
  /** run something after the current request answered */
  later(fn: () => Promise<unknown>): void;
  /** the platform's media-request helpers (the cheap detector, the prompt cleaners, the safety check on minors) */
  media: {
    intent(text: string, prev?: { previousUser?: string; previousAssistant?: string }): { kind: "image" | "video"; subject: string; seconds?: number } | null;
    cleanEnglishPrompt(text: string): string | null;
    translateSystem: string;
    splitAspect(text: string): { prompt: string | null; aspect?: "wide" | "tall" | "square" };
    sexualMinor(text: string): boolean;
  };
  /** T-LDM (the head's own computer path) is open to this chat, by the platform's rules for Sham Pro */
  tldmAllowed(chatId: number): boolean;
  /** the Telegram user / chat is the platform owner */
  isPlatformOwner(...ids: Array<number | string | undefined>): boolean;
  /** the chat belongs to the platform owner (decided by the platform's own auth, never by Sham) */
  isOwner(chatId: number): boolean;
  /** the cheap «is this a picture / video request?» check the platform owns */
  mediaAsked(text: string): boolean;
  /** the signed address of the next leg for this task, or why there is none */
  continuation(botId: string, who: string, chain: string): Promise<{ url: string; body: string } | { error: string }>;
}
let hostImpl: ShamRunHost | null = null;
export const setShamRunHost = (h: ShamRunHost | null): void => { hostImpl = h; };
const host = async (): Promise<ShamRunHost> => hostImpl || (hostImpl = (await import("@/lib/shamHost")).shamRunHost);

// One ordered writer per run. The streamed pieces are written fire-and-forget (one event per piece), and parallel inserts landed out of order: the Mini App's reopened chat and
// every read-back joined them as «أنا! ب وكخيريف، حال شككر؟ًا» for «أنا بخير، شكرًا! وكيف حالك؟» (matrix 2026-12-17). Each write now waits for the one before it.
const evChains = new Map<string, Promise<void>>();
const ev = (runId: string, kind: string, text: string): Promise<void> => {
  const next = (evChains.get(runId) || Promise.resolve()).then(async () => { await (await host()).task.event(runId, kind, text).catch(() => null); });
  evChains.set(runId, next);
  void next.then(() => { if (evChains.get(runId) === next) evChains.delete(runId); });
  return next;
};
const st = async (runId: string, status: string, steps?: number): Promise<void> => { await (await host()).task.status(runId, status, steps).catch(() => null); };

/** A tool call needs more room than Sham 1's short chat reply (80 tokens): the file it writes is part of the call. */

/** Hands a long task to its next leg (the signed continuation route). */
export async function shamKickNextLeg(botId: string, chatId: number, runId: string, leg: number): Promise<{ ok: true } | { ok: false; uncertain: boolean; reason: string }> {
  try {
    const c = await (await host()).continuation(botId, `${chatId}#${runId}`, `sham${leg}`);      // the signed address names the chat AND the task: tasks of one chat run side by side
    if ("error" in c) return { ok: false, uncertain: false, reason: c.error };
    return await postShamContinuation(c.url, c.body);
  } catch (e) {
    return { ok: false, uncertain: true, reason: String((e as Error)?.message || e).slice(0, 140) };
  }
}

const SHAM_RESUMES = 2;
/** Long tasks survive a server restart: a lost leg is saved again and handed to a new one. Called on the tick, on the chat's next message and when the app asks for the task list.
 *  Returns how many were taken up again. Never throws. */
export async function shamResumeLost(chatId?: number): Promise<number> {
  let taken = 0;
  try {
    for (const { run, resumes } of await shamClaimLostRuns(chatId)) {
      if (resumes > SHAM_RESUMES) {                       // a task that keeps killing its worker is closed, and says so
        await shamClearCheckpoint(run.runId, run.leg);
        await ev(run.runId, "failed", "انقطع العامل الخلفي أكثر من مرة؛ أُغلقت المهمة. أعد إرسال طلبك.");
        await st(run.runId, "failed");
        continue;
      }
      await (await host()).task.touch(run.runId).catch(() => null);
      await ev(run.runId, "info", "🔁 انقطع العامل الخلفي (غالبًا بسبب تحديث الخادم)؛ أعيد المرحلة الأخيرة من بدايتها.");
      await shamSaveRun(run);
      await shamKickNextLeg(run.botId, run.chatId, run.runId, run.leg);
      taken++;
    }
  } catch { /* the next caller tries again */ }
  return taken;
}

/** The line shown while a request waits its turn on the Studio. */
export async function shamQueueNote(runId: string, attempt: number): Promise<string> {
  const { queueInfo, queueLine } = await import("@/lib/queueInfo");
  const { overflowBase } = await import("@/lib/shamPool");
  return queueLine(await queueInfo(runId, "sham", shamVariant.getStore() === "v2" && overflowBase() ? 2 : 1), attempt);
}

/** The tool plan written as an answer is not an answer: this is what the user is told instead. */
export const SHAM_TOOL_PLAN_NOTICE = "تعذّر تنفيذ هذا الطلب: لم أستطع تشغيل الأداة المناسبة لإنجازه. أعد صياغته بجملة أوضح أو جرّب بعد قليل.";

/**
 * What a leg produced. true = handled (an answer, a question, a picture, a confirmation, or the hand-over to the next leg); false = nothing came back.
 * `appOnly` is not known here: a Mini App run uses a surface that shows nothing in Telegram, and the task rows below carry the result.
 */
export async function shamDeliver(s: ShamSurface, chatId: number, r: ShamAgentResult, request: string, botId: string | undefined, leg: number, runId?: string, streamed = false, history?: Array<{ q?: string; a?: string }>): Promise<boolean> {
  if (r.kind === "stopped") {
    if (runId) { await ev(runId, "info", "أُوقفت المهمة بناءً على طلب المستخدم."); await st(runId, "stopped"); }
    await s.drop();
    await s.notice("⏹️ أُوقفت المهمة.");
    return true;
  }
  if (r.kind === "none") {
    await s.drop();
    if (runId) { await ev(runId, "failed", "no answer from Sham in time"); await st(runId, "failed"); }
    return false;
  }
  if (r.kind === "more") {                              // continue only after the saved context exists and the continuation route accepts it
    if (leg === 0) await s.background();
    const nextRunId = runId || `sham-${chatId}-${Date.now().toString(36)}`;
    try {
      const snap = s.snapshot();
      await shamSaveRun({ chatId, botId: botId || "", runId: nextRunId, request, messages: r.messages, leg: leg + 1, variant: shamVariant.getStore() || "v1", card: snap.card, mode: (shamModeCtx.getStore() || {}) as Record<string, unknown>, live: snap.live });
    } catch (e) {
      const reason = String((e as Error)?.message || e).slice(0, 140);
      if (runId) { await ev(runId, "failed", `could not save Sham continuation: ${reason}`); await st(runId, "failed"); }
      await s.say("تعذّر حفظ حالة متابعة شام، لذلك أوقفت الانتظار بدل إبقاء الرسالة معلّقة. أعد إرسال طلبك.");
      return true;
    }
    const handoff = await shamKickNextLeg(botId || "", chatId, nextRunId, leg + 1);
    if (!handoff.ok) {
      const message = handoff.uncertain
        ? "تعذّر تأكيد استئناف عمل شام في الخلفية؛ قد يكون الطلب قد بدأ بالفعل. إذا لم يصلك الرد خلال دقيقة، أعد إرسال الطلب."
        : "تعذّر بدء متابعة شام في الخلفية، لذلك أوقفت الانتظار حتى لا تبقى الرسالة معلّقة. أعد إرسال طلبك.";
      if (runId) { await ev(runId, "failed", `Sham continuation handoff failed (${handoff.uncertain ? "unconfirmed" : "rejected"}): ${handoff.reason}`); await st(runId, "failed"); }
      await s.say(message);
    }
    return true;
  }
  if (r.kind === "confirm") {                           // a write to the user's repository: ask first, run only on the tap
    if (runId) { await ev(runId, "confirm", shamConfirmText(r.call)); await st(runId, "waiting"); }
    // Sham 1 goes on with its task after the tap: what it had done travels with the pending call
    const before = (r as { messages?: unknown[] }).messages;
    const waiting = before ? { ...r.call, sham1: { botId: botId || "", runId: runId || `sham-${chatId}-${Date.now().toString(36)}`, request, messages: before, leg, mode: (shamModeCtx.getStore() || {}) as Record<string, unknown> } } : r.call;
    const id = await shamSavePending(chatId, waiting);
    await s.drop();
    await s.confirm(shamConfirmText(r.call), id);
    return true;
  }
  if (r.kind === "reply") {
    if (runId) {
      if (!streamed && r.reply?.type === "text" && r.reply.text) await ev(runId, "text", r.reply.text);
      else await ev(runId, "info", r.reply?.text || `Sham returned ${r.reply?.type || "a reply"}`);
      await ev(runId, "done", "");
      await st(runId, "done", r.steps);
    }
    let reply: ShamReply | null = r.reply;
    if (reply?.type === "text" && reply.text) {
      const vis = shamVisibleOutput(reply.text, { kind: "reply", history, request });
      if (vis.blocked === "report") void shamAdminNotice(reply.text, chatId).catch(() => null);
      if (vis.blocked || !vis.text) reply = { ...reply, text: vis.text };       // an empty visible text reaches the surface, which says so instead of staying silent
    }
    const remember = await s.deliverReply(reply);
    if (remember && reply?.type === "text" && reply.text) await saveChatTurn(chatId, request, reply.text);
    return true;
  }
  let out = r.kind === "ask" ? r.question : r.text;
  const visible = shamVisibleOutput(out, { kind: r.kind === "ask" ? "ask" : "text", history, request });
  if (visible.blocked === "report") void shamAdminNotice(out, chatId).catch(() => null);
  const own = (shamVariant.getStore() || "v1") === "v1";                       // Sham 1's words are shown as it wrote them: that is how its progress is seen
  if (visible.blocked && !own) out = visible.text;
  if (visible.toolPlan && !own) {              // a tool plan written as the answer ("… ← sandbox_exec ثم sandbox_write_file") is not an answer: say so honestly
    if (runId) { await ev(runId, "failed", `the model wrote a tool plan as its answer: ${out.slice(0, 160)}`); await st(runId, "failed", r.steps); }
    await s.say(SHAM_TOOL_PLAN_NOTICE);
    return true;
  }
  if (runId) { if (!streamed) await ev(runId, "text", out); await ev(runId, "done", ""); await st(runId, "done", r.steps); }
  await s.deliverWords(out);
  if (r.kind === "ask" && r.used.at(-1) === "computer_handoff") await s.screen?.().catch(() => null);
  await saveChatTurn(chatId, request, out);
  return true;
}

/** Runs the selected Sham model for a Mini App task and writes everything to its task rows (the Mini App reads those). Shows nothing in Telegram except files. */
export async function shamMiniAppRun(s: ShamSurface, chatId: number, text: string, botId: string, runId: string, variant: "v1" | "v2", mode: Record<string, unknown>): Promise<void> {
  const P = await host();
  let stage = "startup";
  const heartbeat = setInterval(() => { void P.task.touch(runId).catch(() => null); }, 15000);
  try {
    await shamVariant.run(variant, () => shamModeCtx.run(mode as never, async () => {
      try {
        stage = "check model availability";
        await ev(runId, "info", `تهيئة ${variant === "v2" ? "شام برو" : "شام"} المستقل...`);
        if (!shamStudioEnabled()) throw new Error("The selected Sham Lightning Studio endpoint or its dedicated bearer token is not configured.");
        stage = "load tools and account";
        const ctx = await shamToolCtx(chatId, botId);
        ctx.sendFile = (name, bytes, caption) => s.sendFile(name, bytes, caption);
        stage = "load model-specific conversation";
        await ev(runId, "info", "جاري تحميل سياق المحادثة الخاص بالنموذج...");
        const mem = await loadChatMemory(chatId, text);
        const onEvent = (k: "tool" | "info" | "text" | "screen", t: string) => { void ev(runId, k, t); };
        let streamed = false;
        const onDelta = (t: string) => { streamed = true; void ev(runId, "text", t); };
        const onReplace = (t: string) => { streamed = true; void ev(runId, "replace", t); };
        if (variant === "v1" && !(await sham1AgentReady(P.isOwner(chatId)))) {
          // Sham 1's rebuilt path (2026-11-29), the same one Telegram uses: its own words, no agent loop, no tools
          stage = "generate with Sham 1 (direct path)";
          await ev(runId, "info", "جاري التوليد عبر استوديو شام فقط.");
          const one = await shamV1Reply(text, mem, P.isOwner(chatId), 52000, (t) => { void ev(runId, "info", `شام 1 — ${t}`); });
          if (!(await P.task.isActive(runId))) return;
          if (one.media) {                                    // the model chose a picture / sound / video: it goes to the chat as a file, like Sham Pro's media
            await ev(runId, "info", `شام 1 أنتج ${one.media.type === "image" ? "صورة" : one.media.type === "audio" ? "صوتًا" : "فيديو"} وأُرسل إلى المحادثة.`);
            await s.deliverReply(one.media);
            await ev(runId, "done", "");
            await st(runId, "done", 1);
            return;
          }
          await ev(runId, "text", one.text);
          await ev(runId, "done", "");
          await st(runId, "done", 1);
          if (one.said) await saveChatTurn(chatId, text, one.text);
          return;
        }
        stage = "generate with selected Sham variant";
        await ev(runId, "info", `جاري التوليد عبر ${variant === "v2" ? "استوديو شام برو" : "استوديو شام"} فقط.`);
        // 2026-12-12 (bot «ابحث في الويب…»): the first agent step reads the tool block (~2,300 tokens, ~150 s on the 2-core Oracle body when not cached) and ended at ~110 s on «no answer in time»
        const r = await agentRun({ takeNotes: runId ? () => takeRunNotes(runId) : undefined, mediaAsked: (t) => P.mediaAsked(t), text, history: shamVariant.getStore() === "v2" ? historyWithFacts(mem?.history, mem?.facts, text) : mem?.history, onEvent, onDelta, onReplace, onStep: () => undefined, queueNote: (n) => shamQueueNote(runId, n), ctx, tools: shamToolDefs(Boolean(ctx.githubToken), Boolean(ctx.connectors?.length)), budgetMs: variant === "v2" ? 270000 : 50000, askMs: variant === "v2" ? 250000 : 44000, maxNew: shamReplyTokens(), mode: shamModeCtx.getStore(), continuable: true, shouldStop: async () => !(await P.task.isActive(runId)) });
        if (!(await P.task.isActive(runId))) return;
        stage = "deliver model result";
        await shamDeliver(s, chatId, r, text, botId, 0, runId, streamed, mem?.history);
      } catch (e) {
        const detail = String((e as Error)?.message || e).replace(/\s+/g, " ").slice(0, 240);
        await ev(runId, "failed", `${variant === "v2" ? "شام برو" : "شام"} — ${stage}: ${detail}`);
        await st(runId, "failed", 0);
      }
    }));
  } finally {
    clearInterval(heartbeat);
  }
}

const SHAM_REPLY_WORDS_LONG = /مهارات|قدرات|خبرات|الأدوات|الادوات|أدوات|ادوات|استدعائها|المتاحة لديك/i;

/** The task's steps travel through the same live stream as the words (owner 2026-12-07): a step starts ▫️, ends ✅/❌, and the model's own text replaces the list when it starts. */
function stepStreamer(stream: ShamStream | null | undefined, hasText: () => boolean): (e: { type: string; name?: string; args?: string; ok?: boolean }) => void {
  const stepLog: StepLog = [];
  return (e) => {
    if (e.type === "tool_start") {
      let hint = "";
      try { const a = JSON.parse(String(e.args || "{}")); const v = a.command ?? a.path ?? a.url ?? a.query ?? a.repo ?? Object.values(a)[0]; hint = v ? ` — ${String(v).replace(/\s+/g, " ").slice(0, 50)}` : ""; } catch { /* label only */ }
      stepStart(stepLog, `${e.name || "أداة"}${hint}`);
    } else if (e.type === "tool_end") stepEnd(stepLog, Boolean(e.ok));
    else return;
    if (!hasText()) stream?.push(renderSteps(stepLog));
  };
}


/** One Sham agent round for a chat message (Telegram or a durable leg) and its delivery. true = handled; false = nothing usable came back in time. */
export async function shamAgentAndSend(s: ShamSurface, chatId: number, text: string, mem: Awaited<ReturnType<typeof loadMemory>>, botId?: string, opts: { runId?: string; resume?: unknown[]; leg?: number } = {}): Promise<boolean> {
  const P = await host();
  const steps = s.steps(text);
  await s.typing();
  const ctx = await shamToolCtx(chatId, botId);
  ctx.sendFile = (name, bytes, caption) => s.sendFile(name, bytes, caption);        // send_file: a file from Sham's own VM goes to this chat
  const runId = opts.runId || `sham-${chatId}-${Date.now().toString(36)}`;
  const variant = shamVariant.getStore() || "v1";
  if (!opts.runId) {
    await P.closeStaleTasks(chatId);                                                  // a task silent for 15 minutes, or older than 50 minutes (past its last leg), is closed; a live long task is left alone
    const threadId = await P.threadId(chatId, variant);
    await P.startTask(chatId, { runId, variant, title: text.slice(0, 120), botId, threadId: threadId || undefined });
  }
  steps.open?.();                                                                       // show the progress message at once (the model may think for a while before its first step)
  const stream = s.stream();
  if (stream) void stream.flush();                                                      // empty draft = Telegram's Thinking… placeholder
  const onEvent = (k: "tool" | "info" | "text" | "screen", t: string) => { void ev(runId, k, t); };
  // Token-by-token: Sham v2's streamed chat grows live in Telegram (draft / edits) and in the mini app (task events / SSE).
  let streamed = false;
  let acc = "";
  const onDelta = (t: string) => { streamed = true; acc += t; stream?.push(acc); void ev(runId, "text", t); };
  const onReplace = (t: string) => { streamed = true; acc = t; stream?.push(t); void ev(runId, "replace", t); };      // the retried answer REPLACES the streamed one in the mini app (a "text" event is appended)
  const onStepStream = stepStreamer(stream, () => Boolean(acc));
  const detailedReply = text.length >= 140 || SHAM_REPLY_WORDS_LONG.test(text);
  const v2 = variant === "v2";
  let lastTouch = 0;
  const heartbeat = setInterval(() => {
    const n = Date.now();
    if (n - lastTouch >= 15000) { lastTouch = n; void P.task.touch(runId).catch(() => null); }
    void stream?.pulse();
    void s.typing();
  }, 4000);
  try {
    // 2026-12-12 (bot «ابحث في الويب…», twice): the first agent step reads the tool block (~2,300 tokens, ~150 s on the 2-core Oracle body until it is cached); a 110 s limit ended it on «no answer in time»
    const r = await agentRun({ takeNotes: runId ? () => takeRunNotes(runId) : undefined, mediaAsked: (t) => P.mediaAsked(t), text, history: shamVariant.getStore() === "v2" ? historyWithFacts(mem?.history, mem?.facts, text) : mem?.history, resume: opts.resume as never, onEvent, onDelta, onReplace, onStep: (e) => { steps.onStep?.(e); onStepStream(e); }, queueNote: (n) => shamQueueNote(runId, n), ctx, tools: shamToolDefs(Boolean(ctx.githubToken), Boolean(ctx.connectors?.length)), budgetMs: v2 ? 270000 : (detailedReply ? 95000 : 50000), askMs: v2 ? 250000 : (detailedReply ? 85000 : 44000), maxNew: shamReplyTokens(), mode: detailedReply ? { ...(shamModeCtx.getStore() || {}), auto: false } : shamModeCtx.getStore(), continuable: true, shouldStop: async () => P.draftStopped(chatId) || !(await P.task.isActive(runId)) });
    if (steps.flush) await steps.flush();
    return shamDeliver(s, chatId, r, text, botId, opts.leg ?? 0, runId, streamed, mem?.history);
  } finally {
    clearInterval(heartbeat);
  }
}

/** Move Sham work off the 60 s Telegram webhook and onto /api/sham/continue (maxDuration 300), the same durable pattern as Nova's task legs. `runHere` carries the first leg out in this process when the hand-over is refused. */
export async function shamStartDurableTask(s: ShamSurface, chatId: number, text: string, botId: string | undefined, mem: Awaited<ReturnType<typeof loadMemory>>, runHere: (runId: string) => Promise<unknown>): Promise<boolean> {
  const P = await host();
  P.clearStopped(chatId);
  const variant = shamVariant.getStore() || "v1";
  const mode = (shamModeCtx.getStore() || {}) as Record<string, unknown>;
  const runId = `sham-${chatId}-${Date.now().toString(36)}`;
  const threadId = await P.threadId(chatId, variant);
  await P.closeStaleTasks(chatId);
  await P.startTask(chatId, { runId, variant, title: text.slice(0, 120), botId, threadId: threadId || undefined });
  await ev(runId, "info", "بدأت المهمة في الخلفية؛ يمكنك إعادة فتح المحادثة ومتابعة النص كما يُكتب.");
  try {
    await shamSaveRun({ chatId, botId: botId || "", runId, request: text, messages: [], leg: 0, variant, mode });
  } catch (e) {
    await ev(runId, "failed", `could not save Sham task: ${String((e as Error)?.message || e).slice(0, 140)}`);
    P.later(() => shamVariant.run(variant, () => shamModeCtx.run(mode as never, () => shamAgentAndSend(s, chatId, text, mem, botId, { runId }))));
    return true;
  }
  const handoff = await shamKickNextLeg(botId || "", chatId, runId, 0);
  if (handoff.ok) { await s.typing(); return true; }
  if (handoff.uncertain) { await ev(runId, "info", `handoff unconfirmed (${handoff.reason}); not starting a second copy`); return true; }
  P.later(() => runHere(runId));
  return true;
}

/** Where the user's tap on an approval is answered. */
export interface ShamApprovalSurface {
  answer(text: string): Promise<void>;
  edit(text: string): Promise<void>;
  /** replace the message with a new question that has approve / cancel for pending id `id` */
  editWithApproval(text: string, id: string): Promise<void>;
}

/** The user tapped approve / cancel on a write Sham asked about (or on a T-LDM command): decide and run it. */
export async function shamHandleApproval(a: ShamApprovalSurface, chatId: number, kind: string, id: string, fromId?: number | string): Promise<void> {
  const P = await host();
  const call = chatId ? await shamTakePending(chatId, id || "") : null;
  if (!call) { await a.answer("انتهت صلاحية هذا الطلب."); return; }
  if (call.function.name === "tldm_confirm") {
    // Resume on Sham 2's existing internal computer. Do not shamRunTool(computer_run): that path
    // refuses Sham computer calls in the app (the computer lives inside the model). Ask THIS chat.
    let args: { command?: string; session?: string; question?: string } = {};
    try { args = JSON.parse(call.function.arguments || "{}"); } catch { /* keep empty */ }
    if (!P.tldmAllowed(chatId)) {
      await a.answer("للمالك فقط.");
      await a.edit("❌ مسار T-LDM للمالك فقط في هذه المرحلة.");
      return;
    }
    const session = String(args.session || `tldm-sham_v2-${chatId}`);
    const ask = (approved: boolean) => shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamTldmSession.run(session, () => shamGenerateTldm(
      [{ role: "user", content: String(args.question || args.command || ".") }],
      session,
      180000,
      { bypassContentHeuristics: true, owner: P.isPlatformOwner(fromId, chatId), resume: { command: String(args.command || ""), approved } },
    ))));
    if (kind !== "shamok") {
      await a.answer("أُلغي.");
      const denied = await ask(false);
      await a.edit(`❌ ${String(denied?.text || "أُلغي الأمر ولم يُنفَّذ.")}`.slice(0, 3500));
      return;
    }
    await a.answer("جارٍ التنفيذ…");
    const out = await ask(true);
    if (out?.type === "confirm") {
      const next = { id: "tldm-confirm", type: "function" as const, function: { name: "tldm_confirm", arguments: JSON.stringify({ command: out.command, session: out.session || session, question: out.text }) } };
      const nid = await shamSavePending(chatId, next);
      await a.editWithApproval(shamConfirmText(next).slice(0, 3500), nid);
      return;
    }
    const text = String(out?.text || (out?.type === "error" ? "تعذّر إكمال الأمر." : "نُفّذ."));
    await a.edit(`${out?.type === "error" ? "⚠️" : "✅"} ${text}`.slice(0, 3500));
    return;
  }
  if (kind === "shamno") { await a.answer("أُلغي."); await a.edit("❌ ألغيتَ هذا الإجراء."); return; }
  await a.answer("جارٍ التنفيذ…");
  const ctx = await shamToolCtx(chatId);
  const out = await shamRunTool(call, ctx, true);
  await a.edit(`${out.startsWith("error") ? "⚠️" : "✅"} ${out}`);
  const task = (call as { sham1?: Omit<ShamRun, "chatId" | "variant"> & { request: string } }).sham1;
  if (!task) return;
  const done = [...task.messages,
    { role: "assistant", content: "", tool_calls: [{ id: call.id, type: "function", function: call.function }] },
    { role: "tool", tool_call_id: call.id, content: out.slice(0, 1500) }];
  const leg = task.leg + 1;
  await shamSaveRun({ ...task, chatId, messages: done, leg, variant: "v1" });
  const next = await shamKickNextLeg(task.botId, chatId, task.runId, leg);
  if (!next.ok) await a.edit(`✅ ${out}\n\nنُفّذ، لكن تعذّر استئناف بقية المهمة. أعد إرسال طلبك إن بقي منه شيء.`);
}

/**
 * The Mini App's «send» for a Sham model (docs/MODEL_CODE_BOUNDARY.md): the Mini App only routes; whether Sham may run, the task row, its thread and the run are decided here.
 * `run` carries the task out (the surface that shows files in Telegram is the bot's, so the caller provides it).
 */
export async function shamStartAppTask(a: { chatId: number; text: string; botId: string; modelId: string; tz?: string; db?: unknown; run: (variant: "v1" | "v2", mode: Record<string, unknown>, runId: string) => Promise<void> }): Promise<{ runId: string; queued: boolean }> {
  const P = await host();
  const g = await P.appTaskGate(a.chatId, a.modelId, a.tz, a.db);
  const runId = `sham-${a.chatId}-${Date.now().toString(36)}-${Math.random().toString(16).slice(2, 8)}`;
  // Tag the run with the chat's open thread so the Mini App's Sham chat can stream this run's text live (same `thread` op as Nova).
  const threadId = await P.threadId(a.chatId, g.variant, a.db);
  // A message sent while this thread's task works joins it (like the chat in Telegram); «توقف» stops it. A new thread starts another agent beside it.
  const working = await runningShamRun(a.chatId, g.variant, a.db as Db | undefined, String(threadId || ""));
  if (working) {
    if (isStopMessage(a.text)) { await stopRunningRun(a.chatId, working, a.db as Db | undefined); return { runId: working, queued: false }; }
    if (await addRunNote(working, a.text, a.db as Db | undefined)) {
      await P.task.event(working, "info", `📌 استلمت رسالتك أثناء العمل وأضفتها إلى المهمة: ${a.text.slice(0, 160)}`, a.db).catch(() => null);
      return { runId: working, queued: false };
    }
  }
  await P.startTask(a.chatId, { runId, variant: g.variant, title: a.text.slice(0, 200), botId: a.botId, threadId: threadId || undefined }, a.db);
  await P.task.event(runId, "info", `بدأت المهمة باستخدام ${a.modelId === "sham_v2" ? "شام v2" : "شام"}.`, a.db).catch(() => null);
  P.later(() => a.run(g.variant, g.mode, runId).catch(async (e) => {
    await P.task.event(runId, "failed", String((e as Error)?.message || e).slice(0, 300), a.db).catch(() => null);
    await P.task.status(runId, "failed", 0, a.db).catch(() => null);
  }));
  return { runId, queued: false };
}

// ---------------------------------------------------------------- media (a picture / a clip the user asked for)
/** The model's own one-line understanding for the progress message: Sham's Studio, a tiny text-only call (28 tokens, 3.5 s cap). */
/** Each model works through its OWN agent: Sham 1's decisions are made by its own code on its own host (sham1Agent.ts only runs the tools), Sham Pro's by its loop. */
async function agentRun(opts: Parameters<typeof shamAgentRun>[0]): Promise<ShamAgentResult> {
  // its own experience of a similar task goes above the request, and this task is remembered in turn (taskLessons.ts; one store per model)
  const { recordTask, withMemory } = await import("@/lib/taskLessons");
  const { chatId, modelId } = opts.ctx;
  const failed: string[] = [];
  const onStep: typeof opts.onStep = (e) => { if (e.type === "tool_end" && !e.ok) failed.push(e.name); opts.onStep?.(e); };
  const preferences = opts.resume?.length ? [] : await shamPreferences(opts.ctx).catch(() => []);
  const text = opts.resume?.length ? opts.text : await withMemory(chatId, modelId, opts.text, preferences);
  const result = await ownAgentRun({ ...opts, text, onStep });
  if (result.kind === "text" || result.kind === "ask") {
    await recordTask(chatId, modelId, { request: opts.text, used: result.used, failed, ok: !(result.kind === "text" && result.text === SHAM1_STUCK_LINE) });
  }
  return result;
}

async function ownAgentRun(opts: Parameters<typeof shamAgentRun>[0]): Promise<ShamAgentResult> {
  if (shamVariant.getStore() !== "v1") return shamAgentRun(opts);
  return sham1AgentRun({
    text: opts.text, budgetMs: opts.budgetMs, resume: opts.resume, continuable: opts.continuable, takeNotes: opts.takeNotes, shouldStop: opts.shouldStop, onStep: opts.onStep,
    offered: opts.tools.map((t) => t.function.name).filter((n) => SHAM1_CORE_TOOLS.has(n)),
    session: `${opts.ctx.chatId}:${opts.ctx.modelId}`,
    onHandoff: (h) => opts.onEvent?.("screen", handoffEvent(opts.ctx.modelId, h, "chat")),
    move: async (body, t) => (await shamSham1Move(body, t)) as Sham1Move | null,
    exec: (call) => shamRunTool(call, opts.ctx),
    needsOk: shamNeedsOk,
    sendFile: opts.ctx.sendFile ? async (name, bytes) => { await opts.ctx.sendFile!(name, bytes); } : undefined,
  });
}

export const shamUnderstandRequest = (text: string): (() => Promise<string | null>) => () => shamGenerate(understandingPrompt(text), 28, 3500);

/**
 * Sham / Sham v2: an explicit "generate a picture / a video of X" goes to the media route chosen in the owner's panel (Sham v2's own Studios) BEFORE the model:
 * 2026-10-28 the model answered "← sandbox_exec ثم sandbox_write_file" as text and nothing was made. The picture is sent alone (never the prompt as a caption).
 * true = handled; false = not such a request (the model's agent round runs as before).
 */
export async function shamMediaFastLane(s: ShamSurface, chatId: number, text: string, botId?: string): Promise<boolean> {
  const P = await host();
  const rawTest = P.isOwner(chatId) && process.env.MODEL_RAW_TEST_MODE !== "0";
  let intent = P.media.intent(text);
  if (!intent) {
    // A user may reply to our previous request for an image/video description with only the subject (for example: "حصان أبيض"). Reuse only the immediately
    // preceding turn in this Sham variant's own thread; never cross to Nova/other Sham.
    const memory = await loadChatMemory(chatId, text).catch(() => null);
    const previous = [...(memory?.history || [])].reverse().find((turn) => String(turn.a || "").trim());
    if (previous) intent = P.media.intent(text, { previousUser: previous.q, previousAssistant: previous.a });
  }
  if (!intent) return false;
  const variant = shamVariant.getStore() || "v1";
  const runId = `sham-${chatId}-${Date.now().toString(36)}`;
  await s.begin(text, shamUnderstandRequest(text));      // one message: the model's understanding + real progress; a failure is written into it, a picture / video is sent separately
  await P.startTask(chatId, { runId, variant, title: text.slice(0, 120), botId });
  await s.mediaAction(intent.kind);
  // The generation itself is a DURABLE job (shamMediaJobStep): a real CPU clip (minutes) never fitted the 60 s webhook, so it now runs across the
  // same signed continuation legs a long answer uses, and the Studio's own clip job id survives each handoff (owner 2026-11-05).
  await shamSaveRun({ chatId, botId: botId || "", runId, request: text, messages: [], leg: 0, variant, card: s.snapshot().card, mode: (shamModeCtx.getStore() || {}) as Record<string, unknown>,
    media: { kind: intent.kind, request: text, subject: intent.subject, model: variant, rawTest, seconds: intent.seconds, phase: "translate" } }).catch(() => null);
  const handoff = await shamKickNextLeg(botId || "", chatId, runId, 1);
  if (!handoff.ok) {
    const message = handoff.uncertain
      ? "تعذّر تأكيد بدء إنشاء الوسائط في الخلفية؛ قد يكون الطلب قد بدأ بالفعل. إذا لم يصلك الرد خلال دقيقة، أعد إرسال الطلب."
      : "تعذّر بدء إنشاء الوسائط في الخلفية، لذلك أوقفت الانتظار حتى لا تبقى الرسالة معلّقة. أعد إرسال طلبك.";
    await ev(runId, "failed", `Sham media handoff failed (${handoff.uncertain ? "unconfirmed" : "rejected"}): ${handoff.reason}`);
    await st(runId, "failed");
    await s.sayPlain(message);
    await saveChatTurn(chatId, text, message);
  }
  return true;
}

/** The user-visible line when a Sham media job did not produce a file. */
const shamMediaErrorText = (kind: "image" | "video", reply: ShamReplyT | null): string =>
  `تعذّر إنشاء ${kind === "image" ? "الصورة" : "المقطع"} هذه المرة. لم يُرسل شيء. أعد المحاولة بعد قليل.${reply?.text ? `\n\n🔧 السبب: ${String(reply.text).slice(0, 220)}` : ""}`;

/** ONE leg of a durable Sham media job (run.media): write the English prompt, start the clip's own Studio job, poll it, deliver the file.
 *  Out of leg time -> hand the job (with its Studio job id) to the next signed leg. Called from shamContinueRun. */
export async function shamMediaJobStep(s: ShamSurface, chatId: number, botId: string, run: ShamRun, job: ShamMediaJob, t0: number, budgetMs: number): Promise<void> {
  const P = await host();
  const runId = run.runId;
  const left = () => budgetMs - (Date.now() - t0);
  const save = () => shamSaveRun({ ...run, leg: run.leg + 1, media: job }).catch(() => null);
  const done = async (): Promise<void> => { await ev(runId, "done", ""); await st(runId, "done", 1); };
  const fail = async (msg: string, detail = ""): Promise<void> => {
    await ev(runId, "failed", detail || msg);
    await st(runId, "failed");
    await s.sayPlain(msg.slice(0, 3500));
    await saveChatTurn(chatId, job.request, msg);
  };
  const askForDescription = async (): Promise<void> => {
    const message = job.kind === "video" ? "ما المشهد الذي تريد أن يظهر في الفيديو؟" : "ما الذي تريد أن يظهر في الصورة؟";
    await ev(runId, "info", "بانتظار وصف المشهد من المستخدم.");
    await st(runId, "waiting");
    await s.sayPlain(message);
    await saveChatTurn(chatId, job.request, message);
  };
  // a handoff that cannot be confirmed must not leave the one message hanging
  const handoff = async (): Promise<void> => {
    const h = await shamKickNextLeg(botId, chatId, runId, run.leg + 1);
    if (h.ok) return;
    await fail(h.uncertain
      ? "تعذّر تأكيد استئناف إنشاء الوسائط في الخلفية؛ قد يكون قد بدأ بالفعل. إذا لم يصلك الرد خلال دقيقة، أعد إرسال الطلب."
      : "تعذّر استئناف إنشاء الوسائط في الخلفية، لذلك أوقفت الانتظار حتى لا تبقى الرسالة معلّقة. أعد إرسال طلبك.");
  };

  try {
    if (!(await P.task.isActive(runId))) return;                     // the user stopped the task: the media job stops too
    // 1) the English prompt (v1 reads the user's language as written; v2 needs English)
    if (job.phase === "translate") {
      let prompt: string | null = null;
      if (job.model === "v1") prompt = job.subject.trim().slice(0, 1800) || null;
      else if (/^[\x00-\x7f]+$/.test(job.subject)) prompt = P.media.cleanEnglishPrompt(job.subject);
      else {
        await s.tool("كتابة وصف إنجليزي للصورة");
        const t = await shamChatAuto(P.media.translateSystem + "\n\nRequest: " + job.request.slice(0, 300) + "\nEnglish prompt:", 90, 25000).catch(() => null);
        prompt = t?.type === "text" ? P.media.cleanEnglishPrompt(t.text || "") : null;
        await s.stepDone(Boolean(prompt));
        // the translation is a helper, not a gate: when it fails or times out (a busy Studio, live 2026-11-11: «قم بتوليد فديو فتاة ترقص» was answered with «ما المشهد…؟»)
        // the user's own words go to the model's own generator exactly as Sham v1 does; only an empty subject is asked about
        if (!prompt) prompt = job.subject.trim().slice(0, 1800) || null;
      }
      if (!prompt) { await askForDescription(); return; }
      const sp = P.media.splitAspect(prompt);
      if (!sp.prompt) { await askForDescription(); return; }
      job.prompt = sp.prompt;
      if (sp.aspect) job.aspect = sp.aspect;
      if (P.media.sexualMinor(job.request) || P.media.sexualMinor(job.prompt)) { await s.notice("لا أنشئ محتوى جنسيًا يخص القاصرين."); await st(runId, "failed"); return; }
      await ev(runId, "tool", `make_media ${job.kind}: ${job.prompt}`);
      job.phase = "generate";
      await save();
    }

    // 2) a clip on Sham v2's own video Studio starts its OWN background job (polled across legs); image / audio finish in one call
    if (job.phase === "generate") {
      await s.tool(stepLabel("make_media", { kind: job.kind }));
      // one Studio call (image / v1 media) is bounded by the leg so it is never killed mid-flight; too little time left -> the next leg runs it
      const single = { timeoutMs: Math.max(30000, left() - 5000), bypassContentHeuristics: job.rawTest, aspect: job.aspect, seconds: job.seconds };
      if (left() < 45000) { await save(); await handoff(); return; }
      const reply = await generateShamMediaThroughRoute(job.kind, job.prompt!, single);
      await s.stepDone(Boolean(reply.type === job.kind && reply.b64));
      if (reply.type === job.kind && reply.b64) {
        await s.sendMedia(job.kind, Buffer.from(String(reply.b64), "base64"));
        await saveChatTurn(chatId, job.request, job.kind === "image" ? "🖼️ أُرسلت الصورة." : "🎬 أُرسل المقطع.");
        await done();
      } else await fail(shamMediaErrorText(job.kind, reply));
      return;
    }

    // a clip job started by the retired external video Studio (phase "poll") can no longer be followed: say so plainly
    if (job.phase === "poll") { await fail("انتهى مسار الفيديو القديم. أعد طلب الفيديو."); return; }
  } catch (e) {
    await fail("تعذّر إنشاء الوسائط هذه المرة. أعد المحاولة بعد قليل.", String((e as Error)?.message || e).slice(0, 200));
  }
}

// ---------------------------------------------------------------- the next leg of a long task
const SHAM_LEGS = 6;                                   // v1 keeps its existing continuation ceiling
const SHAM_V2_LEGS = 12;                                // v2 can use up to roughly 48 minutes including the initial leg

/** The next leg of a long Sham task (called by /api/sham/continue, up to 300 s): the saved conversation goes on from where it stopped.
 *  `surfaceFor` builds the front's surface from the saved run (its progress message and live draft carry over). */
export async function shamContinueRun(surfaceFor: (run: ShamRun) => ShamSurface, chatId: number, botId: string, runId: string): Promise<void> {
  const P = await host();
  const run = await shamTakeRun(chatId, runId);
  if (!run) return;
  await shamCheckpoint(run).catch(() => null);
  await shamVariant.run(run.variant, () => shamModeCtx.run(run.mode as never, async () => {
    const s = surfaceFor(run);
    const stream = s.stream();
    if (stream) void stream.flush();
    let lastTouch = 0;
    const heartbeat = setInterval(() => {
      const n = Date.now();
      if (n - lastTouch >= 15000) { lastTouch = n; void P.task.touch(run.runId).catch(() => null); }
      void stream?.pulse();
      void s.typing();
    }, 4000);
    try {
      // a durable media request carries on in the same legs (its Studio job id is on the run), never through the model agent
      if (run.media) { await shamMediaJobStep(s, chatId, botId, run, run.media, Date.now(), 230000); return; }
      const first = !Array.isArray(run.messages) || run.messages.length === 0;
      if (first) {
        if (await shamMediaFastLane(s, chatId, run.request, botId)) {
          // Fast lane starts its own durable media run; close this chat run so it does not stay "running".
          await ev(run.runId, "info", "أُحيل الطلب إلى مسار الوسائط.");
          await st(run.runId, "done");
          return;
        }
        const mem = await loadChatMemory(chatId, run.request);
        await shamAgentAndSend(s, chatId, run.request, mem, botId, { runId: run.runId, leg: run.leg });
        return;
      }
      const ctx = await shamToolCtx(chatId, botId);
      ctx.sendFile = (name, bytes, caption) => s.sendFile(name, bytes, caption);      // send_file: a file from Sham's own VM goes to this chat
      await s.typing();
      const last = run.leg >= (run.variant === "v2" ? SHAM_V2_LEGS : SHAM_LEGS);
      const onEvent = run.runId ? (k: "tool" | "info" | "text" | "screen", t: string) => { void ev(run.runId, k, t); } : undefined;
      let streamed = false;
      let acc = stream?.text() || "";
      const onStepStream2 = stepStreamer(stream, () => Boolean(acc));
      const stepsSurf2 = s.steps(run.request);
      const onDelta = (t: string) => { streamed = true; acc += t; stream?.push(acc); void ev(run.runId, "text", t); };
      const onReplace = (t: string) => { streamed = true; acc = t; stream?.push(t); void ev(run.runId, "replace", t); };
      const r = await agentRun({ takeNotes: run.runId ? () => takeRunNotes(run.runId as string) : undefined, mediaAsked: (t) => P.mediaAsked(t), text: run.request, resume: run.messages as never, onEvent, onDelta, onReplace, onStep: (e) => { stepsSurf2.onStep?.(e); onStepStream2(e); }, queueNote: (n) => shamQueueNote(run.runId || "", n), ctx, tools: shamToolDefs(Boolean(ctx.githubToken), Boolean(ctx.connectors?.length)), budgetMs: 240000, askMs: 225000, maxSteps: 12, maxNew: shamReplyTokens(), mode: shamModeCtx.getStore(), continuable: !last, shouldStop: run.runId ? async () => P.draftStopped(chatId) || !(await P.task.isActive(run.runId!)) : undefined });
      if (run.runId && !(await P.task.isActive(run.runId))) return;
      if (!(await shamDeliver(s, chatId, r, run.request, botId, run.leg, run.runId, streamed))) {
        const why = P.isOwner(chatId) && shamLastFailure() ? `\n\n🔧 للمالك: ${shamLastFailure()}` : "";
        await s.notice(`تعذّر إكمال المهمة الآن (لم يجب شام في الوقت). أعد إرسال طلبك.${why}`);
      }
    } finally {
      clearInterval(heartbeat);
      await shamClearCheckpoint(run.runId, run.leg).catch(() => null);      // not reached when the server dies: that is what resumes it
    }
  }));
}

// ---------------------------------------------------------------- one chat message for a Sham model
/**
 * A text message to Sham in a chat: which path answers it is Sham's decision. Sham 1 answers through shamV1Reply (its own words, no tools); Sham Pro runs its agent as a durable
 * task (the webhook only hands it over). `claim` is false when Telegram re-delivered this very message (it is already being handled); `runHere` carries the first leg out in this
 * process when the hand-over to the next leg is refused. Silence is never the answer: a throw says so.
 */
export async function shamChatTurn(s: ShamSurface, chatId: number, text: string, botId: string | undefined, claim: () => Promise<boolean>, runHere: (runId: string) => Promise<unknown>): Promise<void> {
  const P = await host();
  try {
    const mem = await loadChatMemory(chatId, text);
    const variant = shamVariant.getStore() || "v1";
    s.trace(`sham-text variant=${variant}`);
    if (variant === "v2" || (await sham1AgentReady(P.isOwner(chatId)))) {
      s.trace("agent-on path (durable task)");
      if (!(await claim())) return;                          // Telegram re-delivered this very message (same update id): it is already being handled
      await shamResumeLost(chatId);                          // a task cut off by a server restart goes on first; this message then joins it
      // a task of this chat is working right now: the message joins it (shamSteer.ts) instead of starting a second task on the same single model host
      const working = await runningShamRun(chatId, variant);
      if (working && isStopMessage(text)) {
        await stopRunningRun(chatId, working);
        await s.sendChecked("⏹️ أوقفت المهمة الجارية.");
        return;
      }
      if (working && (await addRunNote(working, text))) {
        await s.sendChecked("📌 استلمت رسالتك أثناء العمل وأضفتها للمهمة الجارية. لإيقافها أرسل «توقف».");
        return;
      }
      // Off the 60 s webhook: save the task and hand it to /api/sham/continue (300 s, resumable run id); Telegram gets its answer at once.
      await shamStartDurableTask(s, chatId, text, botId, mem, runHere);
      return;
    }
    s.trace("v1-direct:start");
    await s.typing();
    const r = await shamV1Reply(text, mem, P.isOwner(chatId), 52000, (t) => s.trace(`v1 ${t}`));
    s.trace(`v1-direct:reply said=${r.said} len=${r.text.length}${r.media ? ` media=${r.media.type}` : ""}`);
    if (r.media) {                                         // the model's own picture / sound / video
      const delivered = await s.deliverReply(r.media);
      s.trace(`v1-direct:media sent=${delivered}`);
      return;
    }
    const sentOk = await s.sendChecked(r.text);
    s.trace(`v1-direct:sent ok=${sentOk}`);
    if (r.said) await saveChatTurn(chatId, text, r.text);
  } catch (error) {
    // Silence is the one answer Sham must never give: a throw anywhere above (memory, Studio call, a send) used to end the webhook with nothing in the chat.
    const why = String((error as Error)?.message || error).replace(/\s+/g, " ").trim().slice(0, 200);
    await s.notice(`⚠️ تعذّر على شام الرد على رسالتك الآن${why ? ` (${why})` : ""}. أعد إرسالها بعد قليل.`);
  }
}
