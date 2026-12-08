// Nova's media lane (images, clips, speech): the decision, the prompt and the durable job are Nova's own code. Where it is shown is the surface
// (src/lib/coderSurface.ts); nothing here knows Telegram. Moved out of coderSections.ts (docs/MODEL_CODE_BOUNDARY.md).
import { defaultModelId } from "@/lib/defaultModel";
import { randomUUID } from "crypto";
import type { Bot as BotRow } from "@prisma/client";
import { coderChatKey, tierFor, type Db } from "@/lib/coderAuth";
import { coderChat, coderJobResult, coderCancel, type CoderMessage, type CoderReply } from "@/lib/openCoderStudio";
import { requiresProgressCard } from "@/lib/modes";
import { queuePriority } from "@/lib/coderPlans";
import { stepLabel } from "@/lib/agentCard";
import { taskEvent, taskTouch, type TaskStatus } from "@/lib/coderTasks";
import { endRun, handOff, modelSessionChatKey, saveState, startChain, type ChatState, type Run } from "@/lib/coderSections";
import type { NovaSurface } from "@/lib/coderSurface";

export const MEDIA_LEG_MS = 240000;   // a media leg needs minutes (one Studio call); it runs in /api/coder/continue (300 s route), never the webhook

export function mediaPendingNote(kind: "image" | "video" | "audio"): string {
  return kind === "image" ? "⏳ أعمل على إنشاء الصورة الآن وسأرسلها هنا عند اكتمالها." : kind === "audio" ? "⏳ أعمل على إنشاء الصوت الآن وسأرسله هنا عند اكتماله." : "⏳ أعمل على إنشاء المقطع الآن وسأرسله هنا عند اكتماله.";
}

export async function mediaFastLane(S: NovaSurface, botRow: BotRow, chatId: number, st: ChatState, content: string, db: Db): Promise<boolean> {
  const selectedModel = st.model || defaultModelId();
  if (selectedModel === "sham" || selectedModel === "sham_v2") return false; // Sham uses its own handler and media route.
  const mf = await import("@/lib/coderMediaFast");
  // Nova's connected speech model is Piper TTS with one Arabic voice; it cannot compose or sing music.
  // Do not spend a queued LLM-routing call and then a second full chat call on a request it cannot serve.
  if (mf.isMusicGenerationRequest(content)) {
    const why = "مولّد الصوت المتصل حالياً يحوّل النص إلى كلام منطوق بصوت عربي واحد؛ ولا يملك أوزاناً لتوليد الغناء أو الموسيقى أو اختيار صوت فتاة. لم أبدأ مهمة انتظار ولم أرسل كلاماً عادياً بديلاً عن الغناء.";
    st.messages.push({ role: "user", content }, { role: "assistant", content: why });
    await saveState(chatId, st, db);
    await S.real.send(chatId, why);
    return true;
  }
  const lastOf = (role: "user" | "assistant") => { for (let i = st.messages.length - 1; i >= 0; i--) { const m = st.messages[i]; if (m.role === role && typeof m.content === "string") return m.content; } return ""; };
  const context = { previousUser: lastOf("user"), previousAssistant: lastOf("assistant") };
  if (!mf.mediaRouteNeeded(content, context)) return false;
  // the selected model itself decides (one short call on its own Studio, thinking off) and writes the generator prompt in the same call
  let routed = await routeMediaByModel(chatId, content, context);
  if (routed) routed = mf.reconcileRoute(routed, content, context);
  if (routed?.kind === "chat") return false;
  if (mf.sexualMinorRequest(content) || (routed && "prompt" in routed && mf.sexualMinorRequest(routed.prompt))) {
    const why = "لا أنشئ محتوى جنسيًا يخص القاصرين.";
    st.messages.push({ role: "user", content }, { role: "assistant", content: why });
    await saveState(chatId, st, db);
    await S.real.send(chatId, why);
    return true;
  }
  // the model did not answer in time: only an explicit "make a picture / video of X" still goes ahead (the same model writes its prompt in the job)
  const detected = mf.detectMediaIntent(content, context);
  if (!routed && !detected) return false;
  const kind: "image" | "video" | "audio" = routed ? routed.kind : detected!.kind;
  const prompt = routed && "prompt" in routed ? routed.prompt : undefined;
  const aspect = routed && routed.kind !== "audio" ? routed.aspect : undefined;
  const seconds = kind === "video" ? (routed && routed.kind === "video" ? routed.seconds : detected?.seconds ?? 10) : undefined;
  const subject = detected?.subject || content;
  // every model makes all three kinds on ITS OWN Studios (src/lib/modelMedia.ts); a model without its own generator says so: nothing is made elsewhere
  const mm = await import("@/lib/modelMedia");
  if (!mm.modelMediaConfigured(selectedModel, kind)) {
    const why = "لم يتم تجهيز مولّد " + (kind === "image" ? "صور" : kind === "audio" ? "صوت" : "فيديو") + " مستقل لنموذج " + mm.mediaModelName(selectedModel) + " بعد. لم أستخدم مولّد نموذج آخر ولم أنشئ بديلاً.";
    st.messages.push({ role: "user", content }, { role: "assistant", content: why });
    await saveState(chatId, st, db);
    await S.real.send(chatId, why);
    return true;
  }
  // The request is answered in the history right away (replaced by the real result when it ends): a message sent while the picture is still being made
  // must not see an unanswered picture request and "answer" it with "here is the picture" (owner's live test 2026-11-04: «مرحبا» got the media failure note).
  // The generation itself is a DURABLE job on the run (mediaJobStep): the router + a real clip never fitted the 60 s webhook, so it now runs across
  // continuation legs exactly like a long answer (owner 2026-11-05: media always failed in the bot while the same Studio passed the tests).
  const runId = randomUUID().slice(0, 12);
  st.messages.push({ role: "user", content }, { role: "assistant", content: mediaPendingNote(kind) });
  const init: Partial<Run> = {
    id: runId, source: "interactive", surface: "telegram", title: content.slice(0, 200),
    media: { kind, request: content, phase: "prompt", model: selectedModel, subject, prompt, aspect, seconds, reserved: false },
  };
  await startChain(botRow, chatId, st, init, db);
  await saveState(chatId, st, db);
  if (requiresProgressCard(content)) await S.openCard(chatId, st.run!, content, db);
  await saveState(chatId, st, db);
  await S.typing(chatId);
  const engine = selectedModel === "nova2" ? "nova2" : "coder";
  const legMs = Number(process.env.CODER_MEDIA_LEG_MS || 0) || MEDIA_LEG_MS;   // CODER_MEDIA_LEG_MS: how long one media leg may run before handing off (tests, tuning)
  S.launchDrive(botRow, chatId, st.run!.chain, db, legMs, engine);
  return true;
}


/** Asks the selected model (its own Studio pool, thinking off, one short line) whether the message asks for media now, and for the generator prompt.
 *  null = no answer in time / unreadable (the caller then decides conservatively).
 *  A HARD deadline (default 28 s) keeps this inside the 60 s Telegram webhook: the old worst case (35 s wait + 12 × 2.5 s poll ≈ 65 s) could be killed
 *  mid-flight on a busy Studio, which is exactly why a media request sometimes never started its job (owner 2026-11-05). */
async function routeMediaByModel(chatId: number, content: string, context: { previousUser?: string; previousAssistant?: string }, budgetMs = 28000): Promise<import("@/lib/coderMediaFast").RoutedMedia | null> {
  const mf = await import("@/lib/coderMediaFast");
  const messages: CoderMessage[] = [
    { role: "system", content: mf.MEDIA_ROUTER_SYSTEM },
    { role: "user", content: mf.mediaRouterInput(content, context) },
  ];
  const deadline = Date.now() + budgetMs;
  try {
    const o = await coderChat(messages, { maxTokens: 110, think: false, temperature: 0, waitS: 20, timeoutMs: Math.min(35000, budgetMs), tag: "media-route", affinity: coderChatKey(chatId), priority: await queuePriority(chatId) });
    let r: CoderReply | null | undefined = o?.reply;
    for (let i = 0; r?.type === "pending" && r.job && i < 12 && Date.now() < deadline; i++) {
      await new Promise((res) => setTimeout(res, Math.min(2500, Math.max(0, deadline - Date.now()))));
      r = (await coderJobResult(r.job, 0, 8000).catch(() => null))?.reply;
    }
    if (r?.type === "pending" && r.job) await coderCancel(r.job).catch(() => null);
    return r?.type === "done" ? mf.parseMediaRoute(r.text || "") : null;
  } catch { return null; }
}

async function englishMediaPrompt(subject: string, original: string, modelId = "coder", rawTest = false): Promise<string | null> {
  const mf = await import("@/lib/coderMediaFast");
  // test mode skips content rewriting, NEVER the translation: the picture models cannot read Arabic (an untranslated Arabic prompt gave unrelated pictures)
  if (/^[\x00-\x7f]+$/.test(subject)) return mf.cleanEnglishPrompt(subject);
  // The picture / video models read English only. The SELECTED model writes the prompt on its own Studio pool (owner 2026-11-04: no model
  // translates for another one; the old shared translator on another replica is gone). Used only when the router did not already write it.
  void modelId; void rawTest;
  const messages: CoderMessage[] = [
    { role: "system", content: mf.MEDIA_TRANSLATE_SYSTEM },
    { role: "user", content: original.slice(0, 300) },
  ];
  try {
    const o = await coderChat(messages, { maxTokens: 90, think: false, temperature: 0, waitS: 15, timeoutMs: 30000, tag: "media-prompt" });
    let r: CoderReply | null | undefined = o?.reply;
    for (let i = 0; r?.type === "pending" && r.job && i < 15; i++) {
      await new Promise((res) => setTimeout(res, 3000));
      r = (await coderJobResult(r.job, 0, 8000).catch(() => null))?.reply;
    }
    if (r?.type === "pending" && r.job) await coderCancel(r.job).catch(() => null);
    return r?.type === "done" ? mf.cleanEnglishPrompt(r.text || "") : null;
  } catch { return null; }
}


const MEDIA_KIND_AR = (kind: "image" | "video" | "audio"): string => (kind === "image" ? "الصورة" : kind === "audio" ? "الصوت" : "المقطع");
/** The user-visible line when a media job did not produce a file (never a model excuse; the Studio's own reason is in the parentheses). */
const mediaErrorText = (kind: "image" | "video" | "audio", media: { text?: string; reason?: string; type?: string } | null | undefined): string =>
  `تعذّر إنشاء ${MEDIA_KIND_AR(kind)} هذه المرة (${String(media?.text || media?.reason || media?.type || "لا رد من الاستوديو").slice(0, 180)}). لم يُرسل شيء ولم يُحسب من حصتك. لم أستخدم مولّد نموذج آخر.`;

/** The history's pending media line becomes the real outcome (the picture / clip / sound is the reply). */
function mediaFinishHistory(st: ChatState, kind: "image" | "video" | "audio", final: string): void {
  const pending = mediaPendingNote(kind);
  let at = -1;
  for (let i = st.messages.length - 1; i >= 0 && at < 0; i--) if (st.messages[i].role === "assistant" && st.messages[i].content === pending) at = i;
  if (at >= 0) st.messages[at] = { role: "assistant", content: final };
  else st.messages.push({ role: "assistant", content: final });
}


/**
 * One leg of a durable media job (run.media). The whole reason it exists: the prompt router (up to ~65 s) plus a real clip (minutes) never fitted the
 * 60 s Telegram webhook, so "make me a picture" always failed in the bot while the same Studio passed the tests (owner 2026-11-05). The job is stored on
 * the run and each leg does as much as its time allows (route -> prompt -> submit -> poll), then hands itself to /api/coder/continue until the file is sent.
 */
export async function mediaJobStep(S: NovaSurface, botRow: BotRow, chatId: number, st: ChatState, run: Run, db: Db, budgetMs: number, t0: number): Promise<void> {
  const m = run.media!;
  const kind = m.kind;
  const modelId = m.model || st.model || defaultModelId();
  const rawTest = tierFor(chatId) === "owner" && process.env.MODEL_RAW_TEST_MODE !== "0";
  const slot = run.slot || "";
  const left = () => budgetMs - (Date.now() - t0);
  const save = () => saveState(chatId, st, db, slot);
  const mq = await import("@/lib/coderMedia");

  const fail = async (say: string, status: TaskStatus = "failed"): Promise<void> => {
    if (m.reserved) { m.reserved = false; await mq.releaseMedia(chatId, kind, db).catch(() => null); }
    if (!(await S.cardSay(chatId, run, say))) await S.real.send(chatId, say);
    mediaFinishHistory(st, kind, say);
    await endRun(st, status, db, say, modelSessionChatKey(chatId));
    await save();
  };

  const deliver = async (b64: string): Promise<void> => {
    const buf = Buffer.from(b64, "base64");
    if (kind === "image") await S.real.sendPhoto(chatId, buf, modelId.replace(/[^a-z0-9_-]/gi, "") + ".png");   // no caption: the generator prompt is never shown (owner 2026-11-04)
    else if (kind === "video") await S.real.sendVideo(chatId, buf, "nova-video.mp4");
    else await S.real.sendAudio(chatId, buf, "nova.wav");
    const result = kind === "image" ? "🖼️ أُرسلت الصورة." : kind === "audio" ? "🎙️ أُرسل الصوت." : "🎬 أُرسل المقطع.";
    await S.cardDrop(chatId, run);
    mediaFinishHistory(st, kind, result);
    await endRun(st, "done", db, result, modelSessionChatKey(chatId));
    await save();
  };

  // 1) the daily quota is taken once, before any Studio call (owner is exempt; nothing is counted unless a file is delivered)
  if (!m.reserved) {
    const slotRes = await mq.reserveMedia(chatId, kind, db);
    if (!slotRes.ok) { await fail(mq.mediaQuotaMessage(slotRes)); return; }
    m.reserved = true;
    await save();
  }

  // 2) the prompt: written by the selected model in the routing call; if that call did not answer, the SAME model writes it now
  if (m.phase === "prompt") {
    await S.forRun(run).refreshCard(chatId, run, "prompt", `أكتب وصف ${MEDIA_KIND_AR(kind)}`);
    if (!m.prompt) {
      const mf = await import("@/lib/coderMediaFast");
      const written = kind === "audio"
        ? { prompt: m.subject || m.request, aspect: undefined as "wide" | "tall" | "square" | undefined }
        : mf.splitAspect(await englishMediaPrompt(m.subject || m.request, m.request, modelId, rawTest));
      if (!written.prompt) { await fail(`لم أفهم وصف ${kind === "video" ? "المقطع" : "الصورة"} بما يكفي لإنشائه. صِف ما تريد أن يظهر بكلمات أوضح؛ لم يُحسب شيء من حصتك.`); return; }
      m.prompt = written.prompt;
      if (written.aspect) m.aspect = written.aspect;
    }
    m.phase = "submit";
    await save();
    await taskEvent(run.id, "info", "🖼️ " + kind + ": " + m.prompt, db);
  }

  // 3) submit: a clip starts the Studio's OWN background job (so it can be polled across short legs); image / speech finish in one call
  if (m.phase === "submit") {
    await S.forRun(run).refreshCard(chatId, run, "make_media", stepLabel("make_media", { kind }));
    if (kind === "video") {
      const { novaVideoStart } = await import("@/lib/novaMedia");
      const { ownMediaBase } = await import("@/lib/modelMedia");
      const started = await novaVideoStart(m.prompt!, m.seconds ?? 10, { base: ownMediaBase(modelId) });
      if ("job" in started) { m.job = started.job; m.jobStarted = Date.now(); m.phase = "poll"; m.started ||= Date.now(); await save(); }
      else if (started.reason === "no_job_api") {
        // the Studio predates the background-job API: the old single call is the only way to make the clip (it cannot be resumed, so it is run once inside this leg)
        if (left() < 45000) { await save(); await handOff(botRow, chatId, run.chain, slot); return; }
        const raw: any = await (await import("@/lib/modelMedia")).makeModelMedia(modelId, kind, m.prompt!, { seconds: m.seconds ?? 10, raw: rawTest, timeoutMs: Math.max(30000, left() - 5000) });
        const { vetMedia } = await import("@/lib/mediaQuality");
        const media = (await vetMedia(raw, { bypassContentHeuristics: rawTest })) as any;
        if (media?.b64 && media.type === kind) { await deliver(String(media.b64)); return; }
        await fail(mediaErrorText(kind, media));
        return;
      } else { await fail(mediaErrorText(kind, started)); return; }
    } else {
      if (left() < 45000) { await save(); await handOff(botRow, chatId, run.chain, slot); return; }
      const raw: any = await (await import("@/lib/modelMedia")).makeModelMedia(modelId, kind, m.prompt!, { seconds: m.seconds ?? 10, aspect: m.aspect, raw: rawTest, timeoutMs: Math.max(30000, left() - 5000) });
      const { vetMedia } = await import("@/lib/mediaQuality");
      const media = (await vetMedia(raw, { bypassContentHeuristics: rawTest })) as any;
      if (media?.b64 && media.type === kind) { await deliver(String(media.b64)); return; }
      await fail(mediaErrorText(kind, media));
      return;
    }
  }

  // 4) poll the clip job until it is done, asking again after a cut (the clip keeps running on the Studio). Out of leg time -> hand off.
  if (m.phase === "poll") {
    const { novaVideoJob, videoJobCapMs } = await import("@/lib/novaMedia");
    const { ownMediaBase } = await import("@/lib/modelMedia");
    const base = ownMediaBase(modelId);
    m.started ||= Date.now();
    // The ceiling follows the clip's length: a 60/120 s clip needs ~210 s per 4 s pass plus start-up, so a fixed 40 min aborted long clips
    // that were still generating (the Studio's own budget is the same formula, capped at 2 h). The +10 min covers polling and delivery.
    const maxMs = videoJobCapMs(m.seconds ?? 10);
    for (;;) {
      if (left() < 9000) { await save(); await handOff(botRow, chatId, run.chain, slot); return; }
      if (Date.now() - m.started > maxMs) { await fail(`تجاوز إنشاء ${MEDIA_KIND_AR(kind)} الحد الأقصى للمدة. لم يُرسل شيء ولم يُحسب من حصتك.`); return; }
      const r = await novaVideoJob(m.job!, { base, waitS: 5, bypassContentHeuristics: rawTest });
      if (r.type === "video" && r.b64) { await deliver(String(r.b64)); return; }
      if (r.type === "error") {
        // the Studio restarted and lost the job: start it once more (the clip is minutes long, so one retry is worth it)
        if (r.reason === "studio_job_lost" && !m.retried) { m.retried = true; m.phase = "submit"; m.job = undefined; await save(); return; }
        await fail(mediaErrorText(kind, r));
        return;
      }
      await taskTouch(run.id, db);
      await save();                                     // keep the job id durable: a leg that dies must not lose the clip
      await new Promise((res) => setTimeout(res, 4000));
    }
  }
}
