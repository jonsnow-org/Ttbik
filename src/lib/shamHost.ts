// THE ONLY FILE where Sham meets the platform services it runs on (web access, the VM driver, limits, memory, schedules, the user's connections).
// Sham's own modules (sham*.ts) never import Nova's engine or tools; they call this adapter through the ShamHost interface (shamExec.ts).
// A boundary test (shamBoundary.test.ts) fails if any other sham*.ts file imports a coder* / openCoder* / nova* module, or any Nova module imports Sham's.
import { deepResearch, fetchPage, formatResearch, formatSearch, safeGetBytes, safeRequest, webSearch } from "@/lib/coderWeb";
import { bankAdd, bankRecall } from "@/lib/coderBank";
import { readSandboxFile, runSandboxTool, SANDBOX_TOOLS } from "@/lib/coderSandbox";
import { prismaDb as platformDb, resolveConnections, tierFor, coderChatKey, type Db as PlatformDb } from "@/lib/coderAuth";
import { checkLimit, addUsage } from "@/lib/coderPlans";
import { cleanEnglishPrompt, detectMediaIntent, MEDIA_TRANSLATE_SYSTEM, sexualMinorRequest, splitAspect } from "@/lib/coderMediaFast";
import { tldmAllowedFor } from "@/lib/coderModels";
import { isPlatformOwner as isPlatformOwnerId } from "@/lib/platformOwner";
import { clearStopped as clearStoppedFlag, draftStopped as draftStoppedFlag } from "@/lib/liveReply";
import { later as laterRun } from "@/lib/coderRuntime";
import { reapStaleTasks } from "@/lib/coderTasks";
import { connectedIds, connectorApi, mcpRequest } from "@/lib/coderConnectors";
import { listMemories, memoryTool, searchConversations } from "@/lib/coderMemory";
import * as S from "@/lib/coderSchedules";
import { prismaDb as shamDb } from "@/lib/shamDb";
import type { ShamHost } from "@/lib/shamExec";
import { boxActionFor, boxDo } from "@/lib/computerBox";
import { browserDo, type BrowserArgs } from "@/lib/browserComputer";
import { desktopDo, type DesktopArgs } from "@/lib/desktopComputer";

/** Sham's own db handle stands for the platform's real one, so the platform creates its tables as usual; a test double passes through. */
const d = (db: unknown): PlatformDb => (db === shamDb ? platformDb : (db as PlatformDb));

export const shamHost: ShamHost = {
  web: {
    search: async (q, o) => formatSearch(q, await webSearch(q, o)),
    page: async (url, o) => {
      const p = await fetchPage(url, o);
      return { ok: p.ok, url: p.url, error: p.error, text: p.ok ? `${p.title ? `# ${p.title}\n` : ""}${p.url}\n\n${p.markdown}` : "" };
    },
    research: async (q, o) => formatResearch(await deepResearch(q, o), o.maxChars || 24000),
    request: async (method, url, o) => { const r = await safeRequest(method, url, o); return `HTTP ${r.status}${r.type ? ` ${r.type.split(";")[0]}` : ""}${r.location ? ` → ${r.location}` : ""}\n${r.body}`; },
  },
  bank: { add: (runId, chatKey, step, tool, label, body, db) => bankAdd(runId, chatKey, step, tool, label, body, d(db)), recall: (runId, chatKey, query, n, db) => bankRecall(runId, chatKey, query, n, d(db)) },
  sandbox: { readFile: (c, p, cwd) => readSandboxFile(c, p, cwd), has: (n) => SANDBOX_TOOLS.has(n), run: (name, args, c) => runSandboxTool(name, args, { ...c, db: d(c.db) }) },
  computer: {
    run: async (c, name, args) => {
      const mapped = boxActionFor(name, args);
      if (!mapped) return "error: unsupported computer action";
      return boxDo(c.modelId, `${c.chatId}:${c.modelId}`, mapped);
    },
  },
  browser: {
    run: (c, args) => browserDo(c.modelId, `${c.chatId}:${c.modelId}`, args as BrowserArgs),
  },
  desktop: {
    run: async (c, args) => {
      const { desktopDo } = await import("@/lib/desktopComputer");
      return desktopDo(c.modelId, `${c.chatId}:${c.modelId}`, args as never);
    },
  },
  account: async (chatId, db) => {
    const conn = await resolveConnections(chatId, d(db));
    const connectors = (await connectedIds(chatId, d(db)).catch(() => [] as string[])).filter((x) => x !== "github");
    return { githubToken: conn.github?.token || null, owner: tierFor(chatId) === "owner", chatKey: coderChatKey(chatId), connectors };
  },
  outreach: {
    run: async (chatId, a, o) => {
      const { outreachDo } = await import("@/lib/outreachTool");
      return outreachDo(a, { chatId, db: platformDb, ask: o.ask, fetchImpl: o.fetchImpl,
        search: async (q) => (await webSearch(q, { limit: 8, fetchImpl: o.fetchImpl }).catch(() => ({ hits: [] }))).hits,
        read: async (u) => { const r = await fetchPage(u, { maxChars: 12000, fetchImpl: o.fetchImpl }).catch(() => null); return { ok: !!r?.ok, text: r?.markdown || "", url: r?.url || u }; } });
    },
    summary: async (a) => { const { outreachConfirmSummary } = await import("@/lib/outreachTool"); return outreachConfirmSummary(a, platformDb); },
  },
  connectors: {
    api: (chatId, a, db, f) => connectorApi(chatId, a, d(db), f),
    mcp: (chatId, server, method, params, db, f) => mcpRequest(chatId, server, method, params, d(db), f),
  },
  limits: {
    ok: async (chatId, metric, amount, db) => (await checkLimit(chatId, metric, amount, d(db))).ok,
    add: (chatId, metric, amount, db) => addUsage(chatId, metric, amount, d(db)),
  },
  tasks: {
    review: async (chatId, model, db) => {
      const real = d(db);
      await reapStaleTasks(chatId, real).catch(() => null);
      try {
        const rows = await real.query<{ total: string | number; done: string | number; failed: string | number; running: string | number }>(
          `SELECT count(*) AS total, count(*) FILTER (WHERE status = 'done') AS done, count(*) FILTER (WHERE status NOT IN ('done','running','waiting')) AS failed, count(*) FILTER (WHERE status IN ('running','waiting')) AS running FROM coder_tasks WHERE chat_key = $1 AND slot = $2`,
          coderChatKey(chatId), model);
        const t = rows[0];
        return t ? { total: Number(t.total) || 0, done: Number(t.done) || 0, failed: Number(t.failed) || 0, running: Number(t.running) || 0 } : null;
      } catch { return null; }
    },
  },
  memory: (memoryKey, tool, args, runId, db) => memoryTool(memoryKey, tool, args, runId, d(db)),
  preferences: async (memoryKey, db) => (await listMemories(memoryKey, d(db))).filter((m) => m.kind === "preference").map((m) => m.text),
  conversations: (threadOwner, query, count, db) => searchConversations(threadOwner, query, count, d(db)),
  pictureBytes: async (url) => (await safeGetBytes(url, { maxBytes: 12 * 1024 * 1024 })).bytes,
  schedules: {
    list: async (chatId, db) => {
      const rows = await S.listSchedules(chatId, d(db));
      return rows.length ? rows.map((r) => `${r.id} | ${r.title} | ${S.publicSchedule(r, "ar").describe}${r.paused ? " (paused)" : ""} | next: ${r.next_run_at || "-"}`).join("\n") : "no schedules";
    },
    remove: async (chatId, id, db) => (await S.deleteSchedule(chatId, id, true, d(db))) === "deleted",
    create: async (chatId, botId, args, db) => {
      const r = await S.createSchedule(chatId, botId, args as never, d(db));
      return r.ok ? `scheduled ${r.schedule.id}: ${S.publicSchedule(r.schedule, "ar").describe}` : `error: ${r.error}`;
    },
  },
};

/** The platform services Sham's run (shamRun.ts) needs: the Mini App's task rows and the signed hand-over to the next leg of a long task. */
export const shamRunHost: import("@/lib/shamRun").ShamRunHost = {
  task: {
    event: async (runId, kind, text, db) => { const { taskEvent } = await import("@/lib/coderTasks"); await taskEvent(runId, kind as never, text, db as never); },
    status: async (runId, status, steps, db) => { const { taskStatus } = await import("@/lib/coderTasks"); await taskStatus(runId, status as never, steps, db as never); },
    touch: async (runId) => { const { taskTouch } = await import("@/lib/coderTasks"); await taskTouch(runId); },
    isActive: async (runId) => { const { taskIsActive } = await import("@/lib/coderTasks"); return taskIsActive(runId); },
  },
  startTask: async (chatId, t, db) => {
    const { taskStart, shamTaskSlot } = await import("@/lib/coderTasks");
    await taskStart(chatId, { runId: t.runId, slot: shamTaskSlot(t.variant), source: "interactive", title: t.title, botId: t.botId, threadId: t.threadId }, db as never).catch(() => null);
  },
  appTaskGate: async (chatId, modelId, tz, db) => {
    const real = (db ? d(db) : platformDb);
    const { listModels, modelUsableBy } = await import("@/lib/coderModels");
    const known = await listModels(real);
    const selected = known.find((m) => m.id === (modelId === "sham_loop" ? "sham" : modelId));
    if (!selected || !modelUsableBy(selected, tierFor(chatId) === "owner")) throw new Error("model not available");
        const { defaultTz } = await import("@/lib/coderCron");
    const sham = await shamContextFor({ message: { chat: { id: chatId } } }, real, modelId === "sham_v2" ? "sham_v2" : "sham");
    if (!sham) throw new Error("Could not load Sham settings.");
    const { limitMessage } = await import("@/lib/coderPlans");
    const lim = await checkLimit(chatId, "tasks", 1, real);
    if (!lim.ok) throw new Error(limitMessage(lim, tz || defaultTz()));
    await addUsage(chatId, "tasks", 1, real);
    return { variant: sham.variant, mode: sham.mode as Record<string, unknown> };
  },
  closeStaleTasks: async (chatId) => {
    // live 2026-12-12: a Sham Pro task started while the site rebuilt kept its heartbeat for over 50 minutes with no step recorded, and new requests on the same 2-core model were slow meanwhile.
    // Its 12 legs end by ~48 minutes, so a task older than 50 minutes is stopped too (its loop sees the status and quits at the next check).
    await platformDb.exec(`UPDATE coder_tasks SET status = 'stopped', finished_at = now() WHERE chat_key = $1 AND run_id LIKE 'sham-%' AND status IN ('running', 'waiting') AND (updated_at < now() - interval '15 minutes' OR started_at < now() - interval '50 minutes')`, coderChatKey(chatId)).catch(() => null);
  },
  threadId: async (chatId, variant, db) => (await (await import("@/lib/coderChats")).shamOpenThreadId(chatId, variant === "v2" ? "sham_v2" : "sham", db ? d(db) : platformDb).catch(() => null)) || null,
  draftStopped: (chatId) => draftStoppedFlag(chatId),
  clearStopped: (chatId) => clearStoppedFlag(chatId),
  later: (fn) => laterRun(fn),
  media: {
    intent: (text, prev) => (detectMediaIntent(text, prev || {}) as { kind: "image" | "video"; subject: string; seconds?: number } | null),
    cleanEnglishPrompt: (text) => cleanEnglishPrompt(text),
    translateSystem: MEDIA_TRANSLATE_SYSTEM,
    splitAspect: (text) => splitAspect(text),
    sexualMinor: (text) => sexualMinorRequest(text),
  },
  tldmAllowed: (chatId) => tldmAllowedFor(tierFor(chatId), "sham_v2"),
  isPlatformOwner: (...ids) => ids.some((i) => i !== undefined && isPlatformOwnerId(i)),
  isOwner: (chatId) => tierFor(chatId) === "owner",
  mediaAsked: (text) => Boolean(detectMediaIntent(text)),
  continuation: async (botId, who, chain) => {
    const { prisma } = await import("@/lib/prisma");
    const row = await prisma.bot.findUnique({ where: { id: botId } }).catch(() => null);
    if (!row) return { error: "bot record unavailable" };
    if (!row.isActive) return { error: "bot is inactive" };
    const { selfUrl, signContinue } = await import("@/lib/coderSections");
    return { url: `${selfUrl()}/api/sham/continue`, body: JSON.stringify({ botId, chatId: who, chain, sig: signContinue(row.webhookSecret || "", botId, who, chain) }) };
  },
};

/** (Sham's host adapter: the only place that reads the shared chat state for Sham.) What Sham's own path needs to know about this chat: which Sham (old / new) and the user's thinking / accuracy settings. */
export async function shamContextFor(update: any, db: PlatformDb = platformDb, modelOverride?: "sham" | "sham_v2"): Promise<{ variant: "v1" | "v2"; tldm: boolean; mode: { memory?: import("@/lib/coderModels").MemorySettings; accuracy?: "fast" | "balanced" | "precise"; auto?: boolean; policy?: "adaptive" | "always" | "never"; think?: boolean; thinkCap?: number; media?: boolean; tldm?: boolean } } | null> {
  const chatId: number | undefined = update?.message?.chat?.id ?? update?.callback_query?.message?.chat?.id;
  if (!chatId) return null;
  // State selection is routing-critical. Do not use the forgiving reader here: a transient read failure must never silently pick another model.
  const { loadStateStrict, saveStateStrict, thinkCapFor } = await import("@/lib/coderSections");
  const { modelSettings, memorySettings } = await import("@/lib/coderModels");
  const { refreshTldmPolicy } = await import("@/lib/tldmPolicy");
  const { isolateLegacyCarryState } = await import("@/lib/coderChats");
  const st = await loadStateStrict(chatId, db);
  // The previous release copied Nova's transcript into Sham when switching. Quarantine that legacy thread before it can become model input.
  if (await isolateLegacyCarryState(chatId, st, db)) await saveStateStrict(chatId, st, db);
  // A Mini App task or Telegram dispatch passes the model captured at submission/routing time.
  const selected = modelOverride || (st.model === "sham_v2" ? "sham_v2" : st.model === "sham" || st.model === "sham_loop" || st.mode === "sham" ? "sham" : null);
  if (!selected) return null;
  const set = modelSettings(st, selected);
  await refreshTldmPolicy(db, selected).catch(() => null);
  // T-LDM is Sham Pro's own architecture (owner 2026-11-22): no switch, no audience gate. Every Sham Pro request goes through it; Nova 1 / Nova 2 keep their own per-model switches.
  // Only while the served body actually carries its head (the status says so): a body replaced by a pristine donor has none until the head is retrained, and then Sham Pro answers through its own body.
  const tldm = selected === "sham_v2" && (await (await import("@/lib/shamStudio")).shamStudioTldmReady());
  return { variant: selected === "sham_v2" ? "v2" : "v1", tldm, mode: { accuracy: set.accuracy, auto: set.auto, policy: set.policy, think: set.think, thinkCap: thinkCapFor(set.accuracy), media: set.media, memory: memorySettings(st, selected), tldm } };
}

