// Server side of the coder's Telegram Mini App (/coder-app). Every call carries Telegram's signed initData (header
// x-telegram-init-data), verified with the coder bot's own token (verifyTelegramInitData) — the user id from it is the private chat id.
// One dispatcher (appOp) so the route stays thin and everything here is unit-testable with a fake db and bot.
import { defaultModelId } from "@/lib/defaultModel";
import { freeIOn } from "@/lib/aiAgentBridge";
import { computerModelOf, computerSessionOf } from "@/lib/computerModels";
import { createHmac, randomBytes, timingSafeEqual } from "crypto";
import type { Bot as TelegramBot } from "grammy";
import type { Bot as BotRow } from "@prisma/client";
import { terminalAllowed } from "@/lib/coderPlans";
import { connectionInfo, prismaDb, saveConnection, tierFor, type Db } from "@/lib/coderAuth";
import { CATEGORIES, CATEGORY_LABEL, isCategory, isPolicy, loadPrefs, removePref, setPref, tierDefault } from "@/lib/coderPrefs";
import { listTasks, taskEvents, type TaskModelFilter } from "@/lib/coderTasks";
import { createSchedule, deleteSchedule, getSchedule, listSchedules, publicSchedule, setPaused, updateSchedule, cronPrompt, EVENT_TYPES } from "@/lib/coderSchedules";
import { defaultTz, validTimeZone } from "@/lib/coderCron";
import { normalizePref, normalizeThinkPolicy } from "@/lib/modes";
import { modelSettings, modelUsableBy, memorySettings, setMemorySettings, canonModelId, listModels } from "@/lib/coderModels";

export type AppUser = { chatId: number; tier: "owner" | "user" };
export type AppDeps = { db?: Db; bot: TelegramBot; botRow: BotRow; fetchImpl?: typeof fetch };
type Json = Record<string, any>;
export class AppError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// ---------------------------------------------------------------- GitHub sign-in (OAuth App; zero cost) + pasted token fallback
export const oauthConfigured = () => Boolean(process.env.CODER_GITHUB_CLIENT_ID && process.env.CODER_GITHUB_CLIENT_SECRET);
export const OAUTH_SCOPES = "repo workflow admin:repo_hook read:user";
const stateKey = () => process.env.CODER_TOKEN_KEY || process.env.CRON_SECRET || "";
export function signState(chatId: number, now = Date.now()): string {
  const body = `${chatId}.${now + 15 * 60000}.${randomBytes(6).toString("hex")}`;
  return `${body}.${createHmac("sha256", stateKey()).update(body).digest("hex").slice(0, 32)}`;
}
export function verifyState(state: string, now = Date.now()): number | null {
  const parts = String(state || "").split(".");
  if (parts.length !== 4 || !stateKey()) return null;
  const body = parts.slice(0, 3).join(".");
  const want = Buffer.from(createHmac("sha256", stateKey()).update(body).digest("hex").slice(0, 32));
  const got = Buffer.from(parts[3]);
  if (want.length !== got.length || !timingSafeEqual(want, got)) return null;
  if (Number(parts[1]) < now) return null;
  return /^\d+$/.test(parts[0]) ? Number(parts[0]) : null;
}
export function oauthStartUrl(chatId: number, redirect: string): string {
  const q = new URLSearchParams({ client_id: process.env.CODER_GITHUB_CLIENT_ID || "", redirect_uri: redirect, scope: OAUTH_SCOPES, state: signState(chatId), allow_signup: "true" });
  return `https://github.com/login/oauth/authorize?${q}`;
}
async function ghUser(token: string, f: typeof fetch): Promise<{ login: string; scopes: string } | null> {
  const r = await f("https://api.github.com/user", { headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "User-Agent": "coder-bot" }, signal: AbortSignal.timeout(10000) }).catch(() => null);
  if (!r || r.status !== 200) return null;
  const d = (await r.json().catch(() => null)) as { login?: string } | null;
  return d?.login ? { login: d.login, scopes: r.headers.get("x-oauth-scopes") || "" } : null;
}
export async function oauthFinish(code: string, state: string, redirect: string, db: Db = prismaDb, f: typeof fetch = globalThis.fetch): Promise<{ chatId: number; login: string }> {
  const chatId = verifyState(state);
  if (!chatId) throw new AppError(400, "expired or invalid sign-in link — start again from the app");
  const r = await f("https://github.com/login/oauth/access_token", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ client_id: process.env.CODER_GITHUB_CLIENT_ID, client_secret: process.env.CODER_GITHUB_CLIENT_SECRET, code, redirect_uri: redirect }),
    signal: AbortSignal.timeout(15000),
  });
  const d = (await r.json().catch(() => ({}))) as { access_token?: string; error_description?: string };
  if (!d.access_token) throw new AppError(400, d.error_description || "GitHub did not return a token");
  const u = await ghUser(d.access_token, f);
  if (!u) throw new AppError(400, "could not read the GitHub account");
  await saveConnection(chatId, "github", d.access_token, u.login, db);
  return { chatId, login: u.login };
}

// ---------------------------------------------------------------- the operations
async function sections() {
  return import("@/lib/coderSections");
}

/** Pending confirmations across the chat and its scheduled tasks. */
async function pendings(chatId: number, db: Db, requestedModel?: unknown) {
  const { loadState } = await sections();
  const model = typeof requestedModel === "string" && requestedModel && requestedModel !== "all" ? requestedModel : undefined;
  const scope = model ? await taskScope(chatId, model, model, db) : async <T,>(rows: T[]) => rows;
  const waiting = await scope(await listTasks(chatId, { active: true, limit: 60 }, db));
  const out: Json[] = [];
  const { openSecretRequests } = await import("@/lib/secretVault");
  if (model !== "nova2") for (const r of openSecretRequests(chatId)) out.push({ runId: "", nonce: `secretreq:${r.name}`, reason: "secret", summary: r.purpose || r.name, tool: "request_secret", categories: [], title: "", slot: "", at: r.at, secret: { name: r.name } });
  const slots = new Set<string>(["", ...waiting.map((t) => t.slot)]);
  const { withEngineModel } = await import("@/lib/openCoderStudio");
  for (const slot of slots) {
    const st = model === "nova2" ? await withEngineModel(model, () => loadState(chatId, db, slot)) : await loadState(chatId, db, slot);
    const ask = st.run?.asking;
    if (st.run && ask?.kind === "handoff") {                   // the model handed its computer to the user: the screen with the control bar
      out.push({ runId: st.run.id, nonce: `handoff:${ask.id}`, reason: "handoff", summary: ask.question, tool: "computer_handoff", categories: [], title: st.run.title || "", slot, at: ask.at || null, handoff: { ...(ask.handoff || { kind: "other", reason: ask.question }), model: ask.model || defaultModelId() } });
    }
    if (st.run && ask?.kind === "secret") {                    // the secure box: shown as a masked field, never as chat text
      out.push({ runId: st.run.id, nonce: `secret:${ask.id}`, reason: "secret", summary: ask.question, tool: "request_secret", categories: [], title: st.run.title || "", slot, at: ask.at || null, secret: { name: ask.secretName || "" } });
    }
    const p = st.run?.pending;
    if (st.run && p) {
      const c = p.calls[0];
      out.push({ runId: st.run.id, nonce: p.nonce, reason: p.reason, summary: p.summary, tool: c?.function?.name || "", categories: p.categories || [], title: st.run.title || "", slot, at: p.at || null });
    }
  }
  return out;
}

/**
 * Keeps the lists honest before they are read: runs that cannot be alive any more are closed (they used to stay in "running now" for days), and the conversation the user is
 * talking in is never hidden (a delete of the open chat that raced a running task left new requests in a hidden thread: the Chats tab said "no chats" while Home showed them).
 */
async function tidyBeforeList(chatId: number, st: { threadId?: string | null }, db: Db): Promise<void> {
  const { reapStaleTasks } = await import("@/lib/coderTasks");
  await reapStaleTasks(chatId, db);
  if (st.threadId) {
    const T = await import("@/lib/coderThreads");
    const row = await T.getThread(chatId, st.threadId, db);
    if (row?.deleted_at) await T.unhideThread(chatId, st.threadId, db);
  }
}

/** Whose long-term memory the Mini App reads / edits: the named (else the selected) Nova-family model's own store.
 *  Nova 2 keeps its memories under their own chat id; Sham models have their own memory (op sham_memory), never this one. */
async function memoryOwnerOf(chatId: number, body: Json, db: Db): Promise<number | string> {
  const { canonModelId } = await import("@/lib/coderModels");
  const C = await import("@/lib/coderChats");
  const { loadState } = await sections();
  const model = canonModelId(typeof body.model === "string" && body.model ? body.model : (await loadState(chatId, db)).model) || defaultModelId();
  if (model === "sham" || model === "sham_v2") throw new AppError(400, "this model keeps its own memory (sham_memory)");
  return C.isChatModel(model) ? C.modelChatId(chatId, model) : chatId;
}

/** A filter that keeps only the tasks of the model named in the request (`"selected"` = the chat's selected model); none / "all" keeps every task. */
async function taskScope(chatId: number, selected: string | undefined, requested: unknown, db: Db): Promise<<T extends { slot?: string | null; thread_id?: string | null }>(tasks: T[]) => Promise<T[]>> {
  if (typeof requested !== "string" || !requested || requested === "all") return async (tasks) => tasks;
  const { canonModelId } = await import("@/lib/coderModels");
  const C = await import("@/lib/coderChats");
  const model = canonModelId(requested === "selected" ? selected || defaultModelId() : requested) || defaultModelId();
  if (!C.isChatModel(model)) return async () => [];
  return (tasks) => C.tasksOfModel(chatId, model, tasks, db);
}

/** Qalam may be used by the owner always, and by others only when the owner switched the model on for everyone (the same rule as every model). */
async function qalamAccess(owner: boolean, db: Db): Promise<void> {
  if (owner) return;
  const { listModels, modelUsableBy } = await import("@/lib/coderModels");
  const m = (await listModels(db)).find((x) => x.id === "qalam");
  if (!m || !modelUsableBy(m, false)) throw new AppError(403, "model not available");
}

export async function appOp(user: AppUser, op: string, body: Json, deps: AppDeps): Promise<Json> {
  const db = deps.db || prismaDb;
  const { chatId } = user;
  const { loadState, loadStateStrict, saveState, saveStateStrict, resolvePending, startScheduledRun } = await sections();
  // Older Mini App clients may omit model for task-control operations. Resolve the persisted
  // selection instead of silently treating such requests as Nova 1.
  const requestedModel = typeof body.model === "string" && body.model ? body.model : "";
  // Resolve the selected independent model id; Nova 2 is not an alias for Nova.
  const selectedModel = canonModelId(requestedModel || String((await loadState(chatId, db)).model || defaultModelId())) || defaultModelId();
  // Nova 2 has a separate connector namespace; never expose or mutate Nova's linked OAuth/MCP connections.
  if (selectedModel === "nova2" && ["connector_start", "connector_link", "connector_test", "connector_disconnect", "mcp_add", "mcp_remove", "github_start", "github_token"].includes(op)) {
    throw new AppError(403, "Nova 2's connectors are independent; Nova's linked accounts cannot be used from Nova 2.");
  }
  if (selectedModel === "nova2" && ["schedules", "schedule_create", "schedule_update", "schedule_pause", "schedule_delete", "schedule_run"].includes(op)) {
    throw new AppError(403, "Nova 2's independent scheduler is not provisioned; Nova's schedules are not shared.");
  }
  if (selectedModel === "nova2" && ["secret_answer", "secret_list", "secret_delete"].includes(op)) {
    throw new AppError(403, "Nova 2's secret-request vault is not separated from Nova's yet.");
  }
  // Status polling is read-only; stale-run recovery happens on incoming messages using the persisted worker heartbeat.
  switch (op) {
    case "me": {
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      if (selectedModel === "nova2") {
        const { ensureModelSessionState } = await sections();
        await withEngineModel("coder", () => ensureModelSessionState(chatId, selectedModel as "nova2", db));
      }
      const readState = () => loadState(chatId, db);
      const st = selectedModel === "nova2"
        ? await withEngineModel(selectedModel, readState)
        : await readState();
      // A chat persisted under the removed identity ("nova2") must read as the one Nova here too: otherwise the app is handed a
      // model that no longer exists and every setting below takes a legacy branch (review note #1198 §2.2).
      {
        const { canonModelId } = await import("@/lib/coderModels");
        const canonical = canonModelId(st.model);
        if (canonical && canonical !== st.model) st.model = canonical;
      }
      void sections().then((m: any) => m.prewarmChat?.(chatId, db)).catch(() => null);            // the app is open: read the conversation into the Studio while the user types
      const rules = (await loadPrefs(chatId, db)).map(({ chat_key: _k, ...r }: any) => r);
      const owner = user.tier === "owner";
      const P = await import("@/lib/tldmPolicy");
      const tldmModel = st.model || defaultModelId();
      const tldmPolicy = await P.refreshTldmPolicy(db, tldmModel).catch(() => ({ open: P.tldmOpenToAll(tldmModel), deny: P.tldmOwnerDenyList(tldmModel) }));
      const tldmAllowed = P.tldmAllowedFor(user.tier, tldmModel);
      return {
        tier: user.tier,
        // think / accuracy / media are the SELECTED model's own; `models` lists every visible model's settings so the app can show each one
        settings: { model: st.model || defaultModelId(), ...modelSettings(st, st.model), memory: memorySettings(st, st.model), tldm: tldmAllowed && (await import("@/lib/coderModels")).tldmEnabled(st, st.model), tldmOpen: tldmPolicy.open, perModel: Object.fromEntries((await (await import("@/lib/coderModels")).listModels(db)).filter((m) => modelUsableBy(m, owner)).map((m) => [m.id, { ...modelSettings(st, m.id), memory: memorySettings(st, m.id) }])), lang: st.lang || "ar", tz: st.tz || "", repo: st.repo || "", forced: await (await import("@/lib/modeForce")).refreshForced(db).catch(() => ({})) },
        // sections this user may see — decided here from the verified Telegram id, not by the client
        features: {
          sham: owner, ownerTools: owner, terminal: await terminalAllowed(chatId, db),
          computer: selectedModel === "nova2"
            ? Boolean((await import("@/lib/browserComputer")).browserStudioFor("nova2"))
            : owner || (process.env.NODE_ENV === "test" && await terminalAllowed(chatId, db)),
          tldm: tldmAllowed && selectedModel === "sham_v2",
        },
        tldmPolicy: owner ? tldmPolicy : { open: tldmPolicy.open, deny: [] },
        // Nova 2 does not inherit Nova 1's linked account or OAuth setup.
        connections: selectedModel === "nova2" ? { github: { linked: false } } : await connectionInfo(chatId, db),
        oauth: selectedModel === "nova2" ? false : oauthConfigured(),
        prefs: { rules, categories: CATEGORIES.map((c) => ({ id: c, label: CATEGORY_LABEL[c], tierDefault: tierDefault(user.tier, c) })) },
        events: EVENT_TYPES,
      };
    }
    case "tg_features": {
      // the Telegram tab of the control panel: what is switched on now (our stored switches + what Telegram itself reports for the bot)
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const F = await import("@/lib/tgFeatures");
      const cur = await F.refreshTgFeatures(db, true);
      let info: Awaited<ReturnType<typeof F.readBotInfo>> | null = null;
      let error = "";
      try { info = await F.readBotInfo(deps.bot.api as never); } catch (e) { error = String((e as Error)?.message || e).slice(0, 200); }
      const R = await import("@/lib/telegramRich");
      return { rich: cur.rich || R.richMode(), guestMode: cur.guest, businessMode: cur.business, businessScope: cur.businessScope || "instructions", info, invite: F.inviteLink(info?.username || ""), error };
    }
    case "tg_set": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const F = await import("@/lib/tgFeatures");
      const key = String(body.key || "");
      try {
        if (key === "rich") await F.setTgAudience("tg_rich", String(body.value) as never, db);
        else if (key === "guest") await F.setGuestMode(deps.bot.api as never, String(body.value) as never, db);
        else if (key === "business") await F.setTgAudience("tg_business", String(body.value) as never, db);
        else if (key === "business_scope") await F.setBusinessScope(String(body.value) as never, db);
        else await F.setTelegramSetting(deps.bot.api as never, key, Boolean(body.value));
      } catch (e) { throw new AppError(400, String((e as Error)?.message || e).slice(0, 200)); }
      return { ok: true };
    }
    case "biz": {
      // "Permissions & linked chats" (Telegram Business): ONLY this user's own connections, rights, chosen model and activity
      const B = await import("@/lib/tgBusiness");
      const F = await import("@/lib/tgFeatures");
      const aud = await F.businessAudience(db).catch(() => "off" as const);
      const available = aud === "all" || (aud === "owner" && user.tier === "owner");
      const conns = await B.connectionsOf(user.chatId, db);
      const out = [];
      for (const c of conns) out.push({ id: c.id, enabled: c.enabled, model: c.model, rights: c.rights, instructions: c.instructions, since: c.createdAt || null, activity: await B.activityOf(user.chatId, c.id, db, 30) });
      return { available, models: B.BUSINESS_MODELS.map((id) => ({ id, name: B.BUSINESS_MODEL_LABEL[id] })), rights: B.RIGHTS, connections: out };
    }
    case "biz_set": {
      const B = await import("@/lib/tgBusiness");
      const id = String(body.id || "");
      const what = String(body.what || "");
      try {
        if (what === "model") await B.setConnectionModel(user.chatId, id, body.model, body.confirm, db);       // explicit confirmation required; the chat /model switch never comes here
        else if (what === "enabled") await B.setConnectionEnabled(user.chatId, id, Boolean(body.on), db);
        else if (what === "instructions") await B.setConnectionInstructions(user.chatId, id, body.text, db);
        else if (what === "forget") await B.forgetConnection(user.chatId, id, db);
        else throw new Error("unknown action");
      } catch (e) { throw new AppError(400, String((e as Error)?.message || e).slice(0, 200)); }
      return { ok: true };
    }
    case "promo": {
      // owner panel → Promotion. `model` selects whose supervisor (coder = Nova, sham_v2 = Sham Pro); each has its own switch, store and log.
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const P = await import("@/lib/promoSupervisor");
      const F = await import("@/lib/tgFeatures");
      const T = await import("@/lib/promoTrack");
      const O = await import("@/lib/promoOutlets");
      const C = await import("@/lib/promoConnectors");
      const model = body.model === "sham_v2" ? "sham_v2" as const : "coder" as const;
      const store = P.sqlStore(db, model);
      const cur = await F.refreshTgFeatures(db, true);
      const connectors = C.sqlConnectors(db, model);
      return {
        model, on: model === "sham_v2" ? cur.promoSham : cur.promo,
        projects: await store.projects(), targets: await store.targets(), log: await store.logs(60), limits: P.LIMITS,
        clicks: await T.sqlClicks(db).list({ model, limit: 40 }),
        outlets: await O.sqlOutlets(db, model).list(),
        instructions: await store.getState("instructions"),
        connectors: await connectors.list(),
        drafts: await connectors.listDrafts("pending"),
        kinds: C.PROMO_KINDS,
      };
    }
    case "promo_set": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const P = await import("@/lib/promoSupervisor");
      const F = await import("@/lib/tgFeatures");
      const O = await import("@/lib/promoOutlets");
      const C = await import("@/lib/promoConnectors");
      const model = body.model === "sham_v2" ? "sham_v2" as const : "coder" as const;
      const store = P.sqlStore(db, model);
      const outlets = O.sqlOutlets(db, model);
      const connectors = C.sqlConnectors(db, model);
      const what = String(body.what || "");
      try {
        if (what === "switch") { await F.setTgAudience(model === "sham_v2" ? "tg_promo_sham" : "tg_promo", String(body.value) as never, db); return { ok: true }; }
        if (what === "instructions") { await store.setState("instructions", P.normInstructions(body.text)); return { ok: true }; }
        if (what === "post_now") {
          const chatId = String(body.chatId || "");
          const r = await P.postNow({
            store, model, chatId, projectId: body.projectId != null ? Number(body.projectId) : undefined,
            apiFor: async () => ({ api: deps.bot.api as never, botUserId: Number(String(deps.botRow.token).split(":")[0]) }),
          });
          if (r.result !== "sent") throw new Error(r.note || r.result);
          return { ok: true, ...r };
        }
        if (what === "outlet_add") { const o = O.newOutlet(model, String(body.name || "webhook"), body.url); await outlets.put(o); return { ok: true, outlet: o }; }
        if (what === "outlet_update") {
          const o = await outlets.get(String(body.id || ""));
          if (!o) throw new Error("unknown outlet");
          const n = { ...o };
          if (body.name != null) n.name = String(body.name).slice(0, 80);
          if (body.url != null) n.url = O.normWebhook(body.url);
          if (body.enabled != null) n.enabled = Boolean(body.enabled);
          if (body.cadenceH != null) n.cadenceH = P.normTargetSettings({ cadenceH: body.cadenceH }).cadenceH ?? n.cadenceH;
          await outlets.put(n);
          return { ok: true };
        }
        if (what === "outlet_delete") { await outlets.remove(String(body.id || "")); return { ok: true }; }
        if (what === "project_add") return { ok: true, project: await store.addProject(P.normProject(body)) };
        if (what === "project_update") {
          const id = Number(body.id);
          const old = (await store.projects()).find((x) => x.id === id);
          if (!old) throw new Error("no such project");
          await store.updateProject(id, P.normProject({ ...old, ...body }));
          return { ok: true };
        }
        if (what === "project_delete") { await store.deleteProject(Number(body.id)); return { ok: true }; }
        const chatId = String(body.chatId || "");
        const t = chatId ? await store.target(chatId) : null;
        if (what === "target_update") {
          if (!t) throw new Error("unknown group");
          const n = { ...t, ...P.normTargetSettings(body) };
          if (n.enabled && !n.allowLinks) throw new Error("confirm first that this group's rules allow links");
          if (n.enabled && t.botId !== deps.botRow.id) throw new Error("this group belongs to another bot");
          if (n.enabled && !t.enabled) {
            const v = await P.verifyTarget(deps.bot.api as never, n, Number(String(deps.botRow.token).split(":")[0]));        // Telegram's real answer before the first post
            await store.putTarget(v.t);
            if (!v.ok) throw new Error(v.note || "the bot cannot post in this group");
            return { ok: true };
          }
          await store.putTarget(n);
          return { ok: true };
        }
        if (what === "target_delete") { await store.deleteTarget(chatId); return { ok: true }; }
        if (what === "verify") {
          if (!t) throw new Error("unknown group");
          const v = await P.verifyTarget(deps.bot.api as never, t, Number(String(deps.botRow.token).split(":")[0]));
          await store.putTarget(v.t);
          return { ok: v.ok, note: v.note };
        }
        if (what === "connector_add") {
          if (!C.isPromoKind(body.kind)) throw new Error("unknown connector");
          const c = C.newConnector(model, body.kind, String(body.name || body.kind), body.target || body.url || "");
          if (body.approval) c.approval = C.isApproval(body.approval) ? body.approval : "draft";
          const secret = String(body.secret || body.token || (c.kind === "webhook" ? c.target : "") || "").trim();
          if (c.kind !== "webhook" && !secret) throw new Error("a secret is required to link this connector (it is stored encrypted and never shown again)");
          if (c.kind === "webhook" && !c.target) throw new Error("webhook needs an HTTPS URL");
          c.linked = Boolean(secret || c.target);
          await connectors.put(c, secret || undefined);
          return { ok: true, connector: await connectors.get(c.id) };
        }
        if (what === "connector_update") {
          const c = await connectors.get(String(body.id || ""));
          if (!c) throw new Error("unknown connector");
          const n = { ...c };
          if (body.name != null) n.name = String(body.name).slice(0, 80);
          if (body.target != null || body.url != null) n.target = C.normTarget(n.kind, body.target != null ? body.target : body.url);
          if (body.enabled != null) n.enabled = Boolean(body.enabled);
          if (body.approval != null) { if (!C.isApproval(body.approval)) throw new Error("approval is draft or auto"); n.approval = body.approval; }
          if (body.label != null) n.label = String(body.label).slice(0, 80);
          if (body.cadenceH != null) n.cadenceH = P.normTargetSettings({ cadenceH: body.cadenceH }).cadenceH ?? n.cadenceH;
          const secret = (body.secret != null || body.token != null) ? String(body.secret != null ? body.secret : (body.token || "")).trim() : "";
          if (secret) n.linked = true;
          await connectors.put(n, secret || undefined);
          return { ok: true };
        }
        if (what === "connector_delete") { await connectors.remove(String(body.id || "")); return { ok: true }; }
        if (what === "draft_approve") {
          const r = await C.approveDraft({
            draftId: String(body.id || ""), store: connectors, model,
            log: (row) => store.log(row),
          });
          if (r.result !== "sent") throw new Error(r.note || r.result);
          return { ok: true, ...r };
        }
        if (what === "draft_reject") { await C.rejectDraft(connectors, String(body.id || "")); return { ok: true }; }
        if (what === "preview") return { ok: true, ...(await P.preview(store, chatId, Number(body.projectId))) };     // sends nothing
        if (what === "suggest") {
          // our own active bots (the owner's), with their real @username from Telegram: one tap adds one as a project
          const { prisma } = await import("@/lib/prisma");
          const { ownerIds } = await import("@/lib/coderAuth");
          const { Bot } = await import("grammy");
          const rows = await prisma.bot.findMany({ where: { isActive: true, ownerId: { in: ownerIds() }, NOT: { id: deps.botRow.id } }, take: 30, orderBy: { created_at: "desc" } });
          const have = new Set((await store.projects()).map((x) => x.link.toLowerCase()));
          const out: { title: string; link: string; template: string }[] = [];
          await Promise.all(rows.map(async (r) => {
            const me = await Promise.race([new Bot(r.token).api.getMe(), new Promise<null>((ok) => setTimeout(() => ok(null), 6000))]).catch(() => null);
            if (!me?.username) return;
            const link = `https://t.me/${me.username}`;
            if (!have.has(link.toLowerCase())) out.push({ title: me.first_name || me.username, link, template: r.template });
          }));
          return { ok: true, suggestions: out };
        }
        throw new Error("unknown action");
      } catch (e) { if (e instanceof AppError) throw e; throw new AppError(400, String((e as Error)?.message || e).slice(0, 200)); }
    }
    case "mesh_flag": {
      // every user's Mini App polls this: the owner's one switch decides whether devices join the mesh (default off)
      const M = await import("@/lib/meshPolicy");
      return { on: await M.meshDevicesOn(db) };
    }
    case "mesh_devices": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const M = await import("@/lib/meshPolicy");
      if (typeof body.on === "boolean") await M.setMeshDevices(body.on, db);
      return { on: await M.meshDevicesOn(db, true) };
    }
    case "ai_supply": {
      // owner's switches for the AI supply of the projects (dating, ads, media, store) and the engine order (Groq first, Sham Pro as the backup): src/lib/aiSupply.ts
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const S = await import("@/lib/aiSupply");
      if (body.projects !== undefined || body.engine !== undefined) await S.setAiSupply({ projects: body.projects as any, engine: body.engine as any }, db);
      const A = await import("@/lib/aiAssist");
      return { supply: await S.aiSupply(db, true), stats: A.aiEngineStats() };
    }
    case "ai_supply_test": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const A = await import("@/lib/aiAssist");
      return { ping: await A.aiPing() };
    }
    case "mesh_vet": {
      // Device mesh nodes (src/lib/meshNode.ts, on for everybody only while the owner's switch is on): the owner deny list applies to every
      // user's node, but its patterns stay private, so the device sends the commands of the lessons it would keep or share and gets back
      // only allowed / refused. With the switch off every command is refused (fail closed).
      const raw: unknown[] = Array.isArray(body.commands) ? body.commands.slice(0, 200) : [];
      if (!(await (await import("@/lib/meshPolicy")).meshDevicesOn(db))) return { reasons: raw.map(() => "mesh off") };
      const P = await import("@/lib/tldmPolicy");
      // The device mesh is not per model: it refuses any pattern ANY model's owner deny-list bans.
      for (const m of P.TLDM_MODELS) await P.refreshTldmPolicy(db, m).catch(() => null);
      const deny = P.tldmOwnerDenyListAll();
      return { reasons: raw.map((c) => (P.tldmDeniedByOwner(String(c ?? "").slice(0, 500), deny) ? "owner deny-list" : "")) };
    }
    case "settings": {
      // Model selection is routing-critical: never turn a DB read failure into a fake default-Nova state.
      const st = await loadStateStrict(chatId, db);
      if (typeof selectedModel === "string") {
        // the one place a model is chosen: a user may pick only what the owner made visible; Sham stays the owner's until the owner switches it on for everyone
        const { listModels, chooseModel } = await import("@/lib/coderModels");
        if (!chooseModel(st, await listModels(db), selectedModel, user.tier === "owner")) throw new AppError(400, "model not available");
        // Model switching changes routing only. Never import or copy the previous model's conversation.
        // Account-linked connectors are not inherited by Nova 2; that model requires its own integration store.
      }
      // thinking / speed / media generation belong to ONE model: the one named in body.for, else the selected one (after a switch in this same call, the new one)
      const accIn = normalizePref(body.accuracy);
      const polIn = normalizeThinkPolicy(body.policy);
      if (typeof body.think === "boolean" || polIn || accIn || typeof body.auto === "boolean") {
        const { listModels, setModelSettings, canonModelId } = await import("@/lib/coderModels");
        const target = canonModelId(typeof body.for === "string" ? body.for : st.model) || defaultModelId();
        const known = await listModels(db);
        const m = known.find((x) => x.id === target);
        if (!m || !modelUsableBy(m, user.tier === "owner")) throw new AppError(400, "model not available");
        const eff = setModelSettings(st, target, { think: typeof body.think === "boolean" ? body.think : undefined, accuracy: accIn, policy: polIn, auto: typeof body.auto === "boolean" ? body.auto : undefined });
        if (target === "coder") { st.think = eff.think; st.accuracy = eff.accuracy; }           // Nova's own values also stay in the old fields (older readers, forks)
      }
      if (typeof body.tldm === "boolean") {
        const { setTldmEnabled, canonModelId } = await import("@/lib/coderModels");
        const target = canonModelId(typeof body.for === "string" ? body.for : selectedModel) || defaultModelId();
        if (target !== "sham_v2") throw new AppError(403, "T-LDM belongs to Sham Pro (sham_v2) only.");
        setTldmEnabled(st, true);          // built into Sham Pro (owner 2026-11-22): the stored value is always on, whatever the app sends
      }
      // memory / save switches also belong to ONE model (body.for, else the selected one): remember, recall, save
      if (body.memory && typeof body.memory === "object") {
        const { listModels, canonModelId } = await import("@/lib/coderModels");
        const target = canonModelId(typeof body.for === "string" ? body.for : st.model) || defaultModelId();
        const m = (await listModels(db)).find((x) => x.id === target);
        if (!m || !modelUsableBy(m, user.tier === "owner")) throw new AppError(400, "model not available");
        const b = body.memory as Record<string, unknown>;
        setMemorySettings(st, target, { remember: typeof b.remember === "boolean" ? b.remember : undefined, recall: typeof b.recall === "boolean" ? b.recall : undefined, save: typeof b.save === "boolean" ? b.save : undefined });
      }
      if (body.lang === "ar" || body.lang === "en") st.lang = body.lang;
      if (typeof body.tz === "string" && (body.tz === "" || validTimeZone(body.tz))) st.tz = body.tz || undefined;
      if (typeof body.repo === "string" && (body.repo === "" || /^[\w.-]+\/[\w.-]+$/.test(body.repo))) st.repo = body.repo || undefined;
      const { isolateLegacyCarryState } = await import("@/lib/coderChats");
      await isolateLegacyCarryState(chatId, st, db);
      await saveStateStrict(chatId, st, db);
      return { ok: true, model: (st.freei && freeIOn()) ? "freei" : st.model || defaultModelId() };   // the picker confirms the pick by this value; "free i" is only a flag on the chat
    }
    // what Sham / Sham v2 have learned about this user: view, and forget only that (the conversations stay) — the owner's or an exposed Sham only
    case "sham_memory": {
      const { listModels, canonModelId } = await import("@/lib/coderModels");
      const st = await loadState(chatId, db);
      const model = canonModelId(typeof selectedModel === "string" ? selectedModel : st.model);
      const m = (await listModels(db)).find((x) => x.id === model);
      if ((model !== "sham" && model !== "sham_v2" && model !== "qalam") || !m || !modelUsableBy(m, user.tier === "owner")) throw new AppError(400, "model not available");
      if (model === "qalam") {                                   // Qalam keeps its memory in its own server: the screen only shows it, and «forget» asks the model to
        const Q = await import("@/lib/qalamHost");
        const f = deps.fetchImpl || globalThis.fetch;
        if (body.forget === true) return { ok: await Q.qalamForget(String(chatId), f), facts: {} };
        const kept = await Q.qalamMemory(String(chatId), f);
        const facts: Record<string, string> = {};
        if (kept?.turns) facts["رسائل محفوظة"] = String(kept.turns);
        if (kept?.tasks) facts["مهام سابقة"] = String(kept.tasks);
        if (kept?.notes.length) facts["ملاحظاته"] = kept.notes.slice(-5).join(" | ").slice(0, 600);
        return { facts, enabled: kept !== null };
      }
      const M = await import("@/lib/shamMemory");
      const variant = model === "sham_v2" ? "v2" : "v1";
      if (body.forget === true) return { ok: await M.forgetFacts(chatId, db, variant), facts: {} };
      return { facts: await M.shamFacts(chatId, db, variant), enabled: M.shamMemoryEnabled() };
    }
    case "pref_preset": {
      // one tap for the whole confirmation policy: "careful" asks for every category, "default" goes back to the tier defaults,
      // "auto" lets routine categories run but keeps asking for deletes, force-pushes and writes to connected services
      const preset = String(body.preset || "");
      if (!["careful", "default", "auto"].includes(preset)) throw new AppError(400, "bad preset");
      for (const c of CATEGORIES) {
        if (preset === "default") await removePref(chatId, c, "*", "*", db);
        else await setPref(chatId, { category: c, repo: "*", context: "*", policy: preset === "careful" || ["delete", "force", "external"].includes(c) ? "ask" : "allow" }, db);
      }
      return { ok: true, rules: (await loadPrefs(chatId, db)).map(({ chat_key: _k, ...r }: any) => r) };
    }
    case "pref": {
      if (!isCategory(body.category)) throw new AppError(400, "bad category");
      if (body.policy === "default") await removePref(chatId, body.category, body.repo || "*", body.context || "*", db);
      else if (isPolicy(body.policy)) await setPref(chatId, { category: body.category, repo: body.repo || "*", context: body.context || "*", policy: body.policy }, db);
      else throw new AppError(400, "bad policy");
      return { ok: true, rules: (await loadPrefs(chatId, db)).map(({ chat_key: _k, ...r }: any) => r) };
    }
    case "tasks": {
      // a Sham task whose server restarted goes on before stale rows are closed
      if (db === prismaDb) await import("@/lib/shamRun").then((m) => m.shamResumeLost(chatId)).catch(() => 0);
      await (await import("@/lib/coderTasks")).reapStaleTasks(chatId, db);
      const scope = await taskScope(chatId, (await loadState(chatId, db)).model, selectedModel, db);
      const tasks = await scope(await listTasks(chatId, { limit: Number(body.limit) || 30, before: body.before || undefined }, db));
      // step counts are an internal meter: the owner only
      return { tasks: user.tier === "owner" ? tasks : tasks.map(({ steps: _s, ...t }: any) => t), pending: await pendings(chatId, db, selectedModel) };
    }
    case "secret_answer": {
      // the user fills (or cancels) the secure box: the value goes straight to the in-memory vault; the model is told only "stored"
      const slot = String(body.slot || "");
      const V = await import("@/lib/secretVault");
      if (!body.runId) {
        // Sham v1 / v2 (their round ended with the request): the box answers by a short follow-up message that names the secret and never holds its value
        const nm = String(body.name || "");
        if (!V.openSecretRequests(chatId).some((r) => r.name === nm)) throw new AppError(409, "no secret is awaited");
        if (body.cancel) { V.closeSecretRequest(chatId, nm); return { ok: true, cancelled: true, followup: `[الخانة الآمنة] لن أعطيك ${nm} الآن.` }; }
        try { V.putSecret(chatId, nm, String(body.value ?? ""), { ttlMs: Number(body.ttlMinutes) > 0 ? Number(body.ttlMinutes) * 60_000 : undefined }); }
        catch (e) { throw new AppError(400, String((e as Error)?.message || "bad secret").slice(0, 160)); }
        V.closeSecretRequest(chatId, nm);
        return { ok: true, stored: nm, followup: `[الخانة الآمنة] حفظتُ ${nm}. استعمله بكتابة {{secret:${nm}}} في وسيط الأداة ثم أكمل مهمتي.` };
      }
      const st = await loadStateStrict(chatId, db, slot);
      const ask = st.run?.asking;
      if (!st.run || !ask || ask.kind !== "secret" || st.run.id !== String(body.runId || "")) throw new AppError(409, "no secret is awaited");
      const { answerSecretAsk } = await import("@/lib/coderSections");
      if (body.cancel) { await answerSecretAsk(deps.bot, deps.botRow, chatId, st, "cancelled", db, slot); return { ok: true, cancelled: true }; }
      try { V.putSecret(chatId, String(ask.secretName || ""), String(body.value ?? ""), { ttlMs: Number(body.ttlMinutes) > 0 ? Number(body.ttlMinutes) * 60_000 : undefined, label: ask.question }); }
      catch (e) { throw new AppError(400, String((e as Error)?.message || "bad secret").slice(0, 160)); }
      await answerSecretAsk(deps.bot, deps.botRow, chatId, st, "stored", db, slot);
      return { ok: true, stored: ask.secretName };
    }
    case "handoff_done": {
      // Return the user's own screen to the selected model's waiting run; never resume another model's state.
      const note = String(body.note || "").slice(0, 300);
      const cancelled = Boolean(body.cancel);
      if (typeof selectedModel !== "string") throw new AppError(400, "model is required");
      if (!body.runId) {
        if (selectedModel === "nova2") throw new AppError(403, "Nova 2 has no independent computer handoff until its computer Studio is provisioned.");
        const H = await import("@/lib/computerHandoff");
        const h = H.cleanHandoff(body.handoff);
        return { ok: true, followup: H.shamHandoffFollowup(h, note, cancelled) };
      }
      const slot = String(body.slot || "");
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      const finish = async () => {
        const st = await loadStateStrict(chatId, db, slot);
        const ask = st.run?.asking;
        if (!st.run || !ask || ask.kind !== "handoff" || st.run.id !== String(body.runId || "")) throw new AppError(409, "no computer handoff is awaited");
        const { answerHandoffAsk } = await import("@/lib/coderSections");
        await answerHandoffAsk(deps.bot, deps.botRow, chatId, st, { note, cancelled }, db, slot);
      };
      if (selectedModel === "nova2") await withEngineModel(selectedModel, finish);
      else await finish();
      return { ok: true, resumed: true };
    }
    case "secret_list": {
      if (selectedModel === "nova2") throw new AppError(403, "Nova 2's secret vault is not yet independent.");
      const V = await import("@/lib/secretVault");
      return { secrets: V.listSecretNames(chatId) };
    }
    case "secret_delete": {
      if (selectedModel === "nova2") throw new AppError(403, "Nova 2's secret vault is not yet independent.");
      const V = await import("@/lib/secretVault");
      return { ok: V.deleteSecret(chatId, String(body.name || "")) };
    }
    case "screen_offer": {
      if (user.tier !== "owner" || selectedModel === "nova2") return { offer: null };
      return { offer: await (await import("@/lib/coderTasks")).latestScreenOffer(chatId, db) };
    }
    case "task_delete": {
      if (!/^[\w-]{4,40}$/.test(String(body.runId || ""))) throw new AppError(400, "bad run id");
      if (typeof selectedModel !== "string") throw new AppError(400, "model is required");
      const scope = await taskScope(chatId, (await loadState(chatId, db)).model, selectedModel, db);
      const visible = await scope(await listTasks(chatId, { limit: 100 }, db));
      if (!visible.some((t) => t.run_id === String(body.runId))) throw new AppError(404, "task not found in this model");
      const { archiveTask } = await import("@/lib/coderTasks");
      if (!(await archiveTask(chatId, String(body.runId), db))) throw new AppError(409, "the task is still running or does not exist");
      return { ok: true };
    }
    case "events": {
      if (!/^[\w-]{4,40}$/.test(String(body.runId || ""))) throw new AppError(400, "bad run id");
      if (typeof selectedModel !== "string") throw new AppError(400, "model is required");
      const scope = await taskScope(chatId, (await loadState(chatId, db)).model, selectedModel, db);
      const visible = await scope(await listTasks(chatId, { limit: 100 }, db));
      if (!visible.some((t) => t.run_id === String(body.runId))) throw new AppError(404, "task not found in this model");
      const evs = await taskEvents(chatId, body.runId, Number(body.after) || 0, db);
      return { events: user.tier === "owner" ? evs : publicEvents(evs) };
    }
    case "resolve": {
      const answer = body.answer === "yes" || body.answer === "all" || body.answer === "no" ? body.answer : null;
      if (!answer) throw new AppError(400, "bad answer");
      if (typeof selectedModel !== "string") throw new AppError(400, "model is required");
      const scope = await taskScope(chatId, (await loadState(chatId, db)).model, selectedModel, db);
      const active = await scope(await listTasks(chatId, { active: true, limit: 100 }, db));
      if (!active.some((t) => t.run_id === String(body.runId || ""))) throw new AppError(404, "pending task not found in this model");
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      const resolve = () => resolvePending(deps.bot, deps.botRow, chatId, String(body.runId || ""), String(body.nonce || ""), answer, db);
      const ok = selectedModel === "nova2" ? await withEngineModel(selectedModel, resolve) : await resolve();
      return { ok };
    }
    case "stop": {
      const runId = String(body.runId || "");
      if (typeof selectedModel !== "string") throw new AppError(400, "model is required");
      const requestedSlot = typeof body.slot === "string" ? body.slot : "";
      if (["sham", "sham_v1", "sham_v2"].includes(requestedSlot) || requestedSlot.startsWith("donor:") || requestedSlot.startsWith("model:")) {
        const { taskSlot, stopTaskRow } = await import("@/lib/coderTasks");
        const actualSlot = await taskSlot(runId, chatId, db);
        if (actualSlot !== requestedSlot) return { ok: false };
        const scope = await taskScope(chatId, (await loadState(chatId, db)).model, selectedModel, db);
        const visible = await scope(await listTasks(chatId, { active: true, limit: 100 }, db));
        if (!visible.some((t) => t.run_id === runId)) return { ok: false };
        return { ok: await stopTaskRow(chatId, runId, db) };
      }
      const { stopRun } = await sections();
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      const stop = async () => {
        const state = await loadStateStrict(chatId, db, requestedSlot);
        if (!state.run || state.run.id !== runId) return false;
        return stopRun(chatId, requestedSlot, runId, db);
      };
      const ok = selectedModel === "nova2" ? await withEngineModel(selectedModel, stop) : await stop();
      return { ok };
    }
    case "task_stop":
    case "stop_all": {
      // stops one running task (or every running one) from Home: a live Nova run is cancelled like /stop (its Studio job too), any other row is closed in the history
      const { stopRun } = await sections();
      const { stopTaskRow } = await import("@/lib/coderTasks");
      if (typeof selectedModel !== "string") throw new AppError(400, "model is required");
      const scope = await taskScope(chatId, (await loadState(chatId, db)).model, selectedModel, db);
      const all = await listTasks(chatId, { active: true, limit: 100 }, db);
      const scoped = await scope(all);
      const targets = op === "stop_all" ? scoped : scoped.filter((t) => t.run_id === String(body.runId || ""));
      let stopped = 0;
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      for (const t of targets) {
        if (!/^[\w-]{4,60}$/.test(t.run_id)) continue;
        if (!t.run_id.startsWith("sham-") && !String(t.slot || "").startsWith("model:")) {
          const stop = () => stopRun(chatId, t.slot || "", t.run_id, db);
          await (selectedModel === "nova2" ? withEngineModel(selectedModel, stop) : stop()).catch(() => false);
        }
        if (await stopTaskRow(chatId, t.run_id, db)) stopped++;
      }
      return { ok: true, stopped };
    }
    // ---------------------------------------------------------------- conversation threads (src/lib/coderThreads.ts)
    case "threads": {
      const T = await import("@/lib/coderThreads");
      const st = await loadState(chatId, db);
      if (!st.threadId && (st.messages.length || (await listTasks(chatId, { limit: 1 }, db)).length)) await (await sections()).adoptThread(chatId, st, db);
      await tidyBeforeList(chatId, st, db);
      const threads = await T.listThreads(chatId, { limit: Number(body.limit) || 40, before: body.before || undefined }, db);
      // `model` scopes the running / scheduled lists to ONE model (the Mini App always sends the selected one); "all" or none keeps every row
      const scope = await taskScope(chatId, st.model, selectedModel, db);
      const live = await scope(await listTasks(chatId, { active: true, limit: 20 }, db));
      // scheduled / event runs are not conversations: listed on their own
      const runs = (await scope(await listTasks(chatId, { limit: 20 }, db))).filter((t) => t.source !== "interactive");
      const strip = (x: any[]) => (user.tier === "owner" ? x : x.map(({ steps: _s, ...t }) => t));
      return { threads, current: st.threadId || null, currentEmpty: !st.messages.length, live: strip(live), runs: strip(runs), pending: await pendings(chatId, db, selectedModel) };
    }
    case "thread": {
      const T = await import("@/lib/coderThreads");
      const t = await T.getThread(chatId, String(body.id || ""), db);
      if (!t || t.deleted_at) throw new AppError(404, "not found");
      const tasks = await T.threadTasks(chatId, t, db);
      const out: Json[] = [];
      for (const k of tasks.slice(-60)) {
        const evs = await taskEvents(chatId, k.run_id, 0, db);
        const shown = user.tier === "owner" ? evs : publicEvents(evs);
        out.push({ ...k, events: shown.filter((e) => e.kind === "start" || e.kind === "text" || e.kind === "replace" || e.kind === "failed" || e.kind === "confirm" || e.kind === "segment") });
      }
      const st = await loadState(chatId, db);
      return { thread: { id: t.id, title: t.title, legacy: t.legacy, pinned: Boolean(t.pinned), archived: Boolean(t.archived), created_at: t.created_at, updated_at: t.updated_at }, current: st.threadId === t.id, tasks: out };
    }
    case "thread_new":
    case "thread_open": {
      const { switchThread } = await sections();
      try {
        const id = await switchThread(chatId, await loadState(chatId, db), op === "thread_new" ? null : String(body.id || ""), db);
        return { ok: true, id };
      } catch {
        throw new AppError(404, "not found");
      }
    }
    case "thread_rename": {
      const { renameThread } = await import("@/lib/coderThreads");
      if (!(await renameThread(chatId, String(body.id || ""), String(body.title || ""), db))) throw new AppError(400, "bad title");
      return { ok: true };
    }
    case "thread_delete": {
      // hidden from the list, kept in the database; deleting the active conversation opens a fresh one
      const { hideThread } = await import("@/lib/coderThreads");
      const id = String(body.id || "");
      const st = await loadState(chatId, db);
      // the open chat when nothing was said in it yet: it is already "a fresh chat" (never listed), hiding it would hide the conversation the next message goes to
      if (st.threadId === id && !st.messages.length && !st.run) return { ok: true };
      if (st.threadId === id) await (await sections()).switchThread(chatId, st, null, db);
      if (!(await hideThread(chatId, id, db))) throw new AppError(404, "not found");
      return { ok: true };
    }
    // ---------------------------------------------------------------- per-model chat lists (src/lib/coderChats.ts): Nova, Sham and Sham v2 each have their own
    case "chats":
    case "chat_new":
    case "chat_open":
    case "chat_rename":
    case "chat_pin":
    case "chat_archive":
    case "chat_delete":
    case "chat_messages": {
      const C = await import("@/lib/coderChats");
      const { listModels, canonModelId, chooseModel } = await import("@/lib/coderModels");
      const st = await loadState(chatId, db);
      if (op === "chats" && selectedModel === "all") {
        // ONE list for the person: every conversation of every model they may use (Telegram or app), each tagged with its model; any chat can be continued by selecting its model
        await tidyBeforeList(chatId, st, db);
        if (!st.threadId && (st.messages.length || (await listTasks(chatId, { limit: 1 }, db)).length)) await (await sections()).adoptThread(chatId, st, db);
        const knownAll = await listModels(db);
        const selected = canonModelId(st.model) || defaultModelId();
        const archivedAll = body.archived === "only" || body.archived === "include" ? body.archived : "exclude";
        const limit = Number(body.limit) || 60;
        const items: (Awaited<ReturnType<typeof C.chatList>>["items"][number] & { model: string })[] = [];
        for (const m of knownAll) {
          if (!C.isChatModel(m.id) || !modelUsableBy(m, user.tier === "owner")) continue;
          const l = await C.chatList(chatId, st, m.id, { q: typeof body.q === "string" ? body.q : undefined, archived: archivedAll, limit }, db).catch(() => null);
          if (l) for (const x of l.items) items.push({ ...x, model: m.id, current: x.current && m.id === selected });
        }
        items.sort((x, y) => Number(y.pinned) - Number(x.pinned) || String(y.updated_at).localeCompare(String(x.updated_at)));
        return { model: "all", selected, items: items.slice(0, limit), current: st.threadId || null, currentEmpty: !st.messages.length };
      }
      const model = canonModelId(typeof selectedModel === "string" ? selectedModel : st.model) || defaultModelId();
      const known = await listModels(db);
      const m = known.find((x) => x.id === model);
      // the same rule as the model picker: a user sees only the models the owner opened (Sham and Sham v2 are the owner's until their own switch is on)
      if (!C.isChatModel(model) || !m || !modelUsableBy(m, user.tier === "owner")) throw new AppError(400, "model not available");
      const id = String(body.id || "");
      if (op === "chats") {
        await tidyBeforeList(chatId, st, db);
        if (!st.threadId && model === "coder" && (st.messages.length || (await listTasks(chatId, { limit: 1 }, db)).length)) await (await sections()).adoptThread(chatId, st, db);
        const archived = body.archived === "only" || body.archived === "include" ? body.archived : "exclude";
        const one = await C.chatList(chatId, st, model, { q: typeof body.q === "string" ? body.q : undefined, archived, limit: Number(body.limit) || 60 }, db);
        return { model, selected: st.model || defaultModelId(), ...one, items: one.items.map((x) => ({ ...x, model })) };
      }
      if (op === "chat_new" || op === "chat_open") {
        // continuing a chat of another model also selects that model (its tools, settings and connectors are the same user's)
        if (model !== (canonModelId(st.model) || defaultModelId()) && !chooseModel(st, known, model, user.tier === "owner")) throw new AppError(400, "model not available");
        const ok = op === "chat_new" ? Boolean(await C.chatNew(chatId, st, model, db)) : await C.chatOpen(chatId, st, model, id, db);
        if (!ok) throw new AppError(404, "not found");
        await saveState(chatId, st, db);
        return { ok: true, model, ...(op === "chat_open" ? { messages: (await C.chatMessages(chatId, model, id, db)) || [] } : {}) };
      }
      if (op === "chat_rename") {
        if (!(await C.chatRename(chatId, model, id, String(body.title || ""), db))) throw new AppError(400, "bad title");
        return { ok: true };
      }
      if (op === "chat_pin") {
        if (!(await C.chatPin(chatId, model, id, body.pinned !== false, db))) throw new AppError(404, "not found");
        return { ok: true };
      }
      if (op === "chat_archive") {
        if (!(await C.chatArchive(chatId, st, model, id, body.archived !== false, db))) throw new AppError(404, "not found");
        return { ok: true };
      }
      if (op === "chat_delete") {
        const ids = Array.isArray(body.ids) ? body.ids.map(String) : id ? [id] : undefined;
        const spec = ids ? { ids } : Number(body.olderThanDays) > 0 ? { olderThanDays: Number(body.olderThanDays) } : body.archived === true ? { archived: true } : body.all === true ? { all: true } : null;
        if (!spec) throw new AppError(400, "nothing to delete");
        const deleted = await C.chatDelete(chatId, st, model, spec, db);
        await saveState(chatId, st, db);
        return { ok: true, deleted };
      }
      const messages = await C.chatMessages(chatId, model, id, db);
      if (!messages) throw new AppError(404, "not found");
      // The live run of THIS conversation, so the app can stream its text as it is written (Nova tags its run with the thread; Sham now does too).
      const liveTask = (await listTasks(chatId, { active: true, limit: 20, model: model as TaskModelFilter }, db))
        .find((x) => (x as { thread_id?: string | null }).thread_id === id);
      return { model, id, messages, liveRun: liveTask?.run_id || null, liveAfter: 0 };
    }
    case "send": {
      const text = String(body.text || "").trim();
      if (!text) throw new AppError(400, "empty");
      if (text.length > 12000) throw new AppError(400, "task too long (max 12000 characters)");
      const stNow = await loadStateStrict(chatId, db);
      { // The ordinary production model's availability check is unchanged.
        const { listModels, ensureUsableModel } = await import("@/lib/coderModels");
        const verdict = ensureUsableModel(stNow, await listModels(db), user.tier === "owner");
        if (verdict === "blocked") throw new AppError(403, "model not available");
        if (verdict === "moved") await saveState(chatId, stNow, db);
      }
      if (user.tier === "owner" && stNow.freei && freeIOn()) {        // "free i": the AI Agent path, not a model of this app; the answer arrives in the bot chat
        const { sendToFreeI } = await import("@/lib/aiAgentBridge");
        const r = await sendToFreeI(text, chatId);
        if (!r.queued) throw new AppError(503, r.message);
        return { ok: true, queued: true, freei: true, message: r.message, issue: r.issue };
      }
      // Normal messages still use the existing Nova/Sham runner.
      const { startAppTask } = await import("@/lib/coderSections");
      try {
        return { ok: true, ...(await startAppTask(deps.bot, deps.botRow, chatId, text, db)) };
      } catch (e) {
        throw new AppError(503, String((e as Error)?.message || "could not start task").slice(0, 300));
      }
    }
    case "schedules": {
      const lang = (await loadState(chatId, db)).lang || "ar";
      return { schedules: (await listSchedules(chatId, db)).map((s) => publicSchedule(s, lang)) };
    }
    case "schedule_create": {
      const tz = body.tz || (await loadState(chatId, db)).tz || defaultTz();
      const r = await createSchedule(chatId, deps.botRow.id, { title: body.title, prompt: body.prompt, kind: body.kind, recurrence: body.recurrence, tz, repo: body.repo, events: body.events }, db);
      if (!r.ok) throw new AppError(400, r.error);
      return { schedule: publicSchedule(r.schedule), hook: "hook" in r ? r.hook : undefined };
    }
    case "schedule_update": {
      const r = await updateSchedule(chatId, String(body.id || ""), { title: body.title, prompt: body.prompt, recurrence: body.recurrence, tz: body.tz, events: body.events }, db);
      if (!r.ok) throw new AppError(400, r.error);
      return { schedule: publicSchedule(r.schedule) };
    }
    case "schedule_pause": {
      const s = await setPaused(chatId, String(body.id || ""), Boolean(body.paused), db);
      if (!s) throw new AppError(404, "not found");
      return { schedule: publicSchedule(s) };
    }
    case "schedule_delete": {
      const r = await deleteSchedule(chatId, String(body.id || ""), body.confirm === true, db);
      if (r === "not_found") throw new AppError(404, "not found");
      return { result: r };
    }
    case "schedule_run": {
      const s = await getSchedule(String(body.id || ""), db);
      const { coderChatKey } = await import("@/lib/coderAuth");
      if (!s || s.chat_key !== coderChatKey(chatId)) throw new AppError(404, "not found");
      const r = await startScheduledRun(deps.bot, deps.botRow, chatId, { scheduleId: s.id, title: s.title, prompt: s.kind === "cron" ? cronPrompt(s) : s.prompt, source: "scheduled" }, db);
      return { result: r };
    }
    case "github_start": {
      if (!oauthConfigured()) throw new AppError(400, "GitHub sign-in is not configured on the server yet — paste a fine-grained token instead");
      // the registered callback, never the address the request came through (src/lib/coderConnectors.ts siteBase)
      const c = await import("@/lib/coderConnectors");
      try {
        return { url: c.connectorStartUrl(chatId, "github") };
      } catch {
        return { url: oauthStartUrl(chatId, `${c.siteBase()}/api/coder/app/github/callback`) };
      }
    }
    case "github_token": {
      const token = String(body.token || "").trim();
      if (!/^(github_pat_[A-Za-z0-9_]{20,}|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,})$/.test(token)) throw new AppError(400, "that does not look like a GitHub token");
      const u = await ghUser(token, deps.fetchImpl || globalThis.fetch);
      if (!u) throw new AppError(400, "GitHub rejected this token");
      await saveConnection(chatId, "github", token, u.login, db);
      return { ok: true, login: u.login };
    }
    case "plans":
    case "billing": {
      // regular users: plan name, one overall percentage and the plans on sale (no meters, no counts — owner's rule 2026-10-21).
      // The owner also gets the full meters and every plan for pricing.
      const { listPlans, usageSummary, METRIC_LABEL, publicUsage, publicPlans } = await import("@/lib/coderPlans");
      const count = (await listSchedules(chatId, db)).length;
      const usage = await usageSummary(chatId, db, Date.now(), { schedules: count });
      const plans = await listPlans(db);
      const out: Json = { usage: publicUsage(usage), plans: publicPlans(plans, usage.plan.id), payments: "stars" };
      if (user.tier === "owner") out.owner = { usage, plans, labels: METRIC_LABEL };
      return out;
    }
    case "buy": {
      const { createPlanInvoice } = await import("@/lib/coderStars");
      try {
        return { url: await createPlanInvoice(deps.bot, chatId, String(body.planId || ""), db) };
      } catch (e) {
        throw new AppError(400, String((e as Error).message || "تعذّر إنشاء الفاتورة"));
      }
    }
    // ---------------------------------------------------------------- models (src/lib/coderModels.ts)
    case "models": {
      const { listModels, publicModels, ownerModels } = await import("@/lib/coderModels");
      const st = await loadState(chatId, db);
      const all = await listModels(db);
      return {
        models: publicModels(all, (st.freei && freeIOn()) ? "freei" : st.model),
        ...(user.tier === "owner" ? {
          owner: ownerModels(all, (st.freei && freeIOn()) ? "freei" : st.model),
        } : {}),
      };
    }
    case "model_health": {
      const { modelHealth } = await import("@/lib/modelHealth");
      return { health: await modelHealth() };
    }
    case "mode_force": {
      // the owner's mode override (src/lib/modeForce.ts): { for: model id, mode: "fast" | "balanced" | "precise" | "" (clear) }; read-only without `mode`. Owner only.
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const F = await import("@/lib/modeForce");
      const { canonModelId } = await import("@/lib/coderModels");
      if (typeof body.mode === "string" || body.mode === null) {
        const target = canonModelId(typeof body.for === "string" ? body.for : undefined) || defaultModelId();
        await F.setForcedMode(target, body.mode, db);
      }
      return { forced: await F.refreshForced(db, true) };
    }
    case "lessons": {
      // the owner's finished runs kept as training examples (coderLessons.ts): how many, and the JSON Lines to take
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const L = await import("@/lib/coderLessons");
      if (body.clear === true) await L.clearLessons(db);
      const stats = await L.lessonStats(db);
      return body.export === true ? { ...stats, ...(await L.exportLessons(db, Number(body.limit) || 200)) } : stats;
    }
    case "tldm_policy": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const P = await import("@/lib/tldmPolicy");
      // T-LDM has no on/off switch (it is automatic for everybody); the owner's deny-list is the only policy. for:"all" keeps one list on every T-LDM model.
      if (body.for === "all") {
        if (body.deny !== undefined) for (const m of ["sham_v2", "coder"]) await P.setTldmOwnerDenyList(body.deny, db, m);
        return { policy: await P.refreshTldmPolicy(db, "sham_v2", true) };
      }
      const polModel = typeof body.for === "string" ? body.for : (body.model ?? "sham_v2");
      if (body.deny !== undefined) await P.setTldmOwnerDenyList(body.deny, db, polModel);
      return { policy: await P.refreshTldmPolicy(db, polModel, true) };
    }
    case "model_update": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { updateModel } = await import("@/lib/coderModels");
      try {
        return { model: await updateModel(String(body.id || ""), { visible: body.visible, price_stars: body.price_stars, name: body.name }, db) };
      } catch (e) {
        throw new AppError(400, String((e as Error).message));
      }
    }
    case "plan_update": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { upsertPlan } = await import("@/lib/coderPlans");
      try {
        return { plan: await upsertPlan({ id: String(body.id || ""), name: body.name, price_label: body.price_label, price_cents: body.price_cents, currency: body.currency, limits: body.limits, sort: body.sort, active: body.active, price_stars: body.price_stars, days: body.days }, db) };
      } catch (e) {
        throw new AppError(400, String((e as Error).message));
      }
    }
    case "plan_assign": {
      // manual assignment by the owner (until a payment provider exists): Telegram user id, plan, days (0 = no end)
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { listPlans, setSubscription } = await import("@/lib/coderPlans");
      const target = Number(body.userId);
      if (!Number.isSafeInteger(target) || target <= 0) throw new AppError(400, "bad user id");
      if (!(await listPlans(db)).some((p) => p.id === body.planId)) throw new AppError(400, "no such plan");
      await setSubscription(target, String(body.planId), Number(body.days) || null, "manual", db);
      return { ok: true };
    }
    case "memories": {
      const { listMemoriesStrict } = await import("@/lib/coderMemory");
      let rows: Awaited<ReturnType<typeof listMemoriesStrict>>;
      try { rows = await listMemoriesStrict(await memoryOwnerOf(chatId, body, db), db); }
      catch { throw new AppError(503, "memory storage unavailable"); }
      return { memories: rows.map(({ id, scope, kind, text, source_run, created_at, updated_at }) => ({ id, scope, kind, text, source_run, created_at, updated_at })) };
    }
    case "memory_add": {
      const { saveMemory } = await import("@/lib/coderMemory");
      const r = await saveMemory(await memoryOwnerOf(chatId, body, db), { text: String(body.text || ""), kind: body.kind, repo: body.repo, source: "app" }, db);
      if (r.action === "invalid") throw new AppError(400, "text too short");
      if (r.action === "error") throw new AppError(503, "memory storage unavailable; nothing was saved");
      return { ok: true, ...r };
    }
    case "memory_update": {
      const { updateMemory } = await import("@/lib/coderMemory");
      try {
        const updated = await updateMemory(await memoryOwnerOf(chatId, body, db), Number(body.id), { text: body.text, kind: body.kind, scope: body.repo !== undefined ? (body.repo ? `repo:${body.repo}` : "global") : undefined }, db);
        if (!updated) throw new AppError(404, "no such memory");
      } catch (e) {
        if (e instanceof AppError) throw e;
        throw new AppError(503, "memory storage unavailable; nothing was updated");
      }
      return { ok: true };
    }
    case "memory_delete": {
      const { deleteMemory } = await import("@/lib/coderMemory");
      try {
        const deleted = await deleteMemory(await memoryOwnerOf(chatId, body, db), Number(body.id), db);
        if (!deleted) throw new AppError(404, "no such memory");
      } catch (e) {
        if (e instanceof AppError) throw e;
        throw new AppError(503, "memory storage unavailable; nothing was deleted");
      }
      return { ok: true };
    }
    // ---------------------------------------------------------------- owner control panel (src/lib/coderPanel.ts)
    case "panel": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { panel } = await import("@/lib/coderPanel");
      return await panel(db, deps.fetchImpl || globalThis.fetch);
    }
    // training overview: per-platform working / stalled / stopped trainers and each model's own self-training result (src/lib/trainingCensus.ts, selfTrainStatus.ts)
    // the owner's ONE report goes to this chat in Telegram (src/lib/ownerReport.ts): a summary and one message per model
    case "owner_report_send": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { ownerReports } = await import("@/lib/ownerReport");
      const parts = await ownerReports(db, deps.fetchImpl || globalThis.fetch);
      for (const part of parts) await deps.bot.api.sendMessage(chatId, part);
      return { ok: true, sent: parts.length };
    }
    case "qalam_host": {
      // Qalam's own server: is it up, which checkpoint (step) it holds right now, and what the training rounds have published (read only). Owner, or anyone while the owner has opened Qalam to users.
      await qalamAccess(user.tier === "owner", db);
      const { qalamHealth } = await import("@/lib/qalamHost");
      const { qalamStatus } = await import("@/lib/coderPanel");
      const [host, pub] = await Promise.all([qalamHealth(deps.fetchImpl || globalThis.fetch), qalamStatus(deps.fetchImpl || globalThis.fetch).catch(() => null)]);
      return { host, published: pub ? { started: pub.started, step: pub.last?.end_step ?? null, held_loss: pub.last?.held_after ?? null, decision: pub.last?.decision ?? null, at: pub.last?.t ?? null } : null } as Json;
    }
    case "qalam_chat": {
      // ONE message to Qalam's own server and its answer, word for word. The Mini App's Qalam screen is the only caller; nothing is added to the prompt and nothing falls back to another model.
      await qalamAccess(user.tier === "owner", db);
      const text = String(body.text || "").trim();
      if (!text) throw new AppError(400, "empty");
      if (text.length > 4000) throw new AppError(400, "message too long (max 4000 characters)");
      const { qalamChat } = await import("@/lib/qalamHost");
      const r = await qalamChat(text, { owner: user.tier === "owner", maxNew: Math.max(1, Math.min(160, Number(body.max_new) || 80)), temperature: Number.isFinite(Number(body.temperature)) ? Math.max(0, Math.min(2, Number(body.temperature))) : 0.7 }, deps.fetchImpl || globalThis.fetch);
      return r as unknown as Json;
    }
    case "qalam_status": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { qalamStatus } = await import("@/lib/coderPanel");
      return await qalamStatus(deps.fetchImpl || globalThis.fetch) as Json;
    }
    // the owner's view of the bots' automatic approvals (dating, ads, jobs, media, paid orders): src/lib/autoApprove/audit.ts. Read-only.
    case "auto_decisions": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const A = await import("@/lib/autoApprove/audit");
      const [rows, stats] = await Promise.all([A.listDecisions({ limit: Number(body.limit) || 60, bot: typeof body.bot === "string" ? body.bot : undefined }), A.decisionStats(7)]);
      return { rows, stats } as unknown as Json;
    }
    case "owner_training": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { trainingOverview } = await import("@/lib/coderPanel");
      return await trainingOverview(deps.fetchImpl || globalThis.fetch) as Json;
    }
    // the owner's media engine view: which engine makes image / speech / video for each model, and whether each Studio behind it is alive (src/lib/mediaEngines.ts)
    case "media_status": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { mediaEngineStatus } = await import("@/lib/mediaEngines");
      return await mediaEngineStatus(db, deps.fetchImpl || globalThis.fetch);
    }
    // choose Sham v2's / the old Sham's own media engine (each model has its own; Nova has none to choose)
    case "media_engine": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const E = await import("@/lib/shamMediaEngine");
      const model = selectedModel === "sham" || selectedModel === "sham_v2" ? selectedModel : null;
      if (!model) throw new AppError(400, "model must be sham or sham_v2");
      try { await E.setShamEngine(model, body.engine as never, db); } catch (e) { throw new AppError(400, String((e as Error).message)); }
      return { model, engine: await E.shamEngine(model, db) };
    }
    case "panel_action": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { panelAction } = await import("@/lib/coderPanel");
      return await panelAction(String(body.action || ""), deps.fetchImpl || globalThis.fetch);
    }
    case "box": {                       // the owner's own screen of the model's free computer (shell, files, jobs): the same private session the model works in
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const model = computerModelOf(String(selectedModel || defaultModelId()));
      const args = (body.args && typeof body.args === "object" ? body.args : {}) as Record<string, unknown>;
      const { boxRaw } = await import("@/lib/computerBox");
      return await boxRaw(model, computerSessionOf(chatId, model), args as never, deps.fetchImpl || globalThis.fetch) as Json;
    }
    case "desktop": {                    // real graphical desktop in this model's own Studio; never shares another model's runtime
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const model = computerModelOf(String(selectedModel || defaultModelId()));
      const args = (body.args && typeof body.args === "object" ? body.args : {}) as Record<string, unknown>;
      const { desktopDo } = await import("@/lib/desktopComputer");
      return await desktopDo(model, computerSessionOf(chatId, model), args as never, deps.fetchImpl || globalThis.fetch) as Json;
    }
    case "sham_coordinate": {            // Sham Pro's coordinator inside its OWN Studio; owner only; never another model's Studio
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      if (String(selectedModel || "") !== "sham_v2") throw new AppError(400, "the coordinator belongs to Sham Pro");
      const { shamCoordinate, shamVariant } = await import("@/lib/shamStudio");
      const act = String(body.action || "status") === "start" ? "start" : "status";
      return await shamVariant.run("v2", () => shamCoordinate(act, {
        goal: String(body.goal || ""), taskId: String(body.task_id || ""), session: `coord-sham_v2-${chatId}`,
        file: String(body.file || ""), studio: body.studio ? String(body.studio) : undefined, owner: true,
      })) as Json;
    }
    case "browser": {                    // headless browser API, separate from the graphical desktop
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const model = computerModelOf(String(selectedModel || defaultModelId()));
      const args = (body.args && typeof body.args === "object" ? body.args : {}) as Record<string, unknown>;
      const { browserOwnStudioFor, cleanBrowserArgs, studioCall } = await import("@/lib/browserComputer");
      const base = browserOwnStudioFor(model);            // Nova family: the Mini App computer; the Shams browse inside their own embedded computer (op desktop), never Nova's hub
      const clean = cleanBrowserArgs(args as never);
      if (!base || !clean) throw new AppError(400, !base ? "this model has no computer Studio" : "unknown browser action");
      try { return await studioCall(base, "browser_do", { ...clean, session: computerSessionOf(chatId, model), screenshot: true }, deps.fetchImpl || globalThis.fetch, 100_000) as Json; }
      catch (error) { return { ok: false, error: String((error as Error)?.message || error).slice(0, 240) } as Json; }
    }
    case "status": {
      // the model Studio(s) + the health of every failover chain (sandbox backends, search engines)
      const { coderStatus, coderStudioUrls } = await import("@/lib/openCoderStudio");
      const status = await coderStatus().catch(() => null);
      // users: is the service up — nothing about servers, models or backends
      if (user.tier !== "owner") return { available: Boolean(status) };
      const { sandboxHealth } = await import("@/lib/coderSandbox");
      const { searchHealth } = await import("@/lib/coderWeb");
      return { available: Boolean(status), status, studios: coderStudioUrls().length, sandbox: sandboxHealth(), search: searchHealth() };
    }
    case "stalls": {
      if (user.tier !== "owner") throw new AppError(403, "owner only");
      const { recentStalls } = await import("@/lib/coderStall");
      return { stalls: await recentStalls(30, db) };
    }
    // ---------------------------------------------------------------- connectors (src/lib/coderConnectors.ts)
    case "connectors": {
      if (selectedModel === "nova2") return { connectors: [], mcp: [], presets: [], isolated: true, note: "Nova 2's connectors are separate from Nova's and have not been provisioned yet." };
      const c = await import("@/lib/coderConnectors");
      const ownerEnv = user.tier === "owner" && Boolean((process.env.CODER_GITHUB_TOKEN || "").trim());
      const mcp = await c.listMcpServers(chatId, db);
      const have = new Set(mcp.map((m) => m.url));
      const presets = c.MCP_PRESETS.map((p) => ({ id: p.id, name: p.name, desc: p.desc, token: p.token, tokenHelp: p.tokenHelp || null, added: have.has(new URL(p.url).origin) }));
      const list = await c.listConnectors(chatId, { githubOwnerEnv: ownerEnv }, db);
      // only the owner sees how to switch the sign-in flow on (creating the OAuth app is the owner's, one time per service)
      const connectors = list.map((v) => {
        const d = c.connectorById(v.id)!;
        return user.tier === "owner" && !v.oauth ? { ...v, setup: { create: d.createUrl, callback: c.callbackUrl(d.id), env: [d.env.id, d.env.secret, ...(!c.tokenStorageReady() ? ["CODER_TOKEN_KEY"] : [])], scope: d.scope, storageKeyRequired: !c.tokenStorageReady() } } : v;
      });
      return { connectors, mcp, presets };
    }
    case "connector_start": {
      const c = await import("@/lib/coderConnectors");
      const d = c.connectorById(String(body.id || ""));
      if (!d) throw new AppError(404, "unknown connector");
      if (!c.tokenStorageReady()) throw new AppError(503, "secure connector storage is not configured; the owner must set CODER_TOKEN_KEY in the deployment environment");
      if (!c.connectorReady(d)) throw new AppError(400, "sign-in is not set up for this service yet; link it with a token instead");
      return { url: c.connectorStartUrl(chatId, d.id) };
    }
    case "connector_link": {
      // linking with a personal token the user created in their own account (checked with the service before it is stored)
      const c = await import("@/lib/coderConnectors");
      const id = String(body.id || "");
      if (!c.connectorById(id)) throw new AppError(404, "unknown connector");
      try {
        return { ok: true, ...(await c.linkWithToken(chatId, id, String(body.token || ""), db, deps.fetchImpl || globalThis.fetch)) };
      } catch (e) {
        if (e instanceof c.ConnectorError) throw new AppError(400, e.message);
        throw e;
      }
    }
    case "connector_test": {
      const c = await import("@/lib/coderConnectors");
      const id = String(body.id || "");
      if (!c.connectorById(id)) throw new AppError(404, "unknown connector");
      const ownerToken = user.tier === "owner" ? (process.env.CODER_GITHUB_TOKEN || "").trim() : "";
      return await c.testConnector(chatId, id, { ownerToken }, db, deps.fetchImpl || globalThis.fetch);
    }
    case "connector_disconnect": {
      const c = await import("@/lib/coderConnectors");
      if (!c.connectorById(String(body.id || ""))) throw new AppError(404, "unknown connector");
      await c.disconnectConnector(chatId, String(body.id), db, deps.fetchImpl || globalThis.fetch);
      return { ok: true };
    }
    case "mcp_add": {
      const c = await import("@/lib/coderConnectors");
      const { checkUrl } = await import("@/lib/coderWeb");
      const preset = body.preset ? c.mcpPresetById(String(body.preset)) : null;
      if (body.preset && !preset) throw new AppError(400, "unknown preset");
      if (preset?.token === "required" && !String(body.token || "").trim()) throw new AppError(400, "token required");
      try {
        return { server: await c.addMcpServer(chatId, preset ? preset.url : String(body.url || ""), String(body.token || ""), preset ? preset.name : String(body.label || ""), db, deps.fetchImpl ? undefined : async (u) => { const r = await checkUrl(u); return r.ok ? { ok: true } : { ok: false, why: r.why }; }) };
      } catch (e) {
        throw new AppError(400, String((e as Error).message));
      }
    }
    case "mcp_remove": {
      const c = await import("@/lib/coderConnectors");
      try {
        await c.removeMcpServer(chatId, String(body.id || ""), db);
      } catch (e) {
        throw new AppError(400, String((e as Error).message));
      }
      return { ok: true };
    }
    case "repos": {
      let githubToken = "";
      if (selectedModel === "nova2") {
        const { secretCached } = await import("@/lib/hostedSecrets");
        githubToken = (process.env.NOVA2_GITHUB_TOKEN || secretCached("AI_NOVA2_GITHUB_TOKEN") || "").trim();
      } else {
        const { resolveConnections } = await import("@/lib/coderAuth");
        githubToken = (await resolveConnections(chatId, db)).github?.token || "";
      }
      if (!githubToken) return { repos: [] };
      const q = String(body.q || "").toLowerCase();
      const r = await (deps.fetchImpl || globalThis.fetch)(`https://api.github.com/user/repos?per_page=100&sort=updated&affiliation=owner,collaborator,organization_member`, { headers: { Authorization: `Bearer ${githubToken}`, Accept: "application/vnd.github+json", "User-Agent": "coder-bot" }, signal: AbortSignal.timeout(12000) }).catch(() => null);
      const list = r && r.status === 200 ? ((await r.json().catch(() => [])) as any[]) : [];
      return {
        repos: list
          .map((x) => ({ full_name: String(x.full_name), private: Boolean(x.private), default_branch: String(x.default_branch || ""), pushed_at: x.pushed_at || null, description: String(x.description || "").slice(0, 140) }))
          .filter((x) => !q || x.full_name.toLowerCase().includes(q))
          .slice(0, 100),
      };
    }
  }
  throw new AppError(404, `unknown op ${op}`);
}

export const tierOf = (chatId: number) => tierFor(chatId);

/** Task history as a regular user sees it: no loop-detector entries, no internal error texts. */
export function publicEvents<T extends { kind: string; text: string }>(evs: T[]): T[] {
  return evs
    .filter((e) => e.kind !== "stall")
    .map((e) => (e.kind === "failed" ? { ...e, text: "تعذّر إكمال هذه الخطوة." } : e.kind === "segment" ? { ...e, text: e.text.split("\n").slice(1).join("\n") || e.text } : e));
}
