import { shamConfirmText, shamSavePending, shamSaveRun, type ShamRun } from "@/lib/shamExec";
import type { ShamAgentResult } from "@/lib/shamAgent";
import type { ShamReply } from "@/lib/shamStudio";
import { shamModeCtx, shamVariant } from "@/lib/shamStudio";
import { saveChatTurn } from "@/lib/shamThreads";
import { shamAdminNotice } from "@/lib/shamAdminNotice";
import { postShamContinuation } from "@/lib/shamContinuation";
import { shamVisibleOutput } from "@/lib/shamOutput";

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
}

/** Platform services a run needs (the task rows of the Mini App, the signed hand-over to the next leg). Implemented once, in shamHost.ts. */
export interface ShamRunHost {
  task: { event(runId: string, kind: string, text: string): Promise<void>; status(runId: string, status: string, steps?: number): Promise<void> };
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
