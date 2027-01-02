// Qalam's chat turn (owner t144u: Qalam must be connected to the bot like the other models, NOT open a separate test page).
// Both surfaces end here: the Telegram bot (coderSections) and the Mini App's send (through the starter registry, modelStarters.ts). It decides only where the words go:
// it calls Qalam's own server (qalam/serve/server.py via qalamHost.ts), keeps the turn in Qalam's OWN chat list (the shared thread tables under the variant "qalam",
// so Qalam's chats never mix with Sham's), and records the run in the task rows the Mini App's chat page streams ("… writing").
// It builds no prompt and never falls back to another model: when Qalam's host cannot answer, the user is told so.
import { prismaDb, type Db } from "@/lib/coderAuth";
import * as T from "@/lib/shamThreads";
import { historyWithFacts, loadMemory, saveTurn, scopeKey } from "@/lib/shamMemory";
import { qalamChat, type QalamAnswer } from "@/lib/qalamHost";
import { qalamToolsOn, qalamWithHands } from "@/lib/qalamHands";

export const QALAM_VARIANT = "qalam";
export const QALAM_SLOT = "qalam";

const sdb = (db?: Db) => (db || prismaDb) as unknown as Parameters<typeof T.currentThreadId>[2];
const tdb = (db?: Db) => (db || prismaDb) as unknown as Db;

/** The chat Qalam writes into: the open one, or a new one when there is none. */
export async function qalamActiveThread(chatId: number, db?: Db): Promise<string | null> {
  try { return await T.activeThreadId(chatId, QALAM_VARIANT, sdb(db)); } catch { return null; }
}

/** What the person sees when Qalam cannot answer: the truth, and nothing written by another model. */
export function qalamFailureText(r: Extract<QalamAnswer, { ok: false }>, ar = true): string {
  if (r.error.includes("does not hear recordings")) return ar ? "قلم لا يسمع التسجيلات بعد: تدريب سمعه لم يكتمل." : "Qalam does not hear recordings yet: its hearing is still in training.";
  if (r.error.includes("does not see pictures")) return ar ? "قلم لا يرى الصور بعد: تدريب رؤيته لم يكتمل." : "Qalam does not see pictures yet: its sight is still in training.";
  if (r.status === 429) return ar ? "⏳ قلم مشغول برسالة أخرى الآن. أعد الإرسال بعد قليل." : "⏳ Qalam is busy with another message. Send again shortly.";
  if (r.status === 401) return ar ? "⚠️ قلم: مفتاح الخادم غير متطابق." : "⚠️ Qalam: the host key does not match.";
  return ar ? `⚠️ تعذّر الوصول إلى خادم قلم الآن (${r.error}). لم يُرسل طلبك إلى أي نموذج آخر.` : `⚠️ Qalam's host cannot be reached right now (${r.error}). Your message was not sent to any other model.`;
}

export const QALAM_LOADING_NOTICE = "⏳ قلم يحمّل آخر نقطة تدريب…";

export type QalamTurnResult = { text: string; ok: boolean; step: number | null; totalMs: number; files?: { name: string; b64: string }[]; confirm?: { id: string; text: string } };

/** Runs Qalam's own server on `text` and records the answer in the run's task rows and in the chat. Never throws. */
export async function qalamAnswerTurn(a: { chatId: number; text: string; runId: string; threadId: string | null; db?: Db; image?: string; audio?: string; owner?: boolean }): Promise<QalamTurnResult> {
  const { taskEvent, taskStatus } = await import("@/lib/coderTasks");
  const db = a.db;
  const t0 = Date.now();
  const owner = a.owner ?? (await import("@/lib/coderAuth")).ownerIds().map(String).includes(String(a.chatId));          // Qalam lets its owner see it try what it has not passed yet
  let noticeTimer: ReturnType<typeof setTimeout> | null = setTimeout(() => { void taskEvent(a.runId, "info", QALAM_LOADING_NOTICE, db as never).catch(() => null); }, 6000);
  let r: QalamAnswer;
  const used: string[] = [], failed: string[] = [];
  try {
    // Qalam's own open chat so far: its server puts these turns in front of the message, the way its training shows a conversation
    const open = a.threadId || (await qalamActiveThread(a.chatId, db));
    const mem = open ? await loadMemory(a.chatId, a.text, sdb(db) as never, scopeKey(a.chatId, QALAM_VARIANT, open)).catch(() => null) : null;
    const { shamNeedsOk } = await import("@/lib/shamExec");
    r = qalamToolsOn() && !a.image && !a.audio                                                 // a picture question is answered from the picture, not with tools
      ? await qalamWithHands((await import("@/lib/taskLessons").then((L) => L.withMemory(a.chatId, "qalam", a.text))).slice(0, 4000), { owner, user: String(a.chatId), history: mem ? historyWithFacts(mem.history, mem.facts, a.text) || undefined : undefined }, {
          exec: async (name, args) => {
            used.push(name);
            const { qalamToolContext, shamRunTool } = await import("@/lib/shamExec");
            const call = { id: `q_${Date.now()}`, type: "function" as const, function: { name, arguments: JSON.stringify(args) } };
            const out = await shamRunTool(call as never, await qalamToolContext(a.chatId, undefined, sdb(db) as never));
            if (/^\s*error/i.test(out)) failed.push(name);
            return out;
          },
          needsOk: (name, args) => shamNeedsOk({ id: "q", type: "function", function: { name, arguments: JSON.stringify(args) } } as never),
          onTool: (name) => { void taskEvent(a.runId, "tool", name, tdb(db)).catch(() => null); },
        })
      : await qalamChat(a.text.slice(0, 4000), { image: a.image, audio: a.audio, owner, user: String(a.chatId), history: mem ? historyWithFacts(mem.history, mem.facts, a.text) || undefined : undefined }, globalThis.fetch);
  } catch (e) {
    r = { ok: false, status: 503, error: String((e as Error)?.message || e).slice(0, 160) };
  }
  if (noticeTimer) { clearTimeout(noticeTimer); noticeTimer = null; }
  const ok = r.ok;
  if (used.length) await (await import("@/lib/taskLessons")).recordTask(a.chatId, "qalam", { request: a.text, used, failed, ok });
  let confirm: { id: string; text: string } | undefined;
  const asked = r.ok ? (r as { confirm?: { name: string; args: Record<string, unknown> } }).confirm : undefined;
  if (asked) {
    const call = { id: `q_${Date.now()}`, type: "function" as const, function: { name: asked.name, arguments: JSON.stringify(asked.args) },
      qalam: { text: a.text.slice(0, 4000), stream: (r as { stream?: number[] }).stream || [] } };          // where the task goes on from after the tap
    const { shamSavePending, shamConfirmText } = await import("@/lib/shamExec");
    confirm = { id: await shamSavePending(a.chatId, call as never, sdb(db) as never), text: shamConfirmText(call as never, "قلم") };
  }
  const text = confirm ? confirm.text : r.ok ? (r.reply.trim() || (r.files ? "هذا ما صنعه قلم:" : "(قلم لم يُخرج كلمات)")) : qalamFailureText(r);
  try {
    if (r.ok) {
      await taskEvent(a.runId, "text", text, tdb(db));
      const handoff = (r as { handoff?: import("@/lib/computerHandoff").Handoff }).handoff;
      if (handoff) await taskEvent(a.runId, "screen", (await import("@/lib/computerHandoff")).handoffEvent("qalam", handoff, "chat"), tdb(db));
      await taskEvent(a.runId, "done", "", tdb(db));
      await taskStatus(a.runId, "done", 1, tdb(db));
    } else {
      await taskEvent(a.runId, "failed", text, tdb(db));
      await taskStatus(a.runId, "failed", 0, tdb(db));
    }
  } catch { /* the rows are a view; the Telegram reply below is the answer */ }
  // the turn goes into Qalam's own open chat (the one this run was tagged with)
  try {
    const thread = a.threadId || (await qalamActiveThread(a.chatId, db));
    if (thread && ok) {
      await saveTurn(a.chatId, a.text, text, sdb(db), scopeKey(a.chatId, QALAM_VARIANT, thread));
      await T.touchThread(a.chatId, QALAM_VARIANT, thread, a.text, text, sdb(db) as never);
    }
  } catch { /* history is best-effort; the answer is already delivered */ }
  return { text, ok, step: r.ok ? r.step : null, totalMs: r.ok ? r.totalMs : Date.now() - t0, ...(r.ok && r.files ? { files: r.files } : {}), ...(confirm ? { confirm } : {}) };
}

/** The files Qalam made go to the person's chat (the model made them; this only carries them). */
export async function qalamSendFiles(bot: { api: unknown }, chatId: number, files: { name: string; b64: string }[] | undefined): Promise<void> {
  if (!files?.length) return;
  const { InputFile } = await import("grammy");
  const api = bot.api as { sendDocument(c: number, f: unknown): Promise<unknown> };
  for (const f of files) await api.sendDocument(chatId, new InputFile(Buffer.from(f.b64, "base64"), f.name)).catch((e: unknown) => console.warn("qalam file not sent:", String((e as Error)?.message || e).slice(0, 120)));
}

/** The answer to the person's chat: plain, or with «نفّذ / ألغِ» when Qalam asked to write somewhere. */
export async function qalamSendAnswer(bot: { api: unknown }, chatId: number, r: QalamTurnResult, send: (text: string) => Promise<unknown>): Promise<void> {
  if (r.confirm) {
    const { InlineKeyboard } = await import("grammy");
    const api = bot.api as { sendMessage(c: number, t: string, o: unknown): Promise<unknown> };
    await api.sendMessage(chatId, r.confirm.text, { reply_markup: new InlineKeyboard().text("✅ نفّذ", `qlmok|${r.confirm.id}`).text("❌ ألغِ", `qlmno|${r.confirm.id}`) });
  } else await send(r.text);
  await qalamSendFiles(bot, chatId, r.files);
}

/** The tap on a write Qalam asked about: run it once (only for the chat that was asked), then Qalam goes on from its result; it may ask again. */
export async function qalamHandleApproval(bot: { api: unknown }, a: { chatId: number; kind: string; id: string; db?: Db }, edit: (text: string) => Promise<unknown>): Promise<void> {
  const E = await import("@/lib/shamExec");
  const call = (await E.shamTakePending(a.chatId, a.id, sdb(a.db) as never)) as unknown as { function: { name: string; arguments: string }; qalam?: { text: string; stream: number[] } } | null;
  if (!call?.qalam) { await edit("انتهت صلاحية هذا الطلب."); return; }
  if (a.kind !== "qlmok") { await edit("❌ ألغيتَ هذا الإجراء."); return; }
  const ctx = await E.qalamToolContext(a.chatId, undefined, sdb(a.db) as never);
  const out = await E.shamRunTool(call as never, ctx, true);
  const ok = !/^\s*error/i.test(out);
  await edit(`${ok ? "✅" : "⚠️"} ${out.slice(0, 1500)}`);
  if (!call.qalam.stream.length) return;
  const next = await qalamWithHands(call.qalam.text, { user: String(a.chatId), resume: { stream: call.qalam.stream, result: out.slice(0, 4000), ok } }, {
    needsOk: (name, args) => E.shamNeedsOk({ id: "q", type: "function", function: { name, arguments: JSON.stringify(args) } } as never),
    exec: async (name, args) => E.shamRunTool({ id: `q_${Date.now()}`, type: "function", function: { name, arguments: JSON.stringify(args) } } as never, ctx),
  });
  if (!next.ok) return;
  let confirm: { id: string; text: string } | undefined;
  if (next.confirm) {
    const again = { id: `q_${Date.now()}`, type: "function" as const, function: { name: next.confirm.name, arguments: JSON.stringify(next.confirm.args) }, qalam: { text: call.qalam.text, stream: next.stream || [] } };
    confirm = { id: await E.shamSavePending(a.chatId, again as never, sdb(a.db) as never), text: E.shamConfirmText(again as never, "قلم") };
  }
  const api = bot.api as { sendMessage(c: number, t: string): Promise<unknown> };
  await qalamSendAnswer(bot, a.chatId, { text: next.reply.trim() || "(قلم لم يُخرج كلمات)", ok: true, step: next.step, totalMs: next.totalMs, files: next.files, confirm }, (t) => api.sendMessage(a.chatId, t));
}

/** Opens the run row for one Qalam message (Mini App and Telegram alike) and tags it with Qalam's open chat so the chat page can stream it. */
export async function qalamBeginRun(chatId: number, text: string, botId: string | undefined, db?: Db): Promise<{ runId: string; threadId: string | null }> {
  const runId = `qalam-${chatId}-${Date.now().toString(36)}-${Math.random().toString(16).slice(2, 8)}`;
  const threadId = await qalamActiveThread(chatId, db);
  try {
    const { taskStart } = await import("@/lib/coderTasks");
    await taskStart(chatId, { runId, slot: QALAM_SLOT, source: "interactive", title: text.slice(0, 200), botId, threadId }, tdb(db));
  } catch { /* no row: the answer still arrives */ }
  return { runId, threadId };
}
