/**
 * Nova's task loop (docs/MODEL_CODE_BOUNDARY.md, Nova step): one leg of Nova's run: read the saved state, run tools, poll the Studio, decide what to say, hand over to the
 * next leg. It never touches Telegram: everything it shows goes through the `NovaSurface` it is given (Telegram's implementation is in coderSections.ts; a Mini App task
 * gets the same surface with quiet output, and its task rows are the display).
 */
import { defaultModelId } from "@/lib/defaultModel";
import { randomUUID } from "crypto";
import type { Bot as BotRow } from "@prisma/client";
import { prismaDb, coderChatKey, tierFor, type Db } from "@/lib/coderAuth";
import { coderStudioUrls, agentsAllowedFor, currentEngineModel, coderChat, coderJobResult, coderCancel, recentStudioCalls, anyIdleStudio, coderFailureText, type CoderMessage, type CoderReply, type CoderOutcome } from "@/lib/openCoderStudio";
import { toModelImage, dropShownImages } from "@/lib/coderVision";
import { bankAdd } from "@/lib/coderBank";
import { resolveProfile, requiresProgressCard, isTaskContinuation } from "@/lib/modes";
import { dropStaleHarness } from "@/lib/coderFinishGate";
import { forcedMode, refreshForced } from "@/lib/modeForce";
import { windowFrom, researchQuestion, fallbackQueries, parseQueries, queryDraftPrompt, githubQuery, agentToolDefs, loadedGroups, toolGroups, coderSystemPrompt, coderToolsFor, githubClient, parseArgs, runTool, toolLabel, trimMessages, type Accuracy, type ToolCtx } from "@/lib/coderAgent";
import { afterCall, afterText, beforeCall, HARD_MAX_STEPS, logStall, stepsSinceProgress, newStallState, recoveryKnobs } from "@/lib/coderStall";
import { categoriesOf, evaluateCall, loadPrefs } from "@/lib/coderPrefs";
import { novaModelOf, modelSettings, tldmEnabled, isTldmModel } from "@/lib/coderModels";
import { bodyWorkedSinceUser, looksLikeTerminalTask, novaGenerateTldm, novaTldmSessionId, tldmTurnFrom, withNovaTldmModel } from "@/lib/novaTldm";
import { SECTIONS_MAX, parallelEnabled, parallelReport, studioWriter } from "@/lib/coderParallel";
import { ctxTokens, historyChars, noteStudioCtx } from "@/lib/coderContext";
import { fitReports, toolGroupsLazy, agentMaxSteps, maxParallelAgentsForStudios, AGENT_TIMEOUT_MS, agentsEnabled, agentToolAllowed, composeResults, normalizeTasks } from "@/lib/coderAgents";
import { addUsage, checkLimit, estimateTokens, queuePriority, type LimitCheck } from "@/lib/coderPlans";
import { fallbackSummary, needsSegment, summaryRequest } from "@/lib/coderSegments";
import { taskEvent, taskStatus } from "@/lib/coderTasks";
import { stepLabel, type Step } from "@/lib/agentCard";
import { collapseAdjacentDuplicateSentences, priorAssistantReplies, visibleNovaReply } from "@/lib/novaReplyGuard";
import { later } from "@/lib/coderRuntime";
import { draftStopped } from "@/lib/liveReply";
import type { NovaSurface } from "@/lib/coderSurface";
import { BUDGET_MS, BUSY_TEXT, LITE_ARABIC_NOTE, MAX_RETRIES, MODEL_LABEL_AR, PAR_READ, cancelAgents, cancelWarm, ciWaitMs, closeCard, contextOf, draftPhase, draftPulse, encryptionReady, endRun, handOff, jobStallMs, loadState, loadStateStrict, modelDisplayName, modelSessionChatKey, novaFirstByteWaitS, novaMemoryPrompt, novaSubmitTimeoutMs, onStall, outageMs, parentAllowCats, pollMs, pollTransient, prefillPollMs, progressDone, progressLine, progressNote, pushCard, queueMoveAfterMs, readingMs, ready, refreshCard, rememberLater, saveState, send, sendLimit, sendParts, startAgents, startSegment, toolCallKey, toolCtx, typing, userFailureText, withHeartbeat, withModelIdentity } from "@/lib/coderSections";
import type { ChatState, Run } from "@/lib/coderSections";

/** llama-server's HTTP 500 for a tool call whose arguments are not valid JSON. */
export const isToolParseError = (e: unknown): boolean => /Failed to parse tool call arguments|tool call arguments.*JSON/i.test(String(e || ""));
/** Each failed tool-call parse makes the next sampling hotter (+0.25, at most +0.5): the same prompt at the same temperature gave the same broken JSON. */
export const toolParseTempBump = (fails?: number): number => Math.min(0.5, 0.25 * Math.max(0, fails || 0));

export async function driveLoop(S: NovaSurface, botRow: BotRow, chatId: number, chain: string, db: Db = prismaDb, budgetMs = BUDGET_MS, slot = ""): Promise<void> {
  const t0 = Date.now();
  const left = () => budgetMs - (Date.now() - t0);
  let cached: CoderReply | null = null;                 // `chat` already answered within its wait: no extra poll
  for (;;) {
    let st: ChatState;
    try {
      st = await loadStateStrict(chatId, db, slot);
    } catch {
      // A transient pooler/DB error must not look like an empty conversation and silently kill the task.
      if (left() < 7000) { await handOff(botRow, chatId, chain, slot); return; }
      await new Promise((resolve) => setTimeout(resolve, Math.min(1200, Math.max(200, left() - 6000))));
      continue;
    }
    const run = st.run;
    if (!run || run.chain !== chain || run.pending || run.asking) return;
    // the live-draft Stop button (sendMessageDraft can_stop): the press arrives in its own update, this loop ends the task the same way /stop does
    if (run.surface !== "app" && draftStopped(chatId)) {
      await endRun(st, "stopped", db, "stopped from the live reply", modelSessionChatKey(chatId));
      st.inbox = [];
      await saveState(chatId, st, db, slot);
      return;
    }
    const io = S.forRun(run);
    run.stall = run.stall || newStallState();
    run.lease = Date.now();
    if (left() < 6000) {
      await saveState(chatId, st, db, slot);
      await handOff(botRow, chatId, chain, slot);
      return;
    }
    // a plain media request is its own durable job (route -> prompt -> submit -> poll), not a model chat step: it is carried across legs exactly like a long answer
    if (run.media) { await S.mediaJobStep(botRow, chatId, st, run, db, budgetMs, t0); return; }
    const ctx = await toolCtx(chatId, st, db, run, botRow.id);
    const github = Boolean(ctx.gh);

    // 0) sub-agents running for this run: wait for their reports (they are separate runs; this leg only polls their state rows)
    if (run.delegating) {
      const d = run.delegating;
      const kids = await Promise.all(d.slots.map((sl) => loadState(chatId, db, sl)));
      const finished = kids.map((k) => (k.agentResult && !k.run ? k.agentResult : undefined));
      const timedOut = Date.now() - d.at > AGENT_TIMEOUT_MS;
      if (finished.every(Boolean) || timedOut) {
        if (timedOut) await cancelAgents(chatId, d.slots, db);
        st.messages.push({ role: "tool", content: composeResults(await fitReports(d.titles.map((title, i) => ({ title, result: finished[i] })), async (t) => (await import("@/lib/coderMemory")).studioLlm(150000)([{ role: "user", content: `Condense this agent report to about half its length. Keep EVERY name, path, number, version, source and the whole NOT DONE and OUTPUT lines exactly; drop only repetition and filler. Keep the four labelled lines (JOB, DONE, NOT DONE, OUTPUT).\n\n${t}` }]))) + (d.omitted?.length ? `\n\nCapacity note: these requested tasks were not started to avoid overloading the available Nova Studios: ${d.omitted.join(", ")}.` : ""), tool_call_id: d.id, name: "delegate" });
        run.delegating = undefined;
        if (run.progress) run.progress.agents = undefined;
        await taskEvent(run.id, "info", `🧩 وصلت تقارير الوكلاء (${finished.filter(Boolean).length}/${d.slots.length})${timedOut ? " — انتهت المهلة" : ""}.`, db);
        await io.progressDone(chatId, run, finished.filter(Boolean).length ? [] : ["error: no agent report"]);
        await saveState(chatId, st, db, slot);
        continue;
      }
      if (Date.now() - (d.noted || d.at) > 60000) {
        d.noted = Date.now();
        await taskEvent(run.id, "info", `⏳ بانتظار الوكلاء: ${finished.filter(Boolean).length}/${d.slots.length} أنهوا.`, db);
        await saveState(chatId, st, db, slot);
      }
      // the card shows what each agent is really doing right now (its own last step), not a fixed "1 agent" line
      if (run.progress && run.progress.mode !== "answer") {
        const rows = kids.map((k, i) => {
          const steps = k.run?.progress?.steps || [];
          const last = steps[steps.length - 1];
          const state = finished[i] ? "✅ أنهى" : last ? `${last.t1 === undefined ? "▶️" : "·"} ${last.label}` : "⏳ يبدأ";
          return `🧩 ${d.titles[i].slice(0, 40)}: ${state}`.slice(0, 160);
        });
        if (rows.join("\n") !== (run.progress.agents || []).join("\n")) { run.progress.agents = rows; await io.pushCard(chatId, run, true); }
      }
      await io.typing(chatId);
      await io.draftPulse(chatId, run);
      await new Promise((res) => setTimeout(res, Math.max(200, Math.min(pollMs() * 2, 3000, left() - 7000))));
      continue;
    }

    // 1) tool calls waiting to run (after a confirmation, or the rest of a batch)
    if (run.queued?.length) {
      const [call, ...rest] = run.queued;
      if (process.env.CODER_TRACE_CALLS === "1") await taskEvent(run.id, "info", `🔎 ${call.function.name} ${String(call.function.arguments || "").slice(0, 300)}`, db);   // the raw call as the model made it (live probes only)
      if (run.agent && !agentToolAllowed(call.function.name, run.agentRole, run.agentDepth || 1, parseArgs(call))) {
        // an agent only uses its role's tools: enforced here, whatever the model asks for
        st.messages.push({ role: "tool", content: "DENIED: your role has no such tool. Use only the tools you were given, or write your report now.", tool_call_id: call.id, name: call.function.name });
        run.queued = rest;
        await saveState(chatId, st, db, slot);
        continue;
      }
      if (call.function.name === "delegate") {
        const requested = normalizeTasks(parseArgs(call), tierFor(chatId) === "owner", run.agent ? run.agentDepth || 1 : 0);
        const studioCount = coderStudioUrls().length;
        const maxAgents = agentsAllowedFor() ? maxParallelAgentsForStudios(studioCount, Boolean(run.agent)) : 0;
        const tasks = requested.slice(0, maxAgents);
        const omitted = requested.slice(tasks.length).map((t) => t.title);
        run.queued = rest;
        if (!agentsEnabled() || !tasks.length) {
          const why = !agentsEnabled()
            ? "error: sub-agents are switched off"
            : !requested.length
              ? "error: delegate needs tasks:[{title, task}] (1 to 5)"
              : !agentsAllowedFor()
                ? "error: this model works alone on its own Studio (no agents). Continue in this run with the tools already available."
              : studioCount < 2
                ? "error: parallel agents are disabled because fewer than two Nova Studios are configured. Continue in this run and use github_repo_audit, github_repo_scan, github_read_files, and independent read calls."
                : "error: there is no spare Studio capacity for a child agent at this level; continue with the tools already available.";
          st.messages.push({ role: "tool", content: why, tool_call_id: call.id, name: "delegate" });
          await saveState(chatId, st, db, slot);
          continue;
        }
        const slots = await S.startAgents(botRow, chatId, st, run, tasks, db);
        run.delegating = { id: call.id || "delegate", slots, titles: tasks.map((t) => t.title), omitted: omitted.length ? omitted : undefined, at: Date.now() };
        await io.progressLine(chatId, run, `تكليف ${tasks.length} ${tasks.length === 1 ? "وكيل" : "وكلاء"}: ${tasks.map((t) => t.title).join(" · ").slice(0, 100)}`);
        await taskEvent(run.id, "tool", `🧩 إطلاق ${tasks.length} وكيل حسب سعة ${studioCount} استوديو: ${tasks.map((t) => `${t.title} [${t.role}]`).join(" | ")}`, db);
        if (omitted.length) await taskEvent(run.id, "info", `لم تُطلق مهام إضافية لتجنّب ازدحام الاستوديوهات: ${omitted.join("، ")}`, db);
        await saveState(chatId, st, db, slot);
        continue;
      }
      if (call.function.name === "request_secret") {
        // the secret box: the task waits for the user to fill a masked field in the app (op secret_answer); the value never enters the chat, the history or the log
        const a = parseArgs(call);
        const { isSecretName } = await import("@/lib/secretVault");
        const nm = String(a.name || "").trim();
        if (!isSecretName(nm)) {
          st.messages.push({ role: "tool", content: "error: name must be letters, digits, - or _ (2-40 characters, starting with a letter)", tool_call_id: call.id || "rs", name: "request_secret" });
          continue;
        }
        const why = String(a.purpose || "").trim().slice(0, 300);
        run.queued = rest;
        run.asking = { id: call.id || "rs", name: "request_secret", question: why || nm, at: Date.now(), kind: "secret", secretName: nm };
        await io.closeCard(chatId, run, "🔐 بانتظار الخانة الآمنة.");
        await taskEvent(run.id, "confirm", `🔐 طلب سرّ باسم ${nm}${why ? `: ${why}` : ""} (القيمة لا تُسجَّل)`, db);
        await taskStatus(run.id, "waiting", run.step, db);
        await saveState(chatId, st, db, slot);
        await S.real.send(chatId, `🔐 ${why || nm}\n\nافتح التطبيق المصغر وأدخل القيمة في «الخانة الآمنة» (لا تكتبها هنا في المحادثة).`);
        return;
      }
      if (call.function.name === "computer_handoff" && !run.agent) {
        // the user takes over THIS model's own computer (sign-in, code, captcha): the task waits like ask_user; the Mini App opens the screen with the control bar
        const H = await import("@/lib/computerHandoff");
        const h = H.cleanHandoff(parseArgs(call));
        if (!h) {
          st.messages.push({ role: "tool", content: "error: give kind and a short reason (what the user should do on the screen)", tool_call_id: call.id || "handoff", name: "computer_handoff" });
          continue;
        }
        const modelId = st.model || defaultModelId();
        // the page is opened for the user by the code (one call instead of open + hand over): a failure is only noted, the user can still use the screen
        if (h.url) {
          const opened = await runTool({ id: `${call.id || "handoff"}_open`, type: "function", function: { name: "browser", arguments: JSON.stringify({ action: "open", url: h.url }) } }, ctx).catch((e) => `error: ${String((e as Error)?.message || e).slice(0, 120)}`);
          if (/^error/i.test(String(opened))) await taskEvent(run.id, "info", `⚠️ تعذّر فتح الصفحة للمستخدم: ${String(opened).slice(0, 160)}`, db);
        }
        run.queued = rest;
        run.asking = { id: call.id || "handoff", name: "computer_handoff", question: h.reason, at: Date.now(), kind: "handoff", handoff: h, model: modelId };
        await io.closeCard(chatId, run, `${H.handoffIcon(h.kind)} التحكم معك على الحاسوب.`);
        await taskEvent(run.id, "screen", H.handoffEvent(modelId, h, "run", slot), db);
        await taskEvent(run.id, "confirm", `${H.handoffIcon(h.kind)} تسليم الحاسوب للمستخدم: ${h.reason}`, db);
        await taskStatus(run.id, "waiting", run.step, db);
        await saveState(chatId, st, db, slot);
        await S.real.send(chatId, H.handoffChatText(h, modelId === "nova2" ? "نوفا 2" : "نوفا"));
        return;
      }
      if (call.function.name === "ask_user") {
        // not a tool that runs: the question goes to the chat and the task waits (without a time limit) for the user's answer
        const a = parseArgs(call);
        const q = String(a.question || "").trim().slice(0, 900) || "؟";
        const opts = (Array.isArray(a.options) ? a.options : []).map((x: unknown) => String(x).slice(0, 80)).filter(Boolean).slice(0, 6);
        run.queued = rest;
        run.asking = { id: call.id || "ask", name: "ask_user", question: q, at: Date.now() };
        await io.closeCard(chatId, run, "❓ بانتظار جوابك.");
        await taskEvent(run.id, "confirm", `❓ سؤال للمستخدم: ${q}`, db);
        await taskStatus(run.id, "waiting", run.step, db);
        await saveState(chatId, st, db, slot);
        await S.real.send(chatId, `❓ ${q}${opts.length ? `\n\n${opts.map((o: string, i: number) => `${i + 1}. ${o}`).join("\n")}` : ""}\n\nاكتب جوابك هنا وأكمل المهمة.`);
        return;
      }
      if ((call.function.name === "view_image" || call.function.name === "view_video" || call.function.name === "make_media") && (!run.agent || run.agentRole === "worker")) {
        // tools whose result is a picture the model is shown next (view_*), or a file made by Sham and sent to the chat (make_media): they need the chat, so they run here
        const a = parseArgs(call);
        let out = "";
        let shown: string[] = [];
        let from = "";
        try {
          if (call.function.name === "make_media") {
            run.mediaTried = (run.mediaTried || 0) + 1;
            const kind = ["image", "audio", "video"].includes(String(a.kind)) ? (String(a.kind) as "image" | "audio" | "video") : null;
            const prompt = String(a.prompt || "").trim().slice(0, 600);
            const modelId = st.model || defaultModelId();
            const rawTest = tierFor(chatId) === "owner" && process.env.MODEL_RAW_TEST_MODE !== "0";
            const { vetMedia } = await import("@/lib/mediaQuality");
            if (!kind || !prompt) out = "error: kind (image | audio | video) and prompt are required";
            else if (!(await import("@/lib/modelMedia")).modelMediaConfigured(modelId, kind)) {
              out = "error: this selected model has no dedicated " + kind + " generator configured yet. Nothing was sent to Nova or another model.";
            } else {
              const mq = await import("@/lib/coderMedia");
              const slot = await mq.reserveMedia(chatId, kind, db);
              if (!slot.ok) {
                await io.send(chatId, mq.mediaQuotaMessage(slot));
                out = "error: the user's daily " + kind + " quota is used up. Nothing was made.";
              } else {
                let delivered = false;
                try {
                  const mm = await import("@/lib/modelMedia");
                  const raw: any = await io.withHeartbeat(chatId, run, kind === "image" ? "جارٍ توليد صورة من أوزان النموذج المختار" : "جارٍ صنع " + kind, () =>
                    mm.makeModelMedia(modelId, kind, prompt, { timeoutMs: kind === "image" ? 420000 : kind === "video" ? 300000 : 240000, raw: rawTest }));
                  const media = (await vetMedia(raw, { bypassContentHeuristics: rawTest })) as any;
                                    if (media?.b64 && media.type === "image" && kind === "image") {
                    await S.real.sendPhoto(chatId, Buffer.from(media.b64, "base64"), modelId.replace(/[^a-z0-9_-]/gi, "") + ".png");   // no caption: the generator prompt is never shown (owner 2026-11-04)
                    out = "image generated by the selected model's own dedicated weight Studio and sent";
                  } else if (media?.b64 && media.type === "audio" && kind === "audio") {
                    await S.real.sendDocument(chatId, Buffer.from(media.b64, "base64"), "nova.wav");
                    out = "audio generated by the selected model's own media Studio and sent";
                  } else if (media?.b64 && media.type === "video" && kind === "video") {
                    await S.real.sendVideo(chatId, Buffer.from(media.b64, "base64"), "nova-video.mp4");
                    out = "video generated by the selected model's own media Studio and sent";
                  } else {
                    out = "error: " + String(media?.text || media?.reason || media?.type || "the selected generator returned no result").slice(0, 260) + ". Nothing was sent; no different model was used.";
                  }
                  delivered = !out.startsWith("error:");
                  if (delivered) run.mediaSent = (run.mediaSent || 0) + 1;   // a later "I sent the picture" is true only when this counter moved
                } finally {
                  if (!delivered) await mq.releaseMedia(chatId, kind, db);
                }
              }
            }
          } else {
            const { anyVisionStudio } = await import("@/lib/openCoderStudio");
            if (!(await anyVisionStudio())) out = "error: no vision-capable route is configured for reading this external picture.";
            else if (call.function.name === "view_image") {
              let bytes: Buffer | null = null;
              if (a.url) {
                const { safeGetBytes } = await import("@/lib/coderWeb");
                bytes = (await safeGetBytes(String(a.url))).bytes; from = String(a.url).slice(0, 160);
              } else if (a.path) {
                const { readSandboxFile } = await import("@/lib/coderSandbox");
                const f = await readSandboxFile({ chatKey: ctx.chatKey, runId: ctx.runId, githubToken: ctx.githubToken }, String(a.path), a.cwd ? String(a.cwd) : undefined);
                bytes = f?.bytes || null; from = f?.path || String(a.path);
              } else out = "error: give a url or a path";
              if (!out) { const img = bytes ? await toModelImage(bytes) : null; if (img) shown = [img]; else out = "error: that is not a picture I can read (or the file was not found)"; }
            } else {
              const n = Math.max(1, Math.min(6, Number(a.frames) || 4));
              const { runSandboxTool, readSandboxFile } = await import("@/lib/coderSandbox");
              const sc = { chatKey: ctx.chatKey, runId: ctx.runId, githubToken: ctx.githubToken };
              const file = String(a.path || "").replace(/'/g, "'\\''");
              const cmd = `command -v ffmpeg >/dev/null || { echo "NO_FFMPEG"; exit 3; }; mkdir -p /tmp/vf && rm -f /tmp/vf/f*.jpg; D=$(ffprobe -v error -show_entries format=duration -of csv=p=0 '${file}' 2>/dev/null || echo 4); for i in $(seq 1 ${n}); do T=$(python3 -c "print(max(0, float('$D'.strip() or 4) * ($i - 0.5) / ${n}))"); ffmpeg -loglevel error -y -ss $T -i '${file}' -frames:v 1 -vf scale=512:-2 /tmp/vf/f$i.jpg; done; ls /tmp/vf`;
              const r = (await runSandboxTool("sandbox_exec", { command: cmd, cwd: a.cwd }, sc)) || "";
              if (/NO_FFMPEG/.test(r)) out = "error: ffmpeg is not installed in the VM. Install it first with sandbox_exec (e.g. `sudo dnf install -y ffmpeg-free` or `pip install imageio-ffmpeg`), then call view_video again.";
              else {
                for (let i = 1; i <= n; i++) {
                  const f = await readSandboxFile(sc, `/tmp/vf/f${i}.jpg`);
                  const img = f ? await toModelImage(f.bytes, 512) : null;
                  if (img) shown.push(img);
                }
                from = String(a.path).slice(0, 160);
                if (!shown.length) out = `error: no frames could be taken from the video (${r.slice(0, 200)})`;
              }
            }
          }
        } catch (e) {
          out = `error: ${String((e as Error)?.message || e).slice(0, 240)}`;
        }
        await taskEvent(run.id, "tool", toolLabel(call), db);
        if (shown.length) {
          st.messages.push({ role: "tool", content: `${shown.length} picture${shown.length > 1 ? "s" : ""} from ${from} will be shown to you in the next message.`, tool_call_id: call.id, name: call.function.name });
          st.messages.push({ role: "user", content: `[the ${call.function.name === "view_video" ? "frames of the video" : "picture"} you asked to see: ${from}]`, images: shown });
        } else st.messages.push({ role: "tool", content: out, tool_call_id: call.id, name: call.function.name });
        run.queued = rest;
        await saveState(chatId, st, db, slot);
        continue;
      }
      if (call.function.name === "send_file" && (!run.agent || run.agentRole === "worker")) {
        // not a tool that runs in the VM: the file leaves the VM and goes to the user's chat as a document
        const a = parseArgs(call);
        let out: string;
        try {
          const { readSandboxFile } = await import("@/lib/coderSandbox");
          const f = await readSandboxFile({ chatKey: ctx.chatKey, runId: ctx.runId, githubToken: ctx.githubToken }, String(a.path || ""), a.cwd ? String(a.cwd) : undefined);
          if (!f) out = "error: the file was not found in the VM (check the path first, e.g. with sandbox_search)";
          else if (f.bytes.length > 45 * 1024 * 1024) out = "error: the file is too large for Telegram (45 MB at most)";
          else {
            await S.real.sendDocument(chatId, f.bytes, f.path.split("/").pop() || "file", a.caption ? String(a.caption).slice(0, 900) : undefined);
            out = `sent ${f.path} (${f.bytes.length} bytes) to the user`;
          }
        } catch (e) {
          out = `error: could not send the file: ${String((e as Error)?.message || e).slice(0, 200)}`;
        }
        await taskEvent(run.id, "tool", toolLabel(call), db);
        st.messages.push({ role: "tool", content: out, tool_call_id: call.id, name: "send_file" });
        run.queued = rest;
        await saveState(chatId, st, db, slot);
        continue;
      }
      const approvedKey = toolCallKey(call);
      const wasApproved = (run.approved || []).includes(approvedKey);
      const skip = wasApproved ? null : beforeCall(run.stall, call);
      if (skip) {
        // the same call yet again after a recovery: not run; the model gets its earlier result and must change course
        run.stall.level++;
        st.messages.push({ role: "tool", content: skip.skip, tool_call_id: call.id, name: call.function.name });
        await onStall({ pattern: "repeat_call", detail: `${call.function.name} skipped (identical call again)` }, run, chatId, ctx, db);
        run.queued = rest;
        await saveState(chatId, st, db, slot);
        continue;
      }
      // A one-time approval from the Mini App / Telegram is consumed here, in the background runner.
      // All unapproved calls still go through the normal permission policy.
      if (wasApproved) {
        run.approved = (run.approved || []).filter((key) => key !== approvedKey);
        const short = toolLabel(call).split("—")[0].trim().slice(0, 80) || "تنفيذ أداة";
        await taskEvent(run.id, "tool", toolLabel(call), db);
        await io.progressLine(chatId, run, stepLabel(call.function.name, call.function.arguments));
        const out = await io.withHeartbeat(chatId, run, `تنفيذ بعد الموافقة: ${short}`, () => runTool(call, ctx));
        await io.progressDone(chatId, run, [out]);
        st.messages.push({ role: "tool", content: out, tool_call_id: call.id, name: call.function.name });
        run.queued = rest;
        const seen = afterCall(run.stall, call, out, run.step);
        if (seen.stall) await onStall(seen.stall, run, chatId, ctx, db);
        if (seen.wait) run.waitUntil = Date.now() + ciWaitMs();
        await saveState(chatId, st, db, slot);
        continue;
      }
      // permissions: tier defaults + the user's own policy (coder_permission_prefs) + "allow for the rest of this task"
      const g = await evaluateCall(call, ctx.gh, ctx.tier, contextOf(run), await loadPrefs(chatId, db), [...new Set([...(run.allowCats || []), ...(await parentAllowCats(chatId, run, db))])]);
      if (g.action === "deny") {
        await taskEvent(run.id, "auto_denied", `${g.reason} — ${call.function.name}\n${g.summary}`, db);
        await io.send(chatId, `⛔ رُفض تلقائياً حسب إعداداتك: ${g.reason}\n${call.function.name}`);
        st.messages.push({ role: "tool", content: `DENIED by the user's standing policy (${g.denied.join(", ")}); it was NOT executed. Do not retry it; find another way or explain what is needed.`, tool_call_id: call.id, name: call.function.name });
        run.queued = rest;
        afterCall(run.stall, call, "denied", run.step);
        await saveState(chatId, st, db, slot);
        continue;
      }
      if (g.action === "ask" && run.agent && run.agentRole !== "worker") {
        // a reader / tester has no way to ask the user: what needs a confirmation is simply not allowed for it (a worker asks, below)
        st.messages.push({ role: "tool", content: `NOT PERMITTED: ${call.function.name} needs the user's confirmation, which a sub-agent cannot request. Skip it and report what you could not do.`, tool_call_id: call.id, name: call.function.name });
        run.queued = rest;
        await taskEvent(run.id, "auto_denied", `sub-agent: ${call.function.name} needs confirmation — refused`, db);
        await saveState(chatId, st, db, slot);
        continue;
      }
      if (g.action === "ask") {
        const nonce = randomUUID().slice(0, 6);
        run.pending = { calls: run.queued, reason: g.reason, summary: g.summary, nonce, categories: categoriesOf(g.ask), at: Date.now() };
        run.queued = [];
        await saveState(chatId, st, db, slot);
        await taskEvent(run.id, "confirm", `${g.reason} — ${call.function.name}\n${g.summary}`, db);
        await taskStatus(run.id, "waiting", run.step, db);
                const head = run.agent ? `🤖 وكيل «${(run.title || "").slice(0, 70)}» يطلب إذنك\n` : run.title && run.source !== "interactive" ? `⏰ ${run.title.slice(0, 80)}\n` : "";
        const m = await (run.agent ? S.real : io).sendConfirm(chatId, `${head}⚠️ يحتاج تأكيدك: ${g.reason}\n${call.function.name}\n${g.summary}`.slice(0, 3500), run.id, nonce);
        if (m && (m as any).message_id) {
          const again = await loadState(chatId, db, slot);
          if (again.run?.pending?.nonce === nonce) {
            again.run.pending.msgId = (m as any).message_id;
            await saveState(chatId, again, db, slot);
          }
        }
        return;
      }
      if (g.autoAllowed.length) await taskEvent(run.id, "auto_allowed", `${g.reason} — ${call.function.name}\n${g.summary}`, db);
      const short = toolLabel(call).split("—")[0].trim().slice(0, 80) || "تنفيذ أداة";
      await io.progressLine(chatId, run, stepLabel(call.function.name, call.function.arguments));
      await taskEvent(run.id, "tool", toolLabel(call), db);
      // Independent reads the model asked for in the same step (e.g. three files) run together instead of one after the other; each
      // one still passes the same checks (role, repeat guard, permissions). Writes and anything that needs a confirmation stay one by one.
      const batch = [call];
      if (PAR_READ.has(call.function.name) && process.env.CODER_PARALLEL_TOOLS !== "off") {
        const prefs = await loadPrefs(chatId, db);
        // One round of reads (a scan plus the files it points at) is the most common Nova step: running up to 6 of them
        // together saves several model steps, and each step costs the whole prompt again on a CPU Studio.
        const maxReads = Math.max(2, Math.min(8, Number(process.env.CODER_PARALLEL_READS) || 6));
        for (const nx of rest) {
          if (batch.length >= maxReads || !PAR_READ.has(nx.function.name)) break;
          if (run.agent && !agentToolAllowed(nx.function.name, run.agentRole, run.agentDepth || 1, parseArgs(nx))) break;
          if (beforeCall(run.stall, nx) || (run.approved || []).includes(toolCallKey(nx))) break;
          const gx = await evaluateCall(nx, ctx.gh, ctx.tier, contextOf(run), prefs, [...new Set([...(run.allowCats || []), ...(await parentAllowCats(chatId, run, db))])]);
          if (gx.action !== "run" || gx.autoAllowed.length) break;
          batch.push(nx);
        }
      }
      if (batch.length > 1) await taskEvent(run.id, "info", `⚡ ${batch.length} قراءات مستقلة بالتوازي`, db);
      for (const b of batch.slice(1)) await taskEvent(run.id, "tool", toolLabel(b), db);
      const outs = await io.withHeartbeat(chatId, run, `تنفيذ: ${short}${batch.length > 1 ? ` (+${batch.length - 1})` : ""}`, () => Promise.all(batch.map((b) => runTool(b, ctx))));
      run.queued = rest.slice(batch.length - 1);
      await io.progressDone(chatId, run, outs);
      for (let i = 0; i < batch.length; i++) {
        await bankAdd(run.id, ctx.chatKey || coderChatKey(`${chatId}:${ctx.modelId || currentEngineModel()}`), run.step, batch[i].function.name, toolLabel(batch[i]), outs[i], db);          // kept in full for recall()
        st.messages.push({ role: "tool", content: outs[i] + (i === batch.length - 1 ? progressNote(run) : ""), tool_call_id: batch[i].id, name: batch[i].function.name });
        const seen = afterCall(run.stall, batch[i], outs[i], run.step);
        if (seen.stall) await onStall(seen.stall, run, chatId, ctx, db);
        if (seen.wait) run.waitUntil = Date.now() + ciWaitMs();
      }
      await saveState(chatId, st, db, slot);
      continue;
    }

    // CI still running with nothing new: wait (inside this leg, or hand the wait to the next leg)
    if (run.waitUntil && run.waitUntil > Date.now()) {
      const ms = run.waitUntil - Date.now();
      if (ms > left() - 7000) {
        await saveState(chatId, st, db, slot);
        await new Promise((res) => setTimeout(res, Math.max(0, left() - 7000)));
        continue;
      }
      await io.typing(chatId);
      await io.draftPulse(chatId, run);
      await new Promise((res) => setTimeout(res, ms));
      continue;
    }

    // 2) a job on the Studio: poll it and send what is finished
    if (run.job) {
      const o = cached && cached.job === run.job ? { reply: cached } : await coderJobResult(run.job, 0, Math.min(10000, left() - 2000));
      cached = null;
      const r: CoderReply | null = o.reply;
      if (!r || r.type === "error" || r.type === "gone" || r.type === "cancelled") {
        if (run.compacting && r?.type !== "cancelled" && !(!r && pollTransient(o))) {
          run.job = undefined;                        // the summary job failed: the harness writes the summary itself
          run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
        run.logged = 0;
          await io.startSegment(chatId, st, run, "", db);
          await saveState(chatId, st, db, slot);
          continue;
        }
        if (!r && pollTransient(o)) {
          run.pollFailSince = run.pollFailSince || Date.now();
          if (Date.now() - run.pollFailSince > jobStallMs() && (run.goneRetries || 0) < 3) {
            // the server has not answered for minutes: it probably restarted and lost the job: ask again (same step)
            run.goneRetries = (run.goneRetries || 0) + 1;
            run.pollFailSince = undefined;
            run.job = undefined;
            run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
            run.logged = 0;
            await taskEvent(run.id, "info", `🔁 فُقد اتصال الخادم بالطلب؛ أعيد إرسال الخطوة (محاولة ${run.goneRetries}).`, db);
            await saveState(chatId, st, db, slot);
            continue;
          }
          await saveState(chatId, st, db, slot);
          await new Promise((res) => setTimeout(res, o.status === 429 ? Math.max(pollMs(), 8000) : pollMs()));      // a 429 (the hub's request limit) is answered with a longer pause, not more asks
          continue;                                   // a slow / flaky poll is not the end of the job
        }
        run.pollFailSince = undefined;
        // "cancelled" while the task is still alive is not the user's stop (a stop ends the task first): the Studio drops a job nobody polled for a while, e.g. while the
        // worker was replaced mid-step (measured: two server updates in 3 minutes ended a task as "stopped" by itself). The same step goes again, like a lost job.
        const droppedByStudio = r?.type === "cancelled" && (run.goneRetries || 0) < 3 && (await loadState(chatId, db, slot).catch(() => null))?.run?.id === run.id;
        if ((r?.type === "gone" || droppedByStudio) && (run.goneRetries || 0) < 3) {
          // the Studio restarted and no longer knows the job: the same step goes again (the history is intact)
          run.goneRetries = (run.goneRetries || 0) + 1;
          run.job = undefined;
          run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
          run.logged = 0;
          await taskEvent(run.id, "info", `🔁 ${droppedByStudio ? "الاستوديو أسقط الطلب بعد انقطاع المتابعة" : "خادم النموذج أُعيد تشغيله وفقد الطلب"}؛ أعيد إرسال الخطوة (محاولة ${run.goneRetries}).`, db);
          await saveState(chatId, st, db, slot);
          continue;
        }
        if (r?.type === "error" && (run.retries || 0) < MAX_RETRIES) {
          // e.g. the context overflowed: same step again with a smaller history, the task goes on
          run.retries = (run.retries || 0) + 1;
          // llama-server answers HTTP 500 "Failed to parse tool call arguments as JSON" when the model writes a broken tool call (live 2026-12-02, run 46859094646: the same step went out 5 times
          // unchanged and the task died). More context-halving cannot help: the next attempt samples hotter, and from the second failure on this ONE step goes out without tool schemas.
          const badToolJson = isToolParseError(r.error);
          if (badToolJson) { run.toolParseFails = (run.toolParseFails || 0) + 1; if (run.toolParseFails >= 2) run.dropToolsOnce = true; }
          else
          run.histChars = Math.max(12000, Math.floor((run.histChars || historyChars()) / 2));
          const over = /request \((\d+) tokens\) exceeds the available context size \((\d+) tokens\)|exceed_context_size_error/i.test(String(r.error || ""));
          if (over) {
            // The Studio's real context is smaller than the bot assumed (16,384 here): learn it so every budget follows, cut the history much harder, and
            // send this step WITHOUT the tool schemas (the 85 tool definitions are thousands of tokens that history trimming can never remove).
            const nCtx = Number(/\((\d+) tokens\)[^(]*$/.exec(String(r.error || ""))?.[1]) || Number(/"n_ctx":(\d+)/.exec(String(r.error || ""))?.[1]) || 0;
            if (nCtx >= 8192) noteStudioCtx("ctx-error", nCtx);
            const nPrompt = Number(/request \((\d+) tokens\)/.exec(String(r.error || ""))?.[1]) || Number(/"n_prompt_tokens":(\d+)/.exec(String(r.error || ""))?.[1]) || 0;
            if (nPrompt > nCtx && nCtx > 0) run.ctxOverBy = (run.ctxOverBy || 0) + (nPrompt - nCtx) + 512;   // the next attempt's tool budget shrinks by at least the overflow
            run.histChars = Math.max(6000, Math.floor((run.histChars || historyChars()) / 2));
            // ONE request can be longer than the whole window by itself (a Mini App task may be 12,000 characters: ~7,500 tokens of Arabic + the tool list + the
            // system text > 16,384). Halving the history cannot help there because trimMessages never splits a message, so the same request went out five times
            // (unit test «a prompt over the Studio's own window»). The newest turn is now read as its beginning and its end, and the chat is told so.
            run.cutTurn = Math.max(2000, Math.floor((run.histChars || 6000) * 0.8));
            // 2026-11-23: this used to set run.softSteps = run.step + 1, which withdrew the tools for the REST of the task and told the model «Step budget reached»:
            // live, Nova answered «الميزانية وصلت لحدها» and asked permission instead of working. Once the Studio's context is learned the small tool list applies by itself
            // (toolGroupsLazy); only when it could not be learned is this ONE step sent without tools.
            if (nCtx < 8192) run.dropToolsOnce = true;
          }
          run.job = undefined;
          run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
        run.logged = 0;
          await logStall({ run_id: run.id, chat_key: modelSessionChatKey(chatId), step: run.step, pattern: "repeat_error", level: run.stall.level, detail: `studio job error, retry ${run.retries}: ${(r.error || "").slice(0, 200)}` }, db);
          await saveState(chatId, st, db, slot);
          continue;
        }
        await io.closeCard(chatId, run, r?.type === "cancelled" ? "⏹️ أُوقفت المهمة." : "❌ توقفت المهمة بسبب خطأ من خادم النموذج.", true);
        await endRun(st, r?.type === "cancelled" ? "stopped" : "failed", db, r?.type === "cancelled" ? "cancelled" : coderFailureText(o), modelSessionChatKey(chatId));
        await saveState(chatId, st, db, slot);
        if (r?.type !== "cancelled") await io.send(chatId, userFailureText(o, chatId));
        return;
      }
      let text = String(r.text || "");
      if (r.type === "pending") {
        // Keep the Telegram progress card alive while Studio is in prompt prefill / queue and emits no tokens.
        if (Date.now() - (run.progressAt || 0) >= (Number(process.env.CODER_CARD_REFRESH_MS) || 5000)) {
          run.progressAt = Date.now();
          const pf = r.prefill && Number(r.prefill.total) > 0 ? Math.min(99, Math.floor((Number(r.prefill.processed || 0) / Number(r.prefill.total)) * 100)) : -1;
          const readDone = Boolean(r.prefill && Number(r.prefill.total) > 0 && Number(r.prefill.processed) >= Number(r.prefill.total));
          // only states the Studio itself reported: its model phase, its queue position, its reasoning counter, its prompt-reading progress, whether text is coming
          const [pkey, phase] = r.phase && r.phase !== "ready" ? ["prep", `جاري تجهيز النموذج (${r.phase})`] : r.queue_pos && r.queue_pos > 0 ? ["queue", `في الطابور، الترتيب ${r.queue_pos}`] : Number(r.reasoning_len || 0) > 0 && !r.total ? ["think", "جاري التفكير"] : Number(r.total || 0) > 0 || readDone ? ["write", "جاري الكتابة"] : pf >= 0 ? ["read", `جاري قراءة المهمة ${pf}%`] : ["wait", "في انتظار أول مخرجات النموذج"];
          if (run.surface === "app") await taskEvent(run.id, "info", `⏳ ${phase}`, db);
          // A plain chat answer shows NO status text («في الطابور…», «جاري قراءة المهمة…»): owner 2026-12-01, it answers by streaming only, like Sham Pro. The typing indicator stays; tasks (code, agents, media, fresh facts) keep their card.
          if (!run.progress?.msgId && requiresProgressCard(run.goal || "")) await io.draftPhase(chatId, run, phase);
          if (requiresProgressCard(run.goal || "") || run.progress?.msgId) {
            await io.refreshCard(chatId, run, pkey, phase);
          }
        }
        // once per job: how much of the prompt the Studio really had to read (the rest came from its cache) and on which Studio: the evidence for "does it read everything again?"
        if (r.prefill && Number(r.prefill.total) > 0 && run.pfLogged !== run.job) {
          run.pfLogged = run.job;
          const sn = Number(/^s(\d+)~/.exec(String(run.job))?.[1] || 0) + 1;
          await taskEvent(run.id, "info", `📊 الاستوديو ${sn}: يقرأ ${Number(r.prefill.total) - Number(r.prefill.cache || 0)} رمزاً جديداً من ${r.prefill.total} (${Number(r.prefill.cache || 0)} من ذاكرته).`, db);
        }
        // a Studio whose model server is in ERROR (not just loading) will not answer this job: with other Studios available the step goes to another one at once
        if (r.phase === "error" && coderStudioUrls().length > 1 && (run.stallRetries || 0) < 2) {
          await coderCancel(run.job).catch(() => null);
          run.stallRetries = (run.stallRetries || 0) + 1;
          run.job = undefined;
          run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
          run.logged = 0;
          await taskEvent(run.id, "info", "🔁 خادم النموذج هذا في حالة خطأ؛ أعيد إرسال الخطوة إلى استوديو آخر.", db);
          await saveState(chatId, st, db, slot);
          continue;
        }
        // A cold Studio (restarted, or another conversation took its slot) would read this whole prompt from zero: ~30-45 tokens/s, minutes of silence. The Studio's
        // first progress report says how much it must read; when that is a lot, the window restarts small (the latest request plus a few recent turns) and the step is sent again.
        if (r.prefill && !run.coldReset && Number(r.prefill.total) > 0 && Number(r.prefill.total) - Number(r.prefill.cache || 0) > (Number(process.env.CODER_COLD_MAX_TOKENS) || 5000)) {
          await coderCancel(run.job).catch(() => null);
          run.coldReset = true;
          st.winStart = windowFrom(st.messages, st.winStart || 0, 0, Number(process.env.CODER_RESET_CHARS) || 5000).start;
          run.job = undefined;
          run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
          run.logged = 0;
          await taskEvent(run.id, "info", `🧊 الاستوديو بارد: كان سيقرأ ${Number(r.prefill.total) - Number(r.prefill.cache || 0)} رمزاً من الصفر؛ أقصّر المحادثة وأعيد الإرسال.`, db);
          await saveState(chatId, st, db, slot);
          continue;
        }
        // the job's watchdog: any growth of its text or reasoning, a move in the queue or a model phase change counts as life
        const size = `${r.total || 0}|${Number((r as { reasoning_len?: number }).reasoning_len || 0)}|${r.queue_pos ?? ""}|${r.phase || ""}|${r.prefill?.processed ?? ""}`;   // reading the prompt counts as life
        if (r.queue_pos && r.queue_pos > 0 && !r.total && (!r.phase || r.phase === "ready") && (run.queueMoves || 0) < 3 && coderStudioUrls().length > 1 && Date.now() - (run.jobAt || run.jobMovedAt || 0) > queueMoveAfterMs(run) && await anyIdleStudio()) {   // one Studio only (Nova 2): nowhere else to go, cancelling would only send the step to the back of the same queue
          // Waiting in a Studio's queue while another Studio is idle (measured: 3+ minutes at "position 1" with four idle): the step is cancelled and sent again at once to an idle
          // Studio (about 1.5 s after the first poll shows the queue). Speed first: a cold read of a short prompt is seconds, waiting behind an unknown job was minutes.
          await coderCancel(run.job).catch(() => null);
          run.queueMoves = (run.queueMoves || 0) + 1;
          run.avoidHome = true;
          run.job = undefined;
          run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
          run.logged = 0;
          await taskEvent(run.id, "info", `🔀 الاستوديو مشغول بطلب آخر منذ ${Math.round((Date.now() - (run.jobAt || run.jobMovedAt || 0)) / 1000)} ث؛ أرسل الخطوة إلى استوديو آخر فارغ.`, db);
          await saveState(chatId, st, db, slot);
          continue;
        }
        if (!run.jobMovedAt || size !== run.jobSize) {
          run.jobSize = size;
          run.jobMovedAt = Date.now();
        } else if (Date.now() - run.jobMovedAt > Math.max(jobStallMs(), readingMs(run, r))) {
          const where = r.phase && r.phase !== "ready" ? `model ${r.phase}` : r.queue_pos && r.queue_pos > 0 ? `queued behind ${r.queue_pos}` : "no new output";
          await coderCancel(run.job).catch(() => null);
          await logStall({ run_id: run.id, chat_key: modelSessionChatKey(chatId), step: run.step, pattern: "repeat_error", level: run.stall.level, detail: `studio job stalled ${Math.round(jobStallMs() / 1000)}s (${where}); cancelled` }, db);
          if ((run.stallRetries || 0) < 2) {
            // a stuck generation is not the end of a long task: the same step goes again, twice at most
            run.stallRetries = (run.stallRetries || 0) + 1;
            run.job = undefined;
            run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
            run.logged = 0;
            await taskEvent(run.id, "info", `🔁 توقف الخادم عن الإخراج (${where})؛ أعيد إرسال الخطوة (محاولة ${run.stallRetries}).`, db);
            await saveState(chatId, st, db, slot);
            continue;
          }
          if (run.progress?.msgId) await io.editMessage(chatId, run.progress.msgId, `❌ توقفت المهمة بسبب عدم وصول أي تقدم من خادم النموذج.\nالسبب: ${where}\nيمكنك إعادة المحاولة أو فتح الطرفية لعرض السجلات.`).catch(() => null);
          await endRun(st, "failed", db, `studio job stalled (${where})`, modelSessionChatKey(chatId));
          await saveState(chatId, st, db, slot);
          await io.send(chatId, tierFor(chatId) === "owner" ? `⌛ أوقفت الطلب: خادم Nova AI بلا أي تقدّم منذ ${Math.round(jobStallMs() / 60000)} دقائق (${where}). أعد الإرسال بعد قليل.` : BUSY_TEXT);
          return;
        }
        if (!run.compacting) await io.sendParts(chatId, text, run, false, db);
        await saveState(chatId, st, db, slot);
        await io.typing(chatId);
        await io.draftPulse(chatId, run);
        // while the Studio is still reading the prompt nothing new can arrive for a long while: poll slowly (the ModelScope gateway answers 429 to a fast poller)
        await new Promise((res) => setTimeout(res, r.total ? pollMs() : prefillPollMs()));
        continue;
      }
      // done: metered in model tokens (plans are token-based): the Studio's own counts (llama.cpp timings) when it sends them,
      // else an estimate. Input = the larger of the processed prompt and the estimated full prompt (a cached prompt still counts).
      {
        const tm = (r as { timings?: { prompt_n?: number; predicted_n?: number } }).timings || {};
        const out = Number(tm.predicted_n) > 0 ? Number(tm.predicted_n) : estimateTokens(text + JSON.stringify(r.tool_calls || []));
        const inp = Math.max(Number(tm.prompt_n) || 0, run.promptEst || 0);
        await addUsage(chatId, "tokens", inp + out, db);
        run.promptEst = undefined;
      }
      if (run.compacting) {
        // the end-of-segment progress summary: memory, a fresh context, and the task goes on in the next segment
        run.job = undefined;
        run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
        run.logged = 0;
        await io.startSegment(chatId, st, run, text, db);
        await saveState(chatId, st, db, slot);
        continue;
      }
      run.stallRetries = 0; run.goneRetries = 0;
      let completedCalls = (r.tool_calls || []).filter((c) => c?.function?.name);
      if (!completedCalls.length && /<tool_call>|<function=/.test(text)) {      // the call came back as Qwen-XML text: run it (live 2026-11-15)
        const { rescueXmlToolCalls } = await import("@/lib/coderXmlToolCalls");
        const rescued = rescueXmlToolCalls(text);
        if (rescued.calls.length) { text = rescued.text; completedCalls = rescued.calls; await taskEvent(run.id, "info", "🩹 استدعاء أداة جاء كنص XML؛ نفّذته.", db); }
      }
      // Some Studio/model responses finish with neither text nor tool calls. Never report that as success:
      // retry once with a smaller prompt, then close the run with a useful error instead of a blank answer.
      if (!text.trim() && completedCalls.length === 0) {
        run.job = undefined;
        run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
        run.logged = 0;
        // With deeper thinking a small model sometimes writes its whole answer (or its tool call) inside the thinking part, which the server hands back as "no text":
        // the same step is asked again with thinking off, for the rest of this run, before anything else is tried.
        if ((modelSettings(st, novaModelOf(st.model)).think || run.stall.level >= 2) && !run.thinkOff) {
          run.thinkOff = true;
          await taskEvent(run.id, "info", "🔁 انتهت الخطوة بلا نص مع التفكير الأعمق؛ أعيدها بدونه.", db);
          await saveState(chatId, st, db, slot);
          continue;
        }
        if ((run.retries || 0) < 1) {
          run.retries = (run.retries || 0) + 1;
          run.histChars = Math.max(12000, Math.floor((run.histChars || historyChars()) / 2));
          run.promptEst = undefined;
          await logStall({ run_id: run.id, chat_key: modelSessionChatKey(chatId), step: run.step, pattern: "repeat_error", level: run.stall.level, detail: "Studio returned done with empty text and no tool calls; retrying once with smaller context" }, db);
          await saveState(chatId, st, db, slot);
          continue;
        }
        await logStall({ run_id: run.id, chat_key: modelSessionChatKey(chatId), step: run.step, pattern: "repeat_error", level: run.stall.level, detail: "Studio returned empty output twice; ending run as failed" }, db);
        await endRun(st, "failed", db, "empty model output after retry", modelSessionChatKey(chatId));
        await saveState(chatId, st, db, slot);
        await io.send(chatId, "⚠️ انتهى توليد النموذج بلا نص مرتين. لم أعتبر المهمة ناجحة؛ جرّب مرة أخرى بعد قليل، وسأحتفظ بسياق المحادثة.");
        return;
      }
      // the model only announced what it will do ("سأقوم الآن بالبحث...") and stopped: not an answer. The text is still sent (a streamed draft that is not finalised vanishes in Telegram); the model is then told to act now (twice at most).
      if (!completedCalls.length && !run.agent && (run.announceNudges || 0) < 2 && text.trim().length < 900 && /(?:سأقوم|سوف أقوم|سأبدأ|سأبحث|سأحاول|سأستخدم|لذلك،? سأ)|\b(?:I(?:'ll| will) (?:now )?(?:search|try|run|use|look)|Let me (?:search|try|look))/i.test(text) && !/[؟?]\s*$/.test(text.trim())) {
        run.announceNudges = (run.announceNudges || 0) + 1;
        // This path runs before the final-reply guard, so collapse duplicate blocks here too.
        const announcementText = collapseAdjacentDuplicateSentences(text);
        const announcementKey = announcementText.replace(/\s+/g, " ");
        if (announcementKey && announcementKey !== run.lastAnnouncement) {
          await io.sendParts(chatId, announcementText, run, true, db);
          st.messages.push({ role: "assistant", content: announcementText });
          run.lastAnnouncement = announcementKey;
        } else {
          await taskEvent(run.id, "info", "↩️ تم تجاهل إعلان مكرر؛ أُعيد توجيه النموذج إلى تنفيذ الأداة بدلاً من تكرار الرسالة.", db);
        }
        st.messages.push({ role: "user", content: "[harness] You only announced a plan and stopped. Do NOT announce: call the tool NOW, or, if the sources you already have are enough, write the final answer from them. Your previous announcement was already shown; never repeat it." });
        run.job = undefined; run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined; run.logged = 0;
        await saveState(chatId, st, db, slot);
        continue;
      }
      const calls = completedCalls;
      // Reply hygiene (Nova's own guard, like Sham 2's): a user-facing final answer (no tool call, not a sub-agent report) gets its adjacent
      // repeated blocks collapsed, and a reply copied from a previous turn or a raw status/inventory dump is replaced with an honest line
      // before it is shown or stored. The rewrite is skipped when it would drop text already streamed/committed this step (delivery is
      // offset-based): never lose shown text.
      // The owner's action request is the run's own goal plus their recent messages: a follow-up like «البوت هو @Slaselbot» carries no
      // action verb of its own but continues the action request (coderFinishGate.ts).
      let gateMod: typeof import("@/lib/coderFinishGate") | null = null;
      const gateOf = async () => (gateMod ||= await import("@/lib/coderFinishGate"));
      const ownerGoal = async (): Promise<string> => {
        if (tierFor(chatId) !== "owner" || run.agent) return "";
        const g = run.goal || "";
        const gate = await gateOf();
        if (gate.isChitChat(g) || gate.isQuestionLike(g)) return g;
        const recentOwner = st.messages.filter((m) => m.role === "user" && typeof m.content === "string" && !String(m.content).startsWith("[harness]")).slice(-6).map((m) => String(m.content)).join("\n");
        return [g, recentOwner].join("\n");
      };
      let blocked = false;
      if (!calls.length && !run.agent) {
        const vis = visibleNovaReply(text, priorAssistantReplies(st.messages));
        const shown = Math.max(run.botSent || 0, run.sent || 0, run.logged || 0);
        if (vis.text && (vis.blocked || vis.text.length >= shown)) {
          if (vis.blocked) {
            blocked = true;
            await taskEvent(run.id, "info", vis.blocked === "report" ? "استُبدل ردّ خام (تقرير/جرد) بردّ صادق." : "استُبدل ردّ مكرّر من دور سابق بردّ صادق.", db);
            run.botSent = 0; run.sent = 0; run.logged = 0;         // the honest line is delivered fresh instead of being swallowed by the offsets of the text it replaces
          }
          text = vis.text;
        }
      }
      // A blocked (copied) reply is not an answer to the owner's action request: the task goes back to work instead of showing the
      // engine's own «تعذّر تكوين جواب مناسب لهذه الرسالة» (live 2026-11-24: after the owner named the repository, Nova repeated
      // «سأبدأ الآن…» until the guard blocked it, the chat got that line three times and the task ended with nothing changed).
      if (blocked) {
        const gate = await gateOf();
        const goal = await ownerGoal();
        const nudge = gate.finishNudge(goal, gate.toolNamesIn(st.messages as never), text, run.nudges || 0, st.messages as never);
        if (nudge) {
          run.nudges = (run.nudges || 0) + 1;
          await taskEvent(run.id, "info", `↩️ ردّ مكرّر لم يُعرَض؛ أُعيد إلى التنفيذ — المحاولة ${run.nudges}.`, db);
          st.messages.push({ role: "user", content: nudge });
          run.job = undefined; run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined; run.logged = 0;
          await saveState(chatId, st, db, slot);
          continue;
        }
        const usedTools = gate.toolNamesIn(st.messages as never);
        if (gate.shouldRecoverBlockedAction(goal, usedTools, run.replyGuardRecoveries || 0, st.messages as never)) {
          run.replyGuardRecoveries = (run.replyGuardRecoveries || 0) + 1;
          run.stall.level++;
          await onStall(
            { pattern: "repeat_text", detail: "repeated final reply blocked after " + (run.nudges || 0) + " action nudges; recovery " + run.replyGuardRecoveries + "/" + gate.BLOCKED_REPLY_RECOVERIES },
            run, chatId, ctx, db,
          );
          // Keep the model's last attempt in context, but do not deliver another copy to the user.
          st.messages.push({ role: "assistant", content: text });
          await taskEvent(run.id, "info", "↩️ تكرر الرد دون تنفيذ؛ أُعيد تخطيط المهمة من الملفات والأدوات المتاحة — التعافي " + run.replyGuardRecoveries + "/" + gate.BLOCKED_REPLY_RECOVERIES + ".", db);
          run.job = undefined; run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined; run.logged = 0;
          await saveState(chatId, st, db, slot);
          continue;
        }
        text = gate.stalledActionNote(goal, usedTools, st.messages as never) || text;
      }
      await io.sendParts(chatId, text, run, true, db);
      st.messages.push(calls.length ? { role: "assistant", content: text, tool_calls: calls } : { role: "assistant", content: text });
      dropShownImages(st.messages);                        // a picture is shown to the model once; after its answer it is only a note
      run.job = undefined;
      run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
        run.logged = 0;
      run.retries = 0; run.toolParseFails = 0;
      run.avoidHome = false; run.queueMoves = 0;          // a finished step: the next one may go back to the Studio that holds the cache
      if (calls.length) {
        run.queued = calls;
        run.step++;
        const looped = afterText(run.stall, text, run.step);
        if (looped) await onStall(looped, run, chatId, ctx, db);
        if (stepsSinceProgress(run.stall, run.step) >= HARD_MAX_STEPS && tierFor(chatId) !== "owner") {   // the owner has no ceiling
          // the only stop: a stall safety net against runaway compute (CODER_HARD_MAX_STEPS model steps with no real progress — not total
          // steps, so a long task that keeps moving never reaches it). Not a pause — the task ends and says so.
          await logStall({ run_id: run.id, chat_key: modelSessionChatKey(chatId), step: run.step, pattern: "hard_ceiling", level: run.stall.level, detail: `${HARD_MAX_STEPS} steps without progress (CODER_HARD_MAX_STEPS), step ${run.step}` }, db);
          for (const c of calls) st.messages.push({ role: "tool", content: "[harness] Hard safety ceiling reached; the task was stopped here (not executed).", tool_call_id: c.id, name: c.function.name });
          await endRun(st, "ceiling", db, `hard ceiling ${HARD_MAX_STEPS}`, modelSessionChatKey(chatId));
          await saveState(chatId, st, db, slot);
          await io.send(chatId, tierFor(chatId) === "owner"
            ? `⛔ توقفت المهمة عند سقف الأمان: ${HARD_MAX_STEPS} خطوة متتالية بلا أي تقدّم حقيقي، لمنع استهلاك لا نهائي. اكتب «تابع» لأكمل من حيث توقفت.`
            : "⛔ توقفت المهمة لأنها دارت في حلقة بلا تقدّم. اكتب «تابع» لأكمل من حيث توقفت، أو وضّح لي المطلوب أكثر.");
          return;
        }
        await saveState(chatId, st, db, slot);
        continue;
      }
      if (!run.agent) {                                        // execution gate (coderFinishGate.ts): «…ونفّذه على حاسوبك» must not end with code shown and nothing run (any user)
        const xg = await import("@/lib/coderFinishGate");
        const xn = xg.execNudge(run.goal || "", xg.toolNamesIn(st.messages as never), text, run.nudges || 0);
        if (xn) {
          run.nudges = (run.nudges || 0) + 1;
          await taskEvent(run.id, "info", `↩️ طُلب التنفيذ على الحاسوب لكن الرد انتهى بلا أي أمر منفَّذ فأُعيد إلى التنفيذ — المحاولة ${run.nudges}.`, db);
          st.messages.push({ role: "user", content: xn });
          await saveState(chatId, st, db, slot);
          continue;
        }
      }
      if (tierFor(chatId) === "owner" && !run.agent) {         // owner finish gate (coderFinishGate.ts): an action request is not allowed to end with a menu and no change
        const gate = await gateOf();
        const nudge = gate.finishNudge(await ownerGoal(), gate.toolNamesIn(st.messages as never), text, run.nudges || 0, st.messages as never);
        if (nudge) {
          run.nudges = (run.nudges || 0) + 1;
          await taskEvent(run.id, "info", `↩️ انتهى الرد بلا أي تعديل فأُعيد إلى التنفيذ (المالك فوّض الطلب) — المحاولة ${run.nudges}.`, db);
          st.messages.push({ role: "user", content: nudge });
          await saveState(chatId, st, db, slot);
          continue;
        }
      }
      if (!text.trim()) await io.send(chatId, "⚠️ انتهى الرد بلا نص. قد يكون خادم البرمجة مشغولاً أو يعيد نتيجة فارغة. جرّب مرة أخرى بعد دقيقة، أو افتح التطبيق لرؤية السجلات.");
      if (st.inbox.length) {
        for (const m of st.inbox) st.messages.push({ role: "user", content: `[new message from the user while you were working]\n${m}` });
        st.inbox = [];
        await saveState(chatId, st, db, slot);
        continue;
      }
      // long-term memory: learned in quiet time from the saved thread (coderThreads.ts quietWork), never on the reply path
      if (!run.agent && (!encryptionReady() || run.slot || !st.threadId)) rememberLater(chatId, st.messages, run.id, st.repo, db, st);
      if (run.agent) st.agentResult = { status: "done", text: text.trim() || "(empty report)", at: Date.now() };
      else if (tierFor(chatId) === "owner" && !run.slot && st.mode !== "sham"
        && await import("@/lib/coderFinishGate").then((g) => g.worthALesson(run.goal || "", g.toolNamesIn(st.messages as never), st.messages as never))) {
        // the owner's successful runs become lessons for training another model (coderLessons.ts: owner only, secrets drop the whole run)
        const snap = [...st.messages], id = run.id, steps = run.step;
        later(() => import("@/lib/coderLessons").then((m) => m.recordLessonStatus(id, steps, snap, db)).then((r) => taskEvent(id, "info", r === "saved" ? "📚 حُفظ درس هذه المهمة للتدريب." : `📚 لم يُحفظ الدرس: ${r}`, db)).then(() => undefined).catch(() => undefined));
      }
      await endRun(st, "done", db, "✓", modelSessionChatKey(chatId));
      await saveState(chatId, st, db, slot);
      return;
    }

    // 3) nothing running. A long task whose context grew large first closes its segment: the model writes a progress summary
    // (no tools), it is kept as task memory and becomes the whole context of the next segment (coderSegments.ts).
    if (run.compacting || needsSegment(st.messages, run)) {
      run.compacting = true;
      // The summary the harness writes from what the tools returned (coderSegments.fallbackSummary) costs no model call; the model's own summary cost 4 minutes of CPU on a live task
      // (2026-10-25: 6:53 -> 6:57 writing it). The model's version stays available with CODER_SEGMENT_MODEL_SUMMARY=on.
      if ((process.env.CODER_SEGMENT_MODEL_SUMMARY || "").toLowerCase() !== "on") {
        await io.startSegment(chatId, st, run, "", db);
        await saveState(chatId, st, db, slot);
        continue;
      }
      const sumMsgs: CoderMessage[] = [{ role: "system", content: "You are the coding agent pausing at a context checkpoint. Write the progress summary you are asked for, nothing else." }, ...trimMessages(st.messages, run.histChars), summaryRequest(run.goal || "", run.segment || 1)];
      const waitS = Math.max(1, Math.min(20, Math.floor((left() - 12000) / 1000)));
      const o = await coderChat(sumMsgs, { tag: "summary", think: false, temperature: 0.3, waitS, timeoutMs: waitS * 1000 + 9000 });
      if (o.reply?.job) {
        run.job = o.reply.job;
        run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
        run.logged = 0;
        run.jobAt = run.jobMovedAt = Date.now();
        run.jobSize = "";
        if (o.reply.type !== "pending") cached = o.reply;
      } else await io.startSegment(chatId, st, run, "", db);
      await saveState(chatId, st, db, slot);
      continue;
    }
    // ask the model for the next step (messages that came in meanwhile join the conversation now)
    if (st.inbox.length) {
      for (const m of st.inbox) st.messages.push({ role: "user", content: `[new message from the user while you were working]\n${m}` });
      st.inbox = [];
    }
    if (run.recovery) {
      st.messages.push({ role: "user", content: run.recovery });       // the reflection / re-plan step after a detected loop
      run.recovery = undefined;
    }
    // A plain "go and find out" request does not need the small model to plan searches one slow step at a time (it loops on broad queries,
    // 30+ minutes): the harness runs ONE deep research first, and the model's first step already has the sources to write the report from.
    if (!run.prefetched && !run.agent && run.step === 0 && run.source === "interactive" && !run.slot && process.env.CODER_RESEARCH_FASTPATH !== "off") {
      run.prefetched = true;
      const q = researchQuestion(run.goal || String([...st.messages].reverse().find((m) => m.role === "user")?.content || ""));
      if (q) {
        // the request's own words ("go and search for…") make poor search queries: the model drafts 4 focused ones first (a short call), keywords as the fallback
        const drafted = parseQueries(await import("@/lib/coderMemory").then((m) => m.studioLlm(75000)(queryDraftPrompt(q))).catch(() => ""));
        const queries = (drafted.length ? drafted : fallbackQueries(q)).slice(0, 6);
        await taskEvent(run.id, "info", `🔎 استعلامات البحث: ${queries.join(" | ")}`, db);
        const call = { id: "pre_research", type: "function" as const, function: { name: "deep_research", arguments: JSON.stringify({ question: q, ...(queries.length ? { queries } : {}) }) } };
        await io.progressLine(chatId, run, stepLabel("deep_research", call.function.arguments));
        await taskEvent(run.id, "tool", toolLabel(call), db);
        const out = await io.withHeartbeat(chatId, run, "بحث معمّق", () => runTool(call, ctx));
        await io.progressDone(chatId, run, [out]);
        st.messages.push({ role: "assistant", content: "", tool_calls: [call] }, { role: "tool", content: out, tool_call_id: call.id, name: "deep_research" });
        // "search GitHub" requests: the engine also asks GitHub itself (repositories by stars) and reads the top READMEs, so the report names real projects
        let ghFound = 0;
        if (/github|جيتهوب|جيت هاب|git hub/i.test(q)) {
          const pub: ToolCtx = ctx.gh ? ctx : { ...ctx, gh: githubClient("") };      // public repositories need no token (read only)
          const lists: string[] = [];
          for (const qq of queries.slice(0, 3)) lists.push(await runTool({ id: "pre_gh", type: "function", function: { name: "github_search_repos", arguments: JSON.stringify({ query: githubQuery(qq), sort: "stars" }) } }, pub));
          const repos = [...new Set(lists.join("\n").split("\n").map((l) => /^([\w.-]+\/[\w.-]+) ★/.exec(l)?.[1] || "").filter(Boolean))].slice(0, 3);
          const readmes: string[] = [];
          for (const r of repos) {
            const t = await runTool({ id: "pre_rd", type: "function", function: { name: "github_read_file", arguments: JSON.stringify({ repo: r, path: "README.md" }) } }, pub);
            if (!/^error/.test(t)) readmes.push(`## ${r} README (start)\n${t.slice(0, 1500)}`);
          }
          ghFound = repos.length;
          const text = `GitHub repository search:\n${lists.join("\n") || "(none)"}${readmes.length ? `\n\n${readmes.join("\n\n")}` : ""}`;
          await taskEvent(run.id, "tool", `🔭 بحث عن مستودعات: ${repos.join(", ") || "لا نتائج"}`, db);
          st.messages.push({ role: "assistant", content: "", tool_calls: [{ id: "pre_gh", type: "function" as const, function: { name: "github_search_repos", arguments: JSON.stringify({ query: queries[0] || q, sort: "stars" }) } }] }, { role: "tool", content: text, tool_call_id: "pre_gh", name: "github_search_repos" });
        }
        const thin = !ghFound && out.length < 700 || /no (?:usable )?sources|لم يُعثر/i.test(out.slice(0, 400));

        // Several Studios and real sources: the independent SECTIONS of the report are written at the same time, one per Studio (coderParallel.ts), instead of one Studio writing it all
        if (!thin && (!st.model || st.model === "coder") && parallelEnabled(coderStudioUrls().length)) {
          await taskEvent(run.id, "info", `✍️ [سجل داخلي] كتابة التقرير بالتوازي: ${Math.min(coderStudioUrls().length, SECTIONS_MAX)} أقسام.`, db);
          const srcText = st.messages.filter((m) => m.role === "tool").map((m) => String(m.content || "")).join("\n\n");
          const pr = await io.withHeartbeat(chatId, run, "كتابة التقرير", () => parallelReport({ request: q, queries, sources: srcText, lang: st.lang === "en" ? "en" : "ar", write: studioWriter(`${chatId}:${run.id}`) }));
          if (pr) {
            st.messages.push({ role: "assistant", content: pr.text });
            await io.sendParts(chatId, pr.text, run, true, db);
            await taskEvent(run.id, "info", `✍️ [سجل داخلي] كُتب التقرير من ${pr.sections} أقسام بالتوازي.`, db);
            if (!encryptionReady() || run.slot || !st.threadId) rememberLater(chatId, st.messages, run.id, st.repo, db, st);
            if (tierFor(chatId) === "owner" && !run.slot && st.mode !== "sham") {
              const snap = [...st.messages], id = run.id, steps = run.step;
              later(() => import("@/lib/coderLessons").then((mm) => mm.recordLessonStatus(id, steps, snap, db)).then((r) => taskEvent(id, "info", r === "saved" ? "📚 حُفظ درس هذه المهمة للتدريب." : `📚 لم يُحفظ الدرس: ${r}`, db)).then(() => undefined).catch(() => undefined));
            }
            await endRun(st, "done", db, "✓", coderChatKey(chatId));
            await saveState(chatId, st, db, slot);
            return;
          }
        }
        st.messages.push({ role: "user", content: thin
          ? "[harness] The research above found little or nothing. Do NOT invent names or facts. Run at most two precise web_search queries, then answer only from what they return; if still nothing, say plainly what you could not find."
          : "[harness] The research above was already run for you. Write the final answer / report NOW from these sources (cite them by number, in the user's language). Use only what the sources say; if they are not enough, say exactly what is missing; at most one more search." });
        run.softSteps = 6;                                                 // a research task ends in a few steps, not in half an hour
        await saveState(chatId, st, db, slot);
      }
    }
    // A task must always END with a report. Owner 2026-11-12: Nova read a repository for about 5 hours and never gave a clear report. After a wall-clock budget
    // (CODER_TASK_WRAP_MIN, default 30 min; 0 = off) the next step is the last: tools are withdrawn and the model writes the report from what it has read,
    // saying what is missing; the user can then ask it to continue. Agents keep their own step budgets.
    const wrapMs = (Number(process.env.CODER_TASK_WRAP_MIN ?? 30) || 0) * 60000;
    if (wrapMs > 0 && !run.agent && !run.softSteps && run.step > 0 && Date.now() - (run.startedAt || Date.now()) > wrapMs) {
      run.softSteps = run.step + 1;
      await taskEvent(run.id, "info", "⏱️ انتهت ميزانية الوقت للمهمة؛ الخطوة التالية هي كتابة التقرير بما تمّت قراءته.");
    }
    const softLast = Boolean(run.softSteps && run.step >= run.softSteps - 1);
    if (softLast && !run.softWarned) {
      run.softWarned = true;
      st.messages.push({ role: "user", content: "[harness] Step budget reached: no more tools. Write the final report now from what you have, and say what is still missing." });
    }
    {
      // plan limits per model step: steps and model tokens (rolling week; the owner has none). Reached = the task ends gracefully.
      const lim = (await checkLimit(chatId, "steps", 1, db)) as LimitCheck;
      const limT = lim.ok ? await checkLimit(chatId, "tokens", 1, db) : lim;
      const hit = !lim.ok ? lim : !limT.ok ? limT : null;
      if (hit) {
        await endRun(st, "limited", db, `plan limit: ${hit.metric}`, modelSessionChatKey(chatId));
        await saveState(chatId, st, db, slot);
        await io.sendLimit(chatId, hit, st.tz, run.title && run.slot ? `${run.title}: ` : "");
        return;
      }
    }
    const knobs = recoveryKnobs(run.stall);
    if (run.memory === undefined) {
      // relevant long-term memories, once per task (keyword + recency + repo scope)
      run.memory = await novaMemoryPrompt(chatId, st, run.goal || "", db);
    }
    const connected = (novaModelOf(st.model) || currentEngineModel()) === "nova2" ? [] : await import("@/lib/coderConnectors").then((m) => m.connectedIds(chatId, db)).catch(() => [] as string[]);
    const nset = modelSettings(st, novaModelOf(st.model));                  // this model's OWN thinking / speed / media switches
    const accuracy: Accuracy = nset.accuracy;
    // ONE mode system (src/lib/modes.ts): the request's class and the user's mode / Auto decide thinking, answer cap, temperature and the short "lite" path. The class is decided once per task.
    await refreshForced(db).catch(() => null);
    const lastUser = [...st.messages].reverse().find((m) => m.role === "user" && !String(m.content).startsWith("[harness]"));
    const prof = resolveProfile({ model: "nova", pref: accuracy, auto: nset.auto, thinkSwitch: nset.think, policy: nset.policy, text: run.goal || String(lastUser?.content || ""), klass: run.agent ? "agentic" : run.klass, force: forcedMode(novaModelOf(st.model)) });
    run.klass = prof.klass;
    if (run.agent && run.step >= agentMaxSteps(run.agentRole) - 1 && !run.agentWarned) {
      run.agentWarned = true;
      st.messages.push({ role: "user", content: "[harness] This is your LAST step: do not call tools any more. Write the final report now from what you found." });
    }
    const agentLast = Boolean(run.agent && run.step >= agentMaxSteps(run.agentRole) - 1);
    // The model server reuses its prompt cache only while the START of the prompt is byte-identical (measured: one changed line in the system
    // message = the whole conversation read again, 77 s for 3k tokens; same start + new messages = 4 s). So the system message is the same text every
    // time, and what varies (date, memories, default repo, notes) rides on the task's own request message, stamped once when the task starts.
    if (!run.ctxStamped) {
      let k = st.messages.length - 1;
      while (k >= 0 && !(st.messages[k].role === "user" && !String(st.messages[k].content).startsWith("[harness]"))) k--;
      const ctxText = [`Current date (UTC): ${new Date().toISOString().slice(0, 10)}.`, prof.note, run.memory || "", st.repo ? `Default repository for this user: ${st.repo}` : "", st.notes ? `Your notes so far:\n${st.notes}` : ""].filter(Boolean).join("\n");
      if (k >= 0 && ctxText) (st.messages[k] as { ctx?: string }).ctx = `[context for this request]\n${ctxText}`;
      run.ctxStamped = true;
    }
    // After an overflow, a single oversized turn is shortened to its head and its tail (with a visible marker) instead of being sent again unchanged.
    const fitTurn = (msgs: CoderMessage[]): CoderMessage[] => {
      if (!run.cutTurn) return msgs;
      const k = [...msgs].reverse().findIndex((m) => m.role === "user" && !String(m.content).startsWith("[harness]"));
      if (k < 0) return msgs;
      const idx = msgs.length - 1 - k;
      const text = String(msgs[idx].content || "");
      if (text.length <= run.cutTurn) return msgs;
      const head = Math.ceil(run.cutTurn * 0.6), tail = Math.max(0, run.cutTurn - head);
      const out = msgs.slice();
      out[idx] = { ...msgs[idx], content: text.slice(0, head) + `\n\n[…] ${text.length - run.cutTurn} حرفاً من هذه الرسالة لم تُقرأ: الطلب أطول من نافذة النموذج.\n\n` + (tail ? text.slice(-tail) : "") };
      if (!run.cutNotice) {
        run.cutNotice = true;
        void taskEvent(run.id, "info", `✂️ رسالتك أطول من نافذة النموذج؛ قرأتُ أوّلها وآخرها (${run.cutTurn} حرفاً) وما بينهما لم يُقرأ.`, db);
      }
      return out;
    };
    const histOf = (): CoderMessage[] => {
      if (run.histChars) return fitTurn(trimMessages(st.messages, run.histChars));                  // after a context overflow: the old hard cut
      const w = windowFrom(st.messages, st.winStart || 0, historyChars(), Number(process.env.CODER_RESET_CHARS) || 5000);
      st.winStart = w.start;
      return fitTurn(w.msgs);
    };
    const wireOf = (m: CoderMessage): CoderMessage => (m.role === "user" && m.ctx ? { role: "user", content: `${m.content}\n\n${m.ctx}` } : m);
    const messages: CoderMessage[] = [{ role: "system", content: withModelIdentity(coderSystemPrompt({ github, owner: tierFor(chatId) === "owner", connectors: connected, agent: run.agent ? (st.lang === "en" ? "en" : "ar") : undefined, agentRole: run.agentRole, agentDepth: run.agentDepth, notes: "", date: false }), novaModelOf(st.model)) }, ...dropStaleHarness(histOf()).map(wireOf)];
    // greetings / thanks (class "trivial"): the short system text, no tool list and only the plain conversation, so the reply comes in seconds instead of reading ~9k tokens of tools.
    // Only on the first step of a task, never while a question is pending, and never when the last assistant turn was a tool call or a question.
    const lite = prof.lite && run.step === 0 && !run.agent && !run.asking && !run.pending && !isTaskContinuation(st.messages as never);
    if (lite) {
      const plain0 = messages.slice(1).filter((m) => (m.role === "user" || m.role === "assistant") && !((m as { tool_calls?: unknown[] }).tool_calls || []).length && String(m.content || "").trim() && !String(m.content).startsWith("[harness]"));  // the WHOLE (stably windowed) conversation: a sliding last-6 window changed the start of the prompt every turn, so the Studio re-read the entire history each time (live 2026-11-30: 1231 of 1461 tokens re-read at ~4 tokens/s)
      // A chat answer never needs the whole conversation: a 5,898-token history was read cold at ~4 tokens/s (live 2026-12-01: «كيف تجري الأمور» waited ~25 minutes). The lite window is SMALL and STABLE:
      // it keeps its start (so the Studio's cache still holds the prefix) until it outgrows CODER_LITE_MAX_CHARS, then jumps forward to the last CODER_LITE_RESET_CHARS (always the latest turn whole).
      const liteW = windowFrom(plain0, st.liteStart || 0, Number(process.env.CODER_LITE_MAX_CHARS) || 3000, Number(process.env.CODER_LITE_RESET_CHARS) || 1200);
      st.liteStart = liteW.start;
      const plain = liteW.msgs;
      // one fixed example pair (same text every time, so the Studio caches it): a small model answered «من انت» by repeating the question (live, 2026-11-04)
      const who = modelDisplayName(novaModelOf(st.model));
      // the one-shot example is ONLY for a greeting / "who are you": a small model copied its identity answer to "capital of Egypt" and "capital of Syria" (live task suite 2026-11-12)
      const askedWho = /(?:من\s+(?:أنت|انت)|مرحب|أهلا|اهلا|السلام|who are you|^\s*(?:hi|hello|hey)\b)/i.test(String([...plain].reverse().find((m) => m.role === "user")?.content || ""));
      const example: CoderMessage[] = prof.klass === "trivial" && askedWho ? [{ role: "user", content: "من أنت؟" }, { role: "assistant", content: `أنا ${who}${who === "Nova AI" ? "" : " على منصة Sham AI"}. أكتب الكود وأصنع الصور والفيديو والصوت وأعمل على GitHub وعلى حاسوبي الخاص. كيف أساعدك؟` }] : [];
      // the language rule is explicit: a small model answered the Arabic «من انت» in English (live 2026-11-04). Two fixed texts (Arabic / other), so the cache still holds.
      const lastUserText = String([...plain].reverse().find((m) => m.role === "user")?.content || "");
      const arabic = /[\u0600-\u06FF]/.test(lastUserText);
      const langRule = arabic ? "\nThe user writes Arabic: reply in Arabic only (Arabic letters), never in English." : "";
      // the rule in the system text alone was not enough: a live small model still greeted «مرحبا» in English (2026-11-11). The same short note on the user's own turn
      // (a copy for this call only; the saved conversation is not changed) is the last thing the model reads.
      const lastUserIdx = plain.map((m) => m.role).lastIndexOf("user");
      // the note rides on EVERY Arabic user turn, not only the newest: otherwise the previous turn loses it on the next call and the prompt differs from the cached one at that message.
      const turns = arabic && lastUserIdx >= 0 ? plain.map((m) => (m.role === "user" && /[\u0600-\u06FF]/.test(String(m.content)) ? { ...m, content: `${m.content}\n\n${LITE_ARABIC_NOTE}` } : m)) : plain;
      messages.splice(0, messages.length, { role: "system", content: withModelIdentity(prof.liteSystem, novaModelOf(st.model)) + langRule }, ...example, ...turns);
    }
    const waitS = novaFirstByteWaitS(left());   // the first-byte policy above: capped at CODER_FIRST_BYTE_WAIT_S (default 4 s)
    await addUsage(chatId, "steps", 1, db);
    run.promptEst = estimateTokens(messages.map((m) => m.content || "").join("\n"));   // metered when the job is done (with the real counts)
    // the user's model settings (Mini App → settings): deeper thinking and accuracy; a detected loop may still raise both
    const temperature = Math.min(1, (run.stall.level >= 2 ? knobs.temperature : prof.temperature) + toolParseTempBump(run.toolParseFails));
    await taskEvent(run.id, "info", "🧠 إرسال الخطوة " + (run.step + 1) + " إلى خادم النموذج؛ السياق التقريبي " + run.promptEst + " رمزاً (تعليمات " + estimateTokens(String(messages[0].content || "")) + " + محادثة " + estimateTokens(messages.slice(1).map((m) => m.content || "").join("\n")) + ").", db);
    const modelStartedAt = Date.now();
    // The tool list sits at the very START of the prompt, so any change to it makes the Studio read the whole conversation again. Groups once used in this
    // chat therefore stay loaded for every later task (persisted with the state): the list only grows, the first time a new group is needed.
    const sticky = [...new Set([...(st.groups || []), ...loadedGroups(st.messages, toolGroups(true, true))])].sort();
    if (sticky.join(",") !== (st.groups || []).join(",")) st.groups = sticky;
    const keepAll = [...new Set([...(run.keepGroups || []), ...sticky])];
    await cancelWarm(chatId);
    const queuePrio = await queuePriority(chatId);                       // Pro / owner go ahead in the Studio queue
    const tldmModel = !run.agent && isTldmModel(novaModelOf(st.model)) && tldmEnabled(st, novaModelOf(st.model)) ? (novaModelOf(st.model) as "coder" | "nova2") : null;
    const dropTools = Boolean(run.dropToolsOnce); run.dropToolsOnce = false;
    // The tool schemas must fit what is left of a small window (16,384 on Nova's Studio) after the conversation and the answer: see coderToolsFor's budgetTokens.
    // ctxOverBy: what the Studio said the last attempt overflowed by, so a retry really is smaller (live 2026-11-24: six identical retries, six identical 400s).
    const toolBudget = toolGroupsLazy() ? Math.max(1200, ctxTokens() - Math.ceil(estimateTokens(messages.map((m) => (m.content || "") + JSON.stringify((m as { tool_calls?: unknown }).tool_calls || "")).join("\n")) * 1.15) - (run.step === 0 && !run.agent && prof.maxTokens > 0 ? prof.maxTokens : 2048) - 384 - (run.ctxOverBy || 0)) : undefined;
    const plainChat = () => coderChat(messages, { priority: queuePrio, affinity: `${chatId}:${run.slot || ""}`, model: novaModelOf(st.model), tools: run.agent ? (agentLast ? [] : run.agentRole === "worker" ? coderToolsFor(github, connected.length > 0, messages, keepAll, toolBudget).filter((t) => agentToolAllowed(t.function.name, "worker", run.agentDepth || 1)) : agentToolDefs(github, run.agentRole)) : softLast || lite || dropTools ? [] : coderToolsFor(github, connected.length > 0, messages, keepAll, toolBudget), think: ((run.step === 0 ? prof.think : prof.thinkAct) || knobs.think) && !run.thinkOff, thinkCap: Math.max(prof.thinkCapChars, knobs.think ? 1200 : 0), maxTokens: run.step === 0 && !run.agent ? prof.maxTokens : 0, accuracy: prof.mode, avoidHome: run.avoidHome || undefined, tag: run.agent ? "agent" : "step", temperature, waitS, timeoutMs: novaSubmitTimeoutMs(waitS) });
    let usedHead = false;
    const o = await io.withHeartbeat(chatId, run, "انتظار استجابة النموذج", async () => {
      if (!tldmModel) return plainChat();
      // this model's OWN T-LDM head, on its own Studio; a failure is an honest error, never a quiet switch to another model. The head sees the task (and the result of a tool it asked for), not the system prompt.
      const turn = tldmTurnFrom(messages);
      // The head is a terminal-task writer (fast: 3-4 s on Studio 16): only a terminal / file request, or the next step of one it already started, goes to it. A greeting or a question
      // would get a made-up command from it (live 2026-11-29), so the same Nova's own body answers those.
      if (!turn.resumeTool && (bodyWorkedSinceUser(messages) || !looksLikeTerminalTask(turn.messages[turn.messages.length - 1]?.content || ""))) return plainChat();
      usedHead = true;
      const r = await withNovaTldmModel(tldmModel, () => novaGenerateTldm(turn.messages, novaTldmSessionId(chatId, tldmModel), novaSubmitTimeoutMs(waitS), { owner: tierFor(chatId) === "owner", resumeTool: turn.resumeTool }));
      if ((r as { error?: string }).error === "body") return plainChat();          // the head has nothing for this task: the same model's own body answers
      // the head could not answer a FRESH task (Studio away, call refused): the same Nova's own body answers it, never another model. A step the head already started keeps its honest error.
      if ((r as { type?: string }).type === "error" && !turn.resumeTool) { await taskEvent(run.id, "info", "مسار T-LDM لم يُجب؛ يجيب جسم نوفا نفسه.", db).catch(() => null); return plainChat(); }
      return { reply: r } as CoderOutcome;                                         // an error is the model's OWN honest line, shown as-is
    });
    const r = o.reply;
    if (tldmModel && usedHead && r?.type === "error") {
      // The model's own T-LDM head could not answer. Show its honest line and stop: no retry, no other model, no plain chat.
      const why = String(r.text || r.error || "").trim() || `مسار T-LDM لـ${MODEL_LABEL_AR[tldmModel]} غير متاح الآن. لم يُستخدم نموذج آخر بدلًا منه.`;
      await taskEvent(run.id, "failed", why, db);
      await io.closeCard(chatId, run, "❌ " + why, true);
      await endRun(st, "failed", db, why, modelSessionChatKey(chatId));
      await saveState(chatId, st, db, slot);
      await io.send(chatId, "❌ " + why);
      return;
    }
    await taskEvent(run.id, "info", "⏱️ استجابة خادم النموذج الأولية بعد " + (Date.now() - modelStartedAt) + "ms" + (r?.queue_pos ? "؛ في الطابور: " + r.queue_pos + "؛ أرسل البوت مؤخراً: " + (recentStudioCalls(300000).filter((e) => e.ageS > 1).map((e) => `${e.tag}@${e.studio} قبل ${e.ageS}ث`).join("، ") || "لا شيء قبل هذا الطلب") : "") + (r?.phase ? "؛ المرحلة: " + r.phase : "") + (o.failure ? "؛ تعذر الاتصال: " + o.failure + (o.status ? " (HTTP " + o.status + ")" : "") + (o.detail ? " — " + o.detail : "") : "") + ".", db);
    // Retry outages before submission only. If Gradio accepted the step but lost its reply, replaying would enqueue another job.
    if ((!r || !r.job) && !o.submitted && o.failure && o.failure !== "off" && o.failure !== "auth") {
      // the model server is away (restart, wake-up, a deploy): wait for it, minutes if need be, instead of failing a long task
      run.outageSince = run.outageSince || Date.now();
      if (Date.now() - run.outageSince < outageMs()) {
        run.retries = (run.retries || 0) + 1;
        if (!run.outageNoted) {
          run.outageNoted = true;
          await taskEvent(run.id, "info", `⏳ خادم النموذج غير متاح الآن (${o.failure}${o.status ? ` HTTP ${o.status}` : ""})؛ أعاود تلقائياً لمدة تصل إلى ${Math.round(outageMs() / 60000)} دقيقة.`, db);
        }
        if (!run.outageSaid && Date.now() - run.outageSince >= (process.env.NODE_ENV === "test" ? 0 : 45000)) {          // a blip of a few seconds is not worth a message
          run.outageSaid = true;
          await io.send(chatId, "⏳ خادم النموذج غير متاح لحظياً؛ أعاود تلقائياً وسأكمل المهمة حين يعود.");
        }
        await saveState(chatId, st, db, slot);
        const wait = Math.min(60000, Math.max(o.status === 429 ? 10000 : 0, Number(process.env.CODER_OUTAGE_STEP_MS ?? 5000) * run.retries!));      // a 429 (the hub's request limit) is not hammered: at least 10 s          // 5 s, 10 s … at most a minute
        await new Promise((res) => setTimeout(res, Math.max(200, Math.min(wait, left() - 7000))));
        continue;
      }
    }
    if (!r || !r.job) {
      await io.closeCard(chatId, run, "❌ توقفت المهمة: تعذّر الوصول إلى خادم النموذج.", true);
      await endRun(st, "failed", db, coderFailureText(o), modelSessionChatKey(chatId));
      await saveState(chatId, st, db, slot);
      await io.send(chatId, userFailureText(o, chatId));
      return;
    }
    run.job = r.job;
    run.outageSince = undefined; run.outageNoted = undefined; run.outageSaid = undefined;
    run.sent = 0; run.botSent = 0; run.draftId = undefined; run.draftText = undefined;
        run.logged = 0;
    run.jobAt = Date.now();
    run.jobMovedAt = Date.now();
    run.jobSize = "";
    if (r.type !== "pending") cached = r;
    if (r.type === "pending" && requiresProgressCard(run.goal || "") && r.queue_pos && r.queue_pos > 0 && tierFor(chatId) !== "owner" && !run.progress?.msgId) await io.send(chatId, `⏳ طلبك في الدور (${r.queue_pos} قبله).`);   // the owner sees the queue on the progress card, never as a message
    if (r.type === "pending" && requiresProgressCard(run.goal || "") && r.phase && r.phase !== "ready" && !run.progress?.msgId) await io.send(chatId, tierFor(chatId) === "owner" ? "⏳ خادم Nova AI يحمّل النموذج الآن؛ سيبدأ الرد حين يجهز." : "⏳ أجهّز نفسي للرد، لحظات…");
    await saveState(chatId, st, db, slot);
  }
}

/** Closes the current segment with `text` (the model's summary, or the harness's own when it is unusable) and opens the next one. */
