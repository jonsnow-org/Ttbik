import { shamConfirmText, shamRunTool, shamSavePending, shamSaveRun, shamTakePending, type ShamRun } from "@/lib/shamExec";
import type { ShamAgentResult, ShamStepEvent } from "@/lib/shamAgent";
import type { ShamReply } from "@/lib/shamStudio";
import { shamGenerateTldm, shamModeCtx, shamTldmCtx, shamTldmSession, shamVariant } from "@/lib/shamStudio";
import { saveChatTurn } from "@/lib/shamThreads";
import { shamAdminNotice } from "@/lib/shamAdminNotice";
import { postShamContinuation } from "@/lib/shamContinuation";
import { shamVisibleOutput } from "@/lib/shamOutput";
import { shamAgentRun, shamToolCtx, shamToolDefs } from "@/lib/shamAgent";
import type { loadMemory } from "@/lib/shamMemory";
import { shamReplyTokens, shamStudioEnabled } from "@/lib/shamStudio";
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
}
export interface ShamStream { push(text: string): void; flush(): void | Promise<void>; pulse(): void | Promise<void>; text(): string }
export interface ShamSteps { onStep?: (e: ShamStepEvent) => void; open?: () => void; flush?: () => Promise<void> }

/** Platform services a run needs (the task rows of the Mini App, the signed hand-over to the next leg). Implemented once, in shamHost.ts. */
export interface ShamRunHost {
  task: { event(runId: string, kind: string, text: string, db?: unknown): Promise<void>; status(runId: string, status: string, steps?: number, db?: unknown): Promise<void>; touch(runId: string): Promise<void>; isActive(runId: string): Promise<boolean> };
  /** open a task row for this run (the Mini App lists it); close the chat's own tasks that went silent for 15 minutes */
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

const ev = async (runId: string, kind: string, text: string): Promise<void> => { await (await host()).task.event(runId, kind, text).catch(() => null); };
const st = async (runId: string, status: string, steps?: number): Promise<void> => { await (await host()).task.status(runId, status, steps).catch(() => null); };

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
    const id = await shamSavePending(chatId, r.call);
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
  if (visible.blocked) out = visible.text;
  if (visible.toolPlan) {              // a tool plan written as the answer ("… ← sandbox_exec ثم sandbox_write_file") is not an answer: say so honestly
    if (runId) { await ev(runId, "failed", `the model wrote a tool plan as its answer: ${out.slice(0, 160)}`); await st(runId, "failed", r.steps); }
    await s.say(SHAM_TOOL_PLAN_NOTICE);
    return true;
  }
  if (runId) { if (!streamed) await ev(runId, "text", out); await ev(runId, "done", ""); await st(runId, "done", r.steps); }
  await s.deliverWords(out);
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
        if (!shamStudioEnabled()) throw new Error("Sham Studio is not configured (MODELSCOPE_API_TOKEN is missing).");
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
        if (variant === "v1") {
          // Sham 1's rebuilt path (2026-11-29), the same one Telegram uses: its own words, no agent loop, no tools
          stage = "generate with Sham 1 (direct path)";
          await ev(runId, "info", "جاري التوليد عبر استوديو شام فقط.");
          const one = await shamV1Reply(text, mem, P.isOwner(chatId), 52000, (t) => { void ev(runId, "info", `شام 1 — ${t}`); });
          if (!(await P.task.isActive(runId))) return;
          await ev(runId, "text", one.text);
          await ev(runId, "done", "");
          await st(runId, "done", 1);
          if (one.said) await saveChatTurn(chatId, text, one.text);
          return;
        }
        stage = "generate with selected Sham variant";
        await ev(runId, "info", `جاري التوليد عبر ${variant === "v2" ? "استوديو شام برو" : "استوديو شام"} فقط.`);
        const r = await shamAgentRun({ mediaAsked: (t) => P.mediaAsked(t), text, history: mem?.history, onEvent, onDelta, onReplace, onStep: () => undefined, queueNote: (n) => shamQueueNote(runId, n), ctx, tools: shamToolDefs(Boolean(ctx.githubToken), Boolean(ctx.connectors?.length)), budgetMs: variant === "v2" ? 170000 : 50000, askMs: variant === "v2" ? 150000 : 44000, maxNew: Math.min(shamReplyTokens(), variant === "v2" ? 768 : 160), mode: shamModeCtx.getStore(), continuable: true, shouldStop: async () => !(await P.task.isActive(runId)) });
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
    await P.closeStaleTasks(chatId);                                                  // only a task that has been silent for 15 minutes is closed; a live long task is left alone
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
    const r = await shamAgentRun({ mediaAsked: (t) => P.mediaAsked(t), text, history: mem?.history, resume: opts.resume as never, onEvent, onDelta, onReplace, onStep: steps.onStep, queueNote: (n) => shamQueueNote(runId, n), ctx, tools: shamToolDefs(Boolean(ctx.githubToken), Boolean(ctx.connectors?.length)), budgetMs: v2 ? (detailedReply ? 170000 : 125000) : (detailedReply ? 95000 : 50000), askMs: v2 ? (detailedReply ? 150000 : 110000) : (detailedReply ? 85000 : 44000), maxNew: Math.min(shamReplyTokens(), v2 ? (detailedReply ? 768 : 512) : (detailedReply ? 320 : 160)), mode: detailedReply ? { ...(shamModeCtx.getStore() || {}), auto: false } : shamModeCtx.getStore(), continuable: true, shouldStop: async () => P.draftStopped(chatId) || !(await P.task.isActive(runId)) });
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
  await P.startTask(a.chatId, { runId, variant: g.variant, title: a.text.slice(0, 200), botId: a.botId, threadId: threadId || undefined }, a.db);
  await P.task.event(runId, "info", `بدأت المهمة باستخدام ${a.modelId === "sham_v2" ? "شام v2" : "شام"}.`, a.db).catch(() => null);
  P.later(() => a.run(g.variant, g.mode, runId).catch(async (e) => {
    await P.task.event(runId, "failed", String((e as Error)?.message || e).slice(0, 300), a.db).catch(() => null);
    await P.task.status(runId, "failed", 0, a.db).catch(() => null);
  }));
  return { runId, queued: false };
}
