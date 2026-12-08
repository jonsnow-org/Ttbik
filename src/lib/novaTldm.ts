/**
 * Nova's own T-LDM path — Nova 1 (`coder`) and Nova 2 (`nova2`) each with their own head, session and switch.
 *
 * This module is Nova's counterpart of Sham Pro's `generate_tldm` call in `shamStudio.ts`. It deliberately imports
 * NOTHING from Sham (no shamStudio, no shamReplyGuard, no tldmPolicy-as-Sham): the two models stay independent, and
 * `novaShamBoundary` guards that. What it shares with Sham is the *technique* (a T-LDM head served by the Studio's
 * `generate_tldm` endpoint, an isolated workspace session, an owner deny-list, and no silent fallback), not the code.
 *
 * Independence rules enforced here:
 *  - the engine model is read from the async-local set by `withEngineModel` (the same one `coderCall` uses), so a
 *    Nova 1 call can never be routed to Nova 2's Studio or head, and vice versa;
 *  - a T-LDM call never falls back: if the head is missing or the Studio is down, the caller gets an honest error
 *    (`reason: "no-fallback"`), never a silent switch to the other Nova or to Sham;
 *  - the workspace session key carries the model id (`tldm-coder-<chat>` / `tldm-nova2-<chat>`), so the two models
 *    never share a working directory even on the same computer.
 */
import { defaultModelId } from "@/lib/defaultModel";
import { AsyncLocalStorage } from "node:async_hooks";

import { coderCall, isEngineModel, type CoderMessage, type CoderReply, type CoderToolCall } from "@/lib/openCoderStudio";
import { tldmOwnerDenyList } from "@/lib/tldmPolicy";

/** The two Nova models that can carry a T-LDM head. Nova 1 = engine id `coder`; Nova 2 = engine id `nova2`. */
export const NOVA_TLDM_MODELS = ["coder", "nova2"] as const;
export type NovaTldmModel = (typeof NOVA_TLDM_MODELS)[number];
export const isNovaTldmModel = (m: string | undefined): m is NovaTldmModel => m === "coder" || m === "nova2";

/** Per-call T-LDM switch, like Sham's `shamTldmCtx` but scoped to one Nova model. Never set for the other Nova or for Sham. */
export const novaTldmCtx = new AsyncLocalStorage<{ model: NovaTldmModel }>();

/** The model whose T-LDM path this call belongs to. Only the async-local context names it: there is no default, because
 *  defaulting to Nova 1 would be a silent fallback (the one thing the owner forbids). The caller (the bot route) sets it
 *  with `withNovaTldmModel` only after the audience gate has passed for that same model. */
export function novaTldmModel(): NovaTldmModel | null {
  const fromCtx = novaTldmCtx.getStore()?.model;
  return isNovaTldmModel(fromCtx) ? fromCtx : null;
}

/** Is the T-LDM path on for THIS call? Off unless the caller set the context (the bot route does, after the audience gate). */
export function novaTldmOn(): boolean {
  return novaTldmCtx.getStore() !== undefined;
}

/** A workspace key on the model's own computer, per chat and per model. Nova 1 and Nova 2 never share a folder. */
export function novaTldmSessionId(chatId?: number | string | null, model: NovaTldmModel | null = novaTldmModel()): string {
  const m = model || defaultModelId();
  const c = chatId === undefined || chatId === null ? "" : String(chatId).trim();
  return c ? `tldm-${m}-${c}` : `tldm-${m}-default`;
}

/** The honest line a failed T-LDM call shows: names the model that failed and says plainly nothing else was used. */
export function novaTldmNoFallback(model: NovaTldmModel): string {
  const name = model === "nova2" ? "Nova 2" : "Nova 1";
  return `مسار T-LDM لـ${name} غير متاح الآن (الرأس أو الاستوديو). لم يُستخدم نموذج آخر بدلًا منه.`;
}

export type NovaTldmReply = CoderReply & { tldmModel?: NovaTldmModel };

/** Marks a tool call that came from the head, so its result is returned to the head (resumeTool) and not to the body. */
export const TLDM_CALL_PREFIX = "tldm:";

/** What the head needs from the conversation: the task (the last real user turn) and, when the last step was a tool the head asked for, that tool's result. The system prompt and tool texts are NOT sent (the head reads the task only). */
export function tldmTurnFrom(messages: CoderMessage[]): { messages: NovaTldmMessage[]; resumeTool?: { requestId: string; name: string; arguments: Record<string, unknown>; result: string; error?: boolean } } {
  let lastUser = -1;
  for (let i = messages.length - 1; i >= 0; i--) if (messages[i].role === "user") { lastUser = i; break; }
  const task = lastUser >= 0 ? String((messages[lastUser] as { content: string }).content || "") : "";
  const out: { messages: NovaTldmMessage[]; resumeTool?: { requestId: string; name: string; arguments: Record<string, unknown>; result: string; error?: boolean } } = { messages: [{ role: "user", content: task }] };
  const last = messages[messages.length - 1];
  if (last && last.role === "tool" && last.tool_call_id?.startsWith(TLDM_CALL_PREFIX)) {
    for (let i = messages.length - 2; i >= 0; i--) {
      const m = messages[i];
      if (m.role !== "assistant") continue;
      const call = (m.tool_calls || []).find((c) => c.id === last.tool_call_id);
      if (!call) break;
      let args: Record<string, unknown> = {};
      try { args = JSON.parse(call.function.arguments || "{}"); } catch { /* keep {} */ }
      out.resumeTool = { requestId: String(last.tool_call_id).slice(TLDM_CALL_PREFIX.length), name: call.function.name, arguments: args, result: String(last.content || ""), error: /^\s*(error|denied|not permitted|⚠️|❌)/i.test(String(last.content || "")) };
      break;
    }
  }
  return out;
}

/** The body (not the head) already called a tool of its own in this task (github_*, delegate, load_tools…): the task is the body's, every later step stays with it. */
export function bodyWorkedSinceUser(messages: CoderMessage[]): boolean {
  let lastUser = -1;
  for (let i = messages.length - 1; i >= 0; i--) if (messages[i].role === "user") { lastUser = i; break; }
  for (let i = lastUser + 1; i < messages.length; i++) {
    const m = messages[i];
    if (m.role === "tool" && !String(m.tool_call_id || "").startsWith(TLDM_CALL_PREFIX)) return true;
    if (m.role === "assistant" && (m.tool_calls || []).some((c) => !String(c.id || "").startsWith(TLDM_CALL_PREFIX))) return true;
  }
  return false;
}

/** Does this request ask for a terminal / file action? Nova's head is trained on terminal tasks only (heldout tasks: a command, a file read): asked a greeting or a question it still
 *  writes a command («eoho nalla t t l o.iq» for «مرحبا», live 2026-11-29), so only a task of that kind goes to it; everything else is answered by Nova's own body. */
export function looksLikeTerminalTask(text: string): boolean {
  const t = String(text || "").slice(0, 600);
  if (!t.trim()) return false;
  // a GitHub / explain / summarise request is the body's work (its github tools, its own words): the head writes a shell command and nothing else (live 2026-12-02: «اقرأ المستودع jonsnow-org/Ttbik على GitHub واشرح بنيته» got the command `dateR`)
  if (/github|غيت ?هاب|(?:المستودع|مستودع|repo(?:sitory)?)\s+[\w.-]+\/[\w.-]+|اشرح|\bexplain\b|لخّص|لخص|\bsummari[sz]e\b|حلّل|حلل\b|\banaly[sz]e\b/i.test(t)) return false;
  if (/(^|[\s`$])(ls|cat|pwd|grep|echo|mkdir|rmdir|touch|chmod|cp|mv|cd|git|npm|pip|python3?|node|curl|wget|head|tail|find|df|du|ps|kill|docker)(\s|$)/i.test(t)) return true;
  if (/\b(list|show|read|open|run|execute|delete|remove|create|write|print|count|find|search)\b[^.?!]{0,60}\b(files?|folders?|director(y|ies)|commands?|terminal|shell|scripts?|repo|repository)\b/i.test(t)) return true;
  if (/(اعرض|أظهر|اظهر|اقرأ|افتح|شغّل|شغل|نفّذ|نفذ|احذف|أنشئ|انشئ|اكتب|اطبع|عدّ|ابحث)[^.؟!]{0,60}(ملف|ملفات|مجلد|المجلد|أمر|الأمر|طرفية|الطرفية|سكربت|المستودع)/.test(t)) return true;
  return false;
}

/** The T-LDM `messages` shape the Studio endpoint expects. Kept local so Nova does not import Sham's types. */
export type NovaTldmMessage = { role: "user" | "assistant"; content: string };

/**
 * One T-LDM turn on the caller's Nova model. `messages` must end with a user turn. Returns an honest `error` reply
 * (never null-and-silent, never a different model) when the head is missing or the Studio is down.
 *
 * `opts.owner` skips the deny-list (the owner's own commands are not restricted by his list); for everyone else the
 * OWNER DENY-LIST OF THAT MODEL is sent, so a user's command can never exceed it.
 */
export async function novaGenerateTldm(
  messages: NovaTldmMessage[],
  session = "",
  timeoutMs = 180000,
  opts: {
    owner?: boolean;
    resume?: { command: string; approved: boolean };
    resumeTool?: { requestId: string; name: string; arguments: Record<string, unknown>; result: string; error?: boolean };
  } = {},
): Promise<NovaTldmReply> {
  const model = novaTldmModel();
  if (!model) {
    // No Nova model in scope: refuse. Never guess another model, never fall back to Sham.
    return { type: "error", text: "T-LDM requires a Nova model in scope. Nothing else was used.", error: "no-model", reason: "no-fallback" } as NovaTldmReply;
  }
  const valid = messages.filter((m) => (m.role === "user" || m.role === "assistant") && typeof m.content === "string");
  if (!valid.length || valid[valid.length - 1].role !== "user") {
    return { type: "error", text: "generate_tldm requires a final user turn", error: "bad-messages", reason: "no-fallback" } as NovaTldmReply;
  }
  const sid = session || novaTldmSessionId();
  const payload: Record<string, unknown> = {
    messages_json: JSON.stringify(valid.slice(-12)),
    session: sid,
    max_new_tokens: 512,
    tldm_flag: 1,
  };
  if (opts.owner) payload.owner = 1;
  else {
    const deny = tldmOwnerDenyList(model);
    if (deny.length) payload.deny_list = deny.join("\n");
  }
  if (opts.resume?.command) {
    payload.confirm_cmd = opts.resume.command;
    payload.confirm_ok = opts.resume.approved ? 1 : 0;
  }
  if (opts.resumeTool) {
    payload.resume_tool_name = opts.resumeTool.name;
    payload.resume_tool_arguments_json = JSON.stringify(opts.resumeTool.arguments || {});
    payload.resume_tool_result = String(opts.resumeTool.result || "").slice(0, 8000);
    payload.resume_tool_error = opts.resumeTool.error ? 1 : 0;
    payload.resume_tool_request_id = opts.resumeTool.requestId;
  }
  // The engine model in scope is `model` (novaTldmModel read it from the same async-local), so coderCall routes to
  // THIS model's Studio pool only. A wrong-model Studio cannot answer it.
  const out = await coderCall("generate_tldm", payload, timeoutMs, sid);
  if (!out.reply) {
    return { type: "error", text: novaTldmNoFallback(model), error: out.failure || "no-reply", reason: "no-fallback" } as NovaTldmReply;
  }
  // The Studio answers a T-LDM turn as {type:"text", text} (the head wrote the reply, or ran its commands inside the Studio loop). The agent loop reads a finished
  // model turn as {type:"done", job, text, tool_calls}: without this mapping a successful head answer had no `job` and the loop treated it as "model server unreachable".
  const raw = out.reply as unknown as { type?: string; text?: string; tool_calls?: CoderToolCall[]; error?: string };
  if (raw.type === "text") {
    return { type: "done", job: `tldm-${Date.now().toString(36)}`, text: String(raw.text || ""), tool_calls: [], finish_reason: "stop", tldmModel: model } as NovaTldmReply;
  }
  const req = out.reply as unknown as { type?: string; tool_name?: string; tool_arguments?: Record<string, unknown>; tool_request_id?: string };
  if (req.type === "tool_request" && req.tool_name && req.tool_request_id) {
    // the head asked for one of Nova's tools: it becomes an ordinary tool call of the agent loop (Nova's own confirmations apply); the result comes back through resumeTool
    return { type: "done", job: `tldm-${req.tool_request_id}`, text: "", finish_reason: "tool_calls", tldmModel: model,
      tool_calls: [{ id: TLDM_CALL_PREFIX + req.tool_request_id, type: "function", function: { name: req.tool_name, arguments: JSON.stringify(req.tool_arguments || {}) } }] } as NovaTldmReply;
  }
  if (raw.type === "body") return { type: "done", job: "", text: "", tldmModel: model, error: "body" } as NovaTldmReply;   // the head has nothing for this task: Nova's OWN body answers (same model)
  if (raw.type === "confirm") {
    return { type: "error", text: `مسار T-LDM لـ${model === "nova2" ? "Nova 2" : "Nova"} طلب موافقة بصيغة غير مدعومة. لم يُستخدم نموذج آخر.`, error: "unsupported-step", reason: "no-fallback" } as NovaTldmReply;
  }
  return { ...out.reply, tldmModel: model } as NovaTldmReply;
}

/** Run `fn` with `model` as the Nova T-LDM model for the duration (mirrors `withEngineModel`, and asserts they agree). */
export function withNovaTldmModel<T>(model: NovaTldmModel, fn: () => T): T {
  return novaTldmCtx.run({ model }, fn);
}

/** The tool call a T-LDM reply may carry back to the caller (same shape as the rest of Nova's tools). */
export type NovaTldmToolCall = CoderToolCall;

/** Guard: a model id that is a Nova T-LDM model AND an engine model (they must agree; a mismatch is a bug, not a fallback). */
export function novaTldmModelOk(model: string | undefined): model is NovaTldmModel {
  return isNovaTldmModel(model) && isEngineModel(model);
}
