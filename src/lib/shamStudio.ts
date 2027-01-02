import { modelHostAllowed } from "@/lib/modelHosts";
import { AsyncLocalStorage } from "node:async_hooks";
import { tldmOwnerDenyList } from "@/lib/tldmPolicy";
import type { ShamTool } from "@/lib/shamTypes";
import { shamKnobs, type ShamMode } from "@/lib/shamModes";
import { shamRecentChatTurns } from "@/lib/shamReplyGuard";
import { stripThinkTags } from "@/lib/thinkTags";
import { ARABIC_ONLY_NOTE, isPersianLeak } from "@/lib/scriptGuard";
import { vetMedia } from "@/lib/mediaQuality";
import { orderV2, tracked } from "@/lib/shamPool";
import { isRetryableStreamError } from "@/lib/shamLiveReply";
import { getSecret, secretCached } from "@/lib/hostedSecrets";
// Calls each owner's Sham model through its dedicated Lightning Studio using the Gradio call protocol.
// POST {base}/gradio_api/call/v2/<api> -> {event_id}; GET {base}/gradio_api/call/<api>/<event_id> streams `data:` lines holding a list.
// Exception: generate_tldm is posted positionally to /gradio_api/call/generate_tldm (not the named /v2/ route).
// The Studio is private: every call carries the account token (never logged). No token -> null.
// Sham 1 and Sham Pro have independent endpoints and bearer credentials: Sham 1 keeps its Chinese ModelScope Studio
// (its only host while the international platform is blocked), Sham Pro runs on Lightning. Neither is a fallback for the other.

// Legacy provider defaults are intentionally blank: all inference requires explicit Lightning endpoints.
export const DEFAULT_URL = "";
export const DEFAULT_V2_URL = "";
export const DEFAULT_V2_CN_URL = "";

// Host families: Sham 1 keeps serving from the owner's Chinese ModelScope Studio (its only host while the
// international platform stays blocked); Sham Pro and Nova run on Lightning only.
const shamHost = (base: string): string => { try { return new URL(base).hostname.toLowerCase(); } catch { return ""; } };
const isLightningShamHost = (base: string): boolean => modelHostAllowed(base) && !isHfSpaceHost(base);
/** A Chinese/international ModelScope Studio endpoint; the 16 GB computer hub and every coder Studio are never a Sham model route. */
const isModelscopeShamHost = (base: string): boolean =>
  /\.modelscope\.(net|ai|cn)$/.test(shamHost(base)) && !/nova-inference-server|coder-inference|sham-v2/.test(shamHost(base));
const isHfSpaceHost = (base: string): boolean => /\.hf\.space$/.test(shamHost(base)) || /\.trycloudflare\.com$/.test(shamHost(base)) || /\.lhr\.life$/.test(shamHost(base)) || /\.sslip\.io$/.test(shamHost(base));

/** May this endpoint serve the selected Sham? v1 = its own ModelScope CN Studio or its own Lightning Studio; v2 = Lightning only. */
export function shamHostAllowed(base: string, variant: "v1" | "v2"): boolean {
  const h = shamHost(base);
  if (!h) return false;
  // Nova's own Studios are never a Sham route, whatever they are called (`nova-inference-server`, `coder-inference`, or a
  // Lightning `nova-*` service): a Sham variant only ever answers from its own family.
  const otherModel = /^nova-|nova-inference-server|coder-inference/.test(h);
  if (variant === "v1") return (isModelscopeShamHost(base) || isLightningShamHost(base) || isHfSpaceHost(base)) && !otherModel && !/sham-v2/.test(h);
  return( isLightningShamHost(base) || isHfSpaceHost(base)) && !otherModel && !/sham-v1/.test(h);
}

/** Provider-specific credentials: Sham 1 and Sham Pro never borrow each other's tokens. */
export function shamStudioToken(base: string): string {
  const v1 = shamVariant.getStore() === "v1";
  if (isModelscopeShamHost(base)) {
    return v1 ? (process.env.SHAM_V1_TOKEN || secretCached("AI_SHAM_V1_TOKEN") || "").trim() : "";
  }
if (isHfSpaceHost(base)) { return v1 ? (process.env.SHAM_V1_LIGHTNING_TOKEN || secretCached("AI_SHAM_V1_LIGHTNING_TOKEN") || process.env.SHAM_V1_TOKEN || secretCached("AI_SHAM_V1_TOKEN") || "").trim() : (process.env.SHAM_V2_LIGHTNING_TOKEN || secretCached("AI_SHAM_V2_LIGHTNING_TOKEN") || "").trim(); }
  if (!isLightningShamHost(base)) return "";
  return v1
    ? (process.env.SHAM_V1_LIGHTNING_TOKEN || secretCached("AI_SHAM_V1_LIGHTNING_TOKEN") || "").trim()
    : (process.env.SHAM_V2_LIGHTNING_TOKEN || secretCached("AI_SHAM_V2_LIGHTNING_TOKEN") || "").trim();
}
/** Await the exact variant's encrypted secret on cold serverless instances. */
export async function shamStudioTokenAsync(base: string): Promise<string> {
  if (process.env.NODE_ENV === "test") return shamStudioToken(base);
  const v1 = shamVariant.getStore() === "v1";
  if (isModelscopeShamHost(base)) {
    if (!v1) return "";
    return ((process.env.SHAM_V1_TOKEN || (await getSecret("AI_SHAM_V1_TOKEN")) || secretCached("AI_SHAM_V1_TOKEN") || "") as string).trim();
  }
  if (!isLightningShamHost(base) && !isHfSpaceHost(base)) return "";
  const envKey = v1 ? "SHAM_V1_LIGHTNING_TOKEN" : "SHAM_V2_LIGHTNING_TOKEN";
  const secretKey = v1 ? "AI_SHAM_V1_LIGHTNING_TOKEN" : "AI_SHAM_V2_LIGHTNING_TOKEN";
  return ((process.env[envKey] || (await getSecret(secretKey)) || secretCached(secretKey) || "") as string).trim();
}
function shamHeaders(base: string): { Authorization: string; "Content-Type": string } {
  // Use only the selected Sham variant's Lightning bearer credential.
  return { Authorization: `Bearer ${shamStudioToken(base)}`, "Content-Type": "application/json" };
}
function shamHeadersForToken(token: string): { Authorization: string; "Content-Type": string } {
  return { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
}
async function shamHeadersForBase(base: string): Promise<{ Authorization: string; "Content-Type": string }> {
  return shamHeadersForToken(await shamStudioTokenAsync(base));
}
/** Explicit necessity only: set SHAM_V2_CN_FALLBACK=1 to also try the cn Studio after the international one. */
export function shamV2CnFallbackOn(): boolean {
  return /^(1|true|yes)$/i.test((process.env.SHAM_V2_CN_FALLBACK || "").trim());
}

/** Always the international serving Studio. A missing token is not a silent switch to cn. */
export function shamV2DefaultUrl(): string {
  return DEFAULT_V2_URL;
}

/** Which Sham a call goes to: "v1" = the current Sham Studio, "v2" = the new body's Studio. Set around a call with shamVariant.run("v2", fn) (the engine does it for the sham_v2 model). */
export const shamVariant = new AsyncLocalStorage<"v1" | "v2">();

/** Synchronous endpoint/token access for the model-owned computer surface. No ModelScope defaults. */
export function shamEndpointFor(variant: "v1" | "v2"): string {
  // The owner stores Sham 1's Chinese Studio as AI_SHAM_V1_URL from the Athar bot (/secret), so the
  // synchronous path must read that name too instead of only the Lightning-pool names.
  const raw = variant === "v1"
    ? process.env.SHAM_V1_LIGHTNING_URLS || process.env.SHAM_V1_URL || secretCached("AI_SHAM_V1_LIGHTNING_URLS") || secretCached("AI_SHAM_V1_URL") || ""
    : process.env.SHAM_V2_URL || secretCached("AI_SHAM_V2_LIGHTNING_URL") || "";
  return raw.split(",").map(x => x.trim().replace(/\/+$/, ""))
    .find(x => { try { return /^https:$/.test(new URL(x).protocol) && shamHostAllowed(x, variant); } catch { return false; } }) || "";
}
export function shamTokenFor(variant: "v1" | "v2", base: string): string {
  return shamVariant.run(variant, () => shamStudioToken(base));
}

export async function shamEndpointForAsync(variant: "v1" | "v2"): Promise<string> {
  const envKey = variant === "v1" ? "SHAM_V1_LIGHTNING_URLS" : "SHAM_V2_URL";
  const altEnv = variant === "v1" ? "SHAM_V1_URL" : "";
  const secretKey = variant === "v1" ? "AI_SHAM_V1_LIGHTNING_URLS" : "AI_SHAM_V2_LIGHTNING_URL";
  const altSecret = variant === "v1" ? (secretCached("AI_SHAM_V1_URL") || await getSecret("AI_SHAM_V1_URL")) : "";
  const raw = process.env[envKey] || (altEnv ? process.env[altEnv] : "") || secretCached(secretKey) || await getSecret(secretKey) || altSecret || "";
  return String(raw).split(",").map(x => x.trim().replace(/\/+$/, ""))
    .find(x => { try { return /^https:$/.test(new URL(x).protocol) && shamHostAllowed(x, variant); } catch { return false; } }) || "";
}
export async function shamTokenForAsync(variant: "v1" | "v2", base: string): Promise<string> {
  return shamVariant.run(variant, () => shamStudioTokenAsync(base));
}

/** The chat's thinking / accuracy / speed settings for the calls made inside it (set by the bot route around Sham's own handler). */
export const shamModeCtx = new AsyncLocalStorage<ShamMode>();

/** T-LDM path on Sham 2 (owner-only unless SHAM_TLDM_OPEN=1). Never set for Sham 1. When on, calls go to generate_tldm and must not fall back to Sham 1. */
export const shamTldmCtx = new AsyncLocalStorage<boolean>();
/** Isolated workspace key for this chat on Sham 2's existing internal computer. */
export const shamTldmSession = new AsyncLocalStorage<string>();
export const shamTldmOn = (): boolean => {
  if (shamVariant.getStore() !== "v2") return false;
  if (shamTldmCtx.getStore() === true) return true;
  return (shamModeCtx.getStore() as { tldm?: boolean } | undefined)?.tldm === true;
};
let tldmReadyCache: { at: number; ready: boolean } | null = null;
/** Does the served Sham Pro body carry its T-LDM head? Read from the Studio's own `status` (cached 60 s). A body built from a pristine donor has no head until it is retrained: every request
 *  then goes through the body's own chat / tool path instead of failing with «تعذّر مسار T-LDM». An unreadable status keeps the old behaviour (head on). */
export async function shamStudioTldmReady(): Promise<boolean> {
  if (process.env.NODE_ENV === "test") return true;
  if (tldmReadyCache && Date.now() - tldmReadyCache.at < 60_000) return tldmReadyCache.ready;
  let ready = true;
  try {
    const body = await shamVariant.run("v2", () => shamCall("status", {}, 8000));
    const st = body ? (JSON.parse(String(body)) as { tldm?: unknown }) : null;
    if (st && typeof st === "object" && "tldm" in st) ready = st.tldm === true;
  } catch { /* unknown: keep the head on */ }
  tldmReadyCache = { at: Date.now(), ready };
  return ready;
}

export function shamTldmSessionId(chatId?: number | string | null): string {
  const fromCtx = shamTldmSession.getStore();
  if (fromCtx && fromCtx.trim()) return fromCtx.trim();
  if (chatId !== undefined && chatId !== null && String(chatId).trim()) return `tldm-sham_v2-${chatId}`;
  return "default";
}

/** Positional arguments of Sham Pro generate_tldm (app.py Interface inputs, in order). */
export function shamTldmData(p: Record<string, unknown>): unknown[] {
  const str = (v: unknown) => (v === undefined || v === null ? "" : String(v));
  const num = (v: unknown, d: number) => (Number.isFinite(Number(v)) && v !== "" && v !== undefined && v !== null ? Number(v) : d);
  return [str(p.messages_json), str(p.session), num(p.max_new_tokens, 512), num(p.tldm_flag, 1),
          str(p.confirm_cmd), num(p.confirm_ok, 0), str(p.deny_list), num(p.owner, 0),
          str(p.resume_tool_name), str(p.resume_tool_arguments_json), str(p.resume_tool_result),
          num(p.resume_tool_error, 0), str(p.resume_tool_request_id)];
}

/** The inputs of each Sham Studio endpoint, in the order app.py registers them, with their defaults. The hosts that serve Sham now (the Oracle server, the runners) are plain Gradio:
 *  a call must be {"data": [...]} to /gradio_api/call/<api>. The named `/v2/<api>` JSON the ModelScope / Lightning proxy used to translate answers HTTP 500 there (live 2026-12-09:
 *  `generate_chat_stream: HTTP 500 on submit`, every plain chat of Sham Pro failed after 153 s). */
const SHAM_API_ARGS: Record<string, Array<[string, string | number | boolean]>> = {
  sham1_agent: [["body_json", ""]],
  generate_text: [["prompt", ""], ["max_new_tokens", 60]],
  generate_any: [["prompt", ""], ["max_new_tokens", 60]],
  chat_auto: [["prompt", ""], ["max_new_tokens", 60]],
  chat_memory: [["prompt", ""], ["max_new_tokens", 60], ["user_id", ""], ["history", ""], ["summary", ""], ["facts", ""]],
  memory_forget: [["user_id", ""]],
  ask_web: [["question", ""], ["max_new_tokens", 60]],
  generate_media: [["kind", "image"], ["prompt", ""]],
  generate_media_from_panel: [["kind", "image"], ["prompt", ""], ["backend_label", "شام الداخلي (الأساسي)"], ["scenes_json", "[]"], ["narration", ""], ["raw_test", false], ["seconds", 0]],
  understand_media: [["kind", "image"], ["b64", ""], ["question", ""], ["teach", ""], ["num_frames", 2]],
  generate_chat: [["messages_json", "[]"], ["max_new_tokens", 512], ["temperature", 0.6], ["think_tokens", 0]],
  generate_chat_stream: [["messages_json", "[]"], ["max_new_tokens", 512], ["temperature", 0.6], ["think_tokens", 0]],
  coordinate_start: [["goal", ""], ["session", ""], ["owner", 0]],
  coordinate_status: [["task_id", ""], ["session", ""], ["file", ""]],
  agent_step: [["prompt", ""], ["tools_json", "[]"], ["max_new_tokens", 160], ["session", ""]],
  status: [],
};
export function shamPositional(api: string, payload: Record<string, unknown>): unknown[] | null {
  const spec = SHAM_API_ARGS[api];
  if (!spec) return null;
  return spec.map(([k, d]) => {
    const v = payload[k];
    if (v === undefined || v === null) return d;
    if (typeof d === "string") return String(v);
    if (typeof d === "boolean") return Boolean(v);
    return Number.isFinite(Number(v)) && v !== "" ? Number(v) : d;
  });
}

/** Submit URL and body: positional {"data": [...]} to /gradio_api/call/<api> (what the Studio's Gradio serves); an endpoint not in the table keeps the named `/v2/` form. */
export function shamGradioSubmit(base: string, api: string, payload: Record<string, unknown>): { url: string; body: string } {
  if (api === "generate_tldm") {
    return { url: `${base}/gradio_api/call/generate_tldm`, body: JSON.stringify({ data: shamTldmData(payload) }) };
  }
  const data = shamPositional(api, payload);
  if (data) return { url: `${base}/gradio_api/call/${api}`, body: JSON.stringify({ data }) };
  return { url: `${base}/gradio_api/call/v2/${api}`, body: JSON.stringify(payload) };
}

/** Applies the settings to one call: the answer budget scales with accuracy, and the sampling / thought header goes at the start of the prompt (src/lib/shamModes.ts). */
function withMode(payload: Record<string, unknown>, variant: "v1" | "v2"): Record<string, unknown> {
  const mode = shamModeCtx.getStore();
  if (!mode) return payload;
  const k = shamKnobs(mode, variant);
  const out = { ...payload };
  if (typeof out.max_new_tokens === "number") out.max_new_tokens = Math.max(20, Math.round(out.max_new_tokens * k.maxNewFactor));
  if (typeof out.prompt === "string" && k.header) out.prompt = k.header + out.prompt;
  return out;
}

let rotate = 0;
/** The Studio addresses for this call, best first. Each variant may name several Studios (comma-separated SHAM_MODELSCOPE_URL / SHAM_V2_URL): calls start at a rotating
 *  one, so users spread over the Studios, and a busy or unreachable one is skipped for the next (see shamBusyHop). */
export function shamBases(v2UrlOverride = ""): string[] {
  const selectedVariant = shamVariant.getStore();
  // A missing async-local selection is not a request for the legacy model. Returning no route prevents silent v2 -> v1 fallback.
  if (selectedVariant !== "v1" && selectedVariant !== "v2") return [];
  const v2 = selectedVariant === "v2";
  // The awaited stored value is used for BOTH variants: dropping it for v1 made a cold instance with only the
  // encrypted secret configured resolve no endpoint at all.
  const override = (v2UrlOverride || "").trim();
  const configuredRaw = override || (v2
    ? process.env.SHAM_V2_URL || secretCached("AI_SHAM_V2_LIGHTNING_URL") || ""
    : process.env.SHAM_V1_LIGHTNING_URLS || process.env.SHAM_V1_URL || secretCached("AI_SHAM_V1_LIGHTNING_URLS") || secretCached("AI_SHAM_V1_URL") || "");
  const configured = configuredRaw.split(",").map((x) => x.trim().replace(/\/+$/, "")).filter((x) => {
    try { return /^https:$/.test(new URL(x).protocol) && shamHostAllowed(x, selectedVariant); } catch { return false; }
  });
  // Primary lists may contain only their assigned model endpoints. The v2 overflow is added separately by orderV2 only after verifying its served checkpoint.
  // Old Nova inference URLs, Nova coder URLs, the other Sham variant and the v2 overflow role are never treated as primary endpoints.
  const raw = configured.filter((x) => !/nova-inference-server|coder-inference|sham-v2-overflow/i.test(x) && !(v2 ? /sham-v1/i : /sham-v2/i).test(x));
  const bases = raw;
  const k = rotate++ % Math.max(1, bases.length);
  const rotated = [...bases.slice(k), ...bases.slice(0, k)];
  const ordered = v2 ? orderV2(rotated) : rotated;             // Sham v2 only: the overflow Studio (src/lib/shamPool.ts) takes new calls while the primary is congested
  return ordered;
}

export function shamStudioEnabled(): boolean {
  const variant = shamVariant.getStore();
  if (variant === "v1") {
    const urls = process.env.SHAM_V1_LIGHTNING_URLS || process.env.SHAM_V1_URL || secretCached("AI_SHAM_V1_LIGHTNING_URLS") || secretCached("AI_SHAM_V1_URL") || "";
    return Boolean(urls.split(",").map(x => x.trim()).filter(Boolean).some(url => shamStudioToken(url)));
  }
  if (variant === "v2") {
    const url = process.env.SHAM_V2_URL || secretCached("AI_SHAM_V2_LIGHTNING_URL") || "";
    return Boolean(url && shamStudioToken(url));
  }
  return false;
}

/** Resolve the owner's encrypted Lightning URL on a cold instance before choosing a route. */
export async function shamBasesAsync(): Promise<string[]> {
  if (process.env.NODE_ENV === "test") return shamBases();
  const variant = shamVariant.getStore();
  if (variant === "v1") {
    const current = process.env.SHAM_V1_LIGHTNING_URLS || process.env.SHAM_V1_URL || secretCached("AI_SHAM_V1_LIGHTNING_URLS") || secretCached("AI_SHAM_V1_URL") || "";
    const stored = current || await getSecret("AI_SHAM_V1_LIGHTNING_URLS") || await getSecret("AI_SHAM_V1_URL");
    return shamBases(stored);
  }
  if (variant === "v2") {
    const current = process.env.SHAM_V2_URL || secretCached("AI_SHAM_V2_LIGHTNING_URL") || "";
    const stored = current || await getSecret("AI_SHAM_V2_LIGHTNING_URL");
    return shamBases(stored);
  }
  return [];
}

/** Readiness is tied only to the selected model's Lightning URL and token. */
export async function shamStudioEnabledAsync(): Promise<boolean> {
  if (process.env.NODE_ENV === "test") return shamStudioEnabled();
  const variant = shamVariant.getStore();
  if (variant !== "v1" && variant !== "v2") return false;
  const bases = await shamBasesAsync();
  if (!bases.length) return false;
  return Boolean(await shamVariant.run(variant, () => shamStudioTokenAsync(bases[0])));
}

export function parseShamSse(body: string): string | null {
  for (const line of body.split("\n")) {
    if (!line.startsWith("data:")) continue;
    try {
      const data = JSON.parse(line.slice(5).trim());
      if (Array.isArray(data) && data.length) {
        const first = data[0];
        if (first == null) return null;
        return typeof first === "string" ? first.trim() : JSON.stringify(first);
      }
    } catch {
      /* not a data line we understand: keep reading */
    }
  }
  return null;
}

/**
 * Read a Gradio SSE response as it arrives and return its first complete data value.
 * Do not call Response.text() on the live stream: some Studio streams stay open after
 * the answer is already available, so waiting for EOF can waste the whole request budget.
 */
export async function readShamSse(response: Response): Promise<string | null> {
  const reader = response.body?.getReader();
  if (!reader) return parseShamSse(await response.text());

  const decoder = new TextDecoder();
  let buffered = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffered += decoder.decode(value, { stream: !done });

      let newline = buffered.indexOf("\n");
      while (newline !== -1) {
        const line = buffered.slice(0, newline).replace(/\r$/, "");
        buffered = buffered.slice(newline + 1);
        const parsed = parseShamSse(line + "\n");
        if (parsed !== null) {
          await reader.cancel().catch(() => undefined);
          return parsed;
        }
        newline = buffered.indexOf("\n");
      }

      if (done) {
        return buffered ? parseShamSse(buffered + "\n") : null;
      }
    }
  } finally {
    try { reader.releaseLock(); } catch { /* stream may already be closed */ }
  }
}

export async function shamGenerate(prompt: string, maxNewTokens = 60, timeoutMs = 25000): Promise<string | null> {
  if (!await shamStudioEnabledAsync()) return null;
  const base = (await shamBasesAsync())[0];
  if (!base) { setFailure("generate_text: no selected Sham variant; refusing model fallback"); return null; }
  const headers = await shamHeadersForBase(base);
  const deadline = Date.now() + timeoutMs;                      // ONE limit for submit + result together
  try {
    const submit = shamGradioSubmit(base, "generate_text", { prompt, max_new_tokens: maxNewTokens });
    const sub = await fetch(submit.url, {
      method: "POST",
      headers,
      body: submit.body,
      signal: AbortSignal.timeout(Math.max(1, deadline - Date.now())),
    });
    if (!sub.ok) return null;
    const { event_id } = (await sub.json()) as { event_id?: string };
    if (!event_id || deadline <= Date.now()) return null;
    const res = await fetch(`${base}/gradio_api/call/generate_text/${event_id}`, { headers, signal: AbortSignal.timeout(Math.max(1, deadline - Date.now())) });
    if (!res.ok) return null;
    return await readShamSse(res);
  } catch {
    return null;
  }
}

// ---- pictures and sounds from the model's own tokens (sham_studio_media.py on the Studio). The Studio answers with JSON in the first data entry:
// {"type": "text" | "image" | "audio" | "notice", "text"?, "mime"?, "b64"?}. generate_any: the MODEL decides what its answer is; generate_media: the user chose
// the kind with a command. Nothing here decides for the model or edits what comes back.
export type ShamReply = {
  type: "text" | "tool_calls" | "embedded_step" | "handoff" | "tool_call_error" | "tool_request" | "image" | "audio" | "video" | "notice" | "busy" | "loading" | "pending" | "gone" | "error" | "confirm";
  reason?: string; text?: string; mime?: string; b64?: string; route?: string;
  /** Structured assistant function calls returned by Sham v2's own agent_step endpoint. */
  tool_calls?: Array<{ id?: string; type?: "function"; function: { name: string; arguments: string } }>;
  message?: { role?: "assistant"; content?: string; tool_calls?: Array<{ id?: string; type?: "function"; function: { name: string; arguments: string } }> };
  /** An embedded-tool step (the computer or browser of the model itself): the model wrote the call, ran it INSIDE its own loop and returns call + result for the app's loop to record. */
  tool_call?: { id?: string; type?: "function"; function: { name: string; arguments: string } };
  result?: string;
  /** The model chose to show its screen (desktop action=show): the offer rides in its own reply (a picture, its size, the session) for ANY client to display. */
  desktop?: { session?: string; width?: number; height?: number; screenshot_b64?: string };
  /** The model's own computer opened a page (optional) and is handing the screen to the user. */
  handoff?: { kind?: string; reason?: string; url?: string };
  ok?: boolean;
  raw?: string;
  /** T-LDM paused a sensitive command for this chat's allow/deny (existing shamok/shamno flow). */
  command?: string; session?: string; computer?: string; tldm?: boolean;
  /** T-LDM: Sham Pro's own body wrote `text` (not the head's command log). */
  body?: boolean;
  tool_name?: string; tool_arguments?: Record<string, unknown>; tool_request_id?: string; tldmBase?: string;
  /** What T-LDM ran on its own computer inside the Studio this turn (the app never saw those calls; it shows them as computer_run steps). */
  computer_steps?: Array<{ command?: string; ok?: boolean; result?: string }>;
  // think (2026-10-14): the model's own decision, a job id while it is still working, and results finished after an earlier request gave up waiting
  decision?: string; job?: string; later?: ShamReply[];
};

export function parseShamReply(body: string): ShamReply | null {
  // Runtime SSE reads return the decoded data payload directly; older callers and tests may
  // still pass a complete SSE body. Accept both formats to keep every route consistent.
  const unwrapped = parseShamSse(body);
  const raw = unwrapped ?? body.trim();
  if (!raw) return null;
  try {
    const obj = JSON.parse(raw);
    if (obj && typeof obj === "object" && typeof obj.type === "string") {
      if (typeof obj.text === "string") obj.text = stripThinkTags(obj.text);     // Sham v2 answers with an empty <think></think>: never shown
      return obj as ShamReply;
    }
  } catch {
    /* not JSON: the Studio is still on the older text-only app */
  }
  return null;
}

/** Every picture / sound / clip a Sham Studio returns passes the quality gate (src/lib/mediaQuality.ts): a blank, noise, silent or empty result becomes a typed
 *  {type:"error", reason, text} instead of media. Replies finished later (`later`) are vetted too. */
export async function vetShamReply(reply: ShamReply | null, opts: { bypassContentHeuristics?: boolean } = {}): Promise<ShamReply | null> {
  if (!reply) return reply;
  const out = (await vetMedia(reply, { bypassContentHeuristics: opts.bypassContentHeuristics })) as ShamReply;
  if (Array.isArray(out.later)) out.later = (await Promise.all(out.later.map((r) => vetShamReply(r, opts)))) as ShamReply[];
  return out;
}

async function shamCallAt(base: string, api: string, payload: Record<string, unknown>, timeoutMs: number, token: string): Promise<string | null> {
  const headers = shamHeadersForToken(token);
  const deadline = Date.now() + timeoutMs;                      // submit + result share one limit
  try {
    const submit = shamGradioSubmit(base, api, payload);
    const sub = await fetch(submit.url, { method: "POST", headers, body: submit.body, signal: AbortSignal.timeout(Math.max(1, deadline - Date.now())) });
    if (!sub.ok) { note(base, api, `HTTP ${sub.status} on submit`); return null; }
    const { event_id } = (await sub.json()) as { event_id?: string };
    if (!event_id) { note(base, api, "no event id"); return null; }
    if (deadline <= Date.now()) { note(base, api, "limit used up by the submit"); return null; }
    const res = await fetch(`${base}/gradio_api/call/${api}/${event_id}`, { headers, signal: AbortSignal.timeout(Math.max(1, deadline - Date.now())) });
    if (!res.ok) note(base, api, `HTTP ${res.status} on result`);
    return res.ok ? await readShamSse(res) : null;
  } catch (e) {
    note(base, api, `${(e as { name?: string })?.name || "error"} (limit ${Math.round(timeoutMs / 1000)} s): ${String((e as Error)?.message || "").slice(0, 80)}`);
    return null;
  }
}

/** A Studio that answers "busy" (on another request) or not at all hands the call to the next Studio of the pool at once; with one Studio nothing changes. */
export const shamBusyHop = (reply: ShamReply | null | undefined): boolean => reply?.type === "busy";

async function shamCall(
  api: string,
  payload0: Record<string, unknown>,
  timeoutMs: number,
  route: { preferredBase?: string; onUsedBase?: (base: string) => void } = {},
): Promise<string | null> {
  const variant = shamVariant.getStore();
  if (variant !== "v1" && variant !== "v2") { setFailure(api + ": no selected Sham variant; refusing model fallback"); return null; }
  const payload = api === "generate_media_from_panel" ? payload0 : withMode(payload0, variant);
  const configured = await shamBasesAsync();
  if (!configured.length) { setFailure(api + ": no dedicated Studio endpoint for the selected variant"); return null; }
  let bases = configured;
  if (route.preferredBase) {
    // T-LDM stores pending tool requests in-process; continue on the exact process that issued it.
    if (!configured.includes(route.preferredBase)) {
      setFailure(api + ": the T-LDM continuation Studio is no longer in this model's pool");
      return null;
    }
    bases = [route.preferredBase];
  }

  // All configured bases are dedicated Lightning endpoints; no ModelScope fallback or shared token is allowed.
  let routeAvailable = false;
  for (const base of bases) {
    if (await shamStudioTokenAsync(base)) { routeAvailable = true; break; }
  }
  if (!routeAvailable) {
    setFailure(api + ": the selected Sham endpoint or its dedicated token is unavailable");
    return null;
  }

  let last: string | null = null;
  const t0 = Date.now();
  for (let i = 0; i < bases.length; i++) {
    const left = timeoutMs - (Date.now() - t0);
    if (i > 0 && left < 1500) break;
    const base = bases[i];
    const token = await shamStudioTokenAsync(base);
    if (!token) {
      setFailure(api + ": the selected Sham endpoint token is empty");
      continue;
    }
    const body = await tracked(base, () => shamCallAt(base, api, payload, Math.max(1000, left), token), (b) => b === null || shamBusyHop(parseShamReply(b)));
    if (body !== null) route.onUsedBase?.(bases[i]);
    if (body && !(i < bases.length - 1 && shamBusyHop(parseShamReply(body)))) return body;
    last = body ?? last;
  }
  return last;
}

/** Read a picture or a video through the selected Sham Studio's own vision stack (no other model is ever asked). */
export async function shamUnderstandMedia(kind: "image" | "video" | "audio", b64: string, question: string, timeoutMs = 90000, numFrames = 1, teach = ""): Promise<string> {
  // `teach` = "@owner" marks an authenticated owner: the model's own code then reads a lesson out of the words sent with the file (self_learn.lesson_of)
  const body = await shamCall("understand_media", { kind, b64, question, teach, num_frames: numFrames }, timeoutMs);
  const reply = body ? await vetShamReply(parseShamReply(body)) : null;
  if (!reply) return `error: selected Sham Studio could not understand the ${kind}. No other model was used.`;
  if (reply.type === "text" && String(reply.text || "").trim()) return String(reply.text).trim();
  if (reply.type === "error" || reply.type === "notice") return `error: ${String(reply.text || reply.reason || "Sham vision did not return an answer").slice(0, 300)}`;
  return `error: selected Sham Studio returned no readable ${kind} description.`;
}

/** Read a screenshot (or another image) through the selected Sham Studio's own vision stack. */
export async function shamUnderstandImage(b64: string, question = "صف ما يظهر على سطح المكتب، وحدد النافذة النشطة وما يمكن فعله تالياً.", timeoutMs = 90000, teach = ""): Promise<string> {
  return shamUnderstandMedia("image", b64, question, timeoutMs, 1, teach);
}

export async function shamGenerateAny(prompt: string, maxNewTokens = 80, timeoutMs = 50000, opts: { bypassContentHeuristics?: boolean } = {}): Promise<ShamReply | null> {
  const body = await shamCall("generate_any", { prompt, max_new_tokens: maxNewTokens }, timeoutMs);
  let reply = body ? await vetShamReply(parseShamReply(body), opts) : null;
  if (reply?.type === "text" && isPersianLeak(prompt, String(reply.text || ""))) {
    const again = await shamCall("generate_any", { prompt: prompt + ARABIC_ONLY_NOTE, max_new_tokens: maxNewTokens }, timeoutMs);
    const fixed = again ? await vetShamReply(parseShamReply(again), opts) : null;
    if (fixed?.type === "text" && String(fixed.text || "").trim()) reply = fixed;
  }
  if (body && !reply) setFailure(`generate_any: unreadable answer (${body.slice(0, 120).replace(/\s+/g, " ")})`);
  return reply;
}

export type ShamChatMessage = { role: "user" | "assistant"; content: string };

const TLDM_NO_FALLBACK = "تعذّر مسار T-LDM لشام برو. لم يُستخدم شام 1، ولا يوجد تحويل صامت.";

/** Sham 2 T-LDM chat: hidden terminal + the model's existing internal computer. Sham 1 is never used. */
export async function shamGenerateTldm(
  messages: ShamChatMessage[],
  session = "",
  timeoutMs = 180000,
  opts: {
    bypassContentHeuristics?: boolean;
    owner?: boolean;
    resume?: { command: string; approved: boolean };
    resumeTool?: { requestId: string; name: string; arguments: Record<string, unknown>; result: string; error?: boolean; routeBase?: string };
  } = {},
): Promise<ShamReply | null> {
  if (shamVariant.getStore() !== "v2") {
    setFailure("generate_tldm refused outside Sham 2; Sham 1 was not used");
    return { type: "error", text: "مسار T-LDM متاح لشام برو فقط. لم يُستخدم شام 1.", reason: "no-fallback" };
  }
  const valid = messages.filter((m) => (m.role === "user" || m.role === "assistant") && typeof m.content === "string");
  if (!valid.length || valid[valid.length - 1].role !== "user") {
    setFailure("generate_tldm requires a final user turn");
    return { type: "error", text: "generate_tldm requires a final user turn", reason: "no-fallback" };
  }
  const sid = session || shamTldmSessionId();
  const payload: Record<string, unknown> = {
    messages_json: JSON.stringify(shamRecentChatTurns(valid)),
    session: sid,
    max_new_tokens: 512,
    tldm_flag: 1,
  };
  if (opts.owner) payload.owner = 1;
  else {
    const deny = tldmOwnerDenyList("sham_v2");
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
  let calledBase = "";
  const body = await shamCall("generate_tldm", payload, timeoutMs, {
    preferredBase: opts.resumeTool?.routeBase,
    onUsedBase: (usedBase) => { calledBase = usedBase; },
  });
  if (!body) {
    setFailure("generate_tldm: no reply; Sham 1 was not used");
    return { type: "error", text: TLDM_NO_FALLBACK, reason: "no-fallback" };
  }
  const reply = await vetShamReply(parseShamReply(body), opts);
  if (!reply) {
    setFailure(`generate_tldm: unreadable answer (${body.slice(0, 120).replace(/\s+/g, " ")}); Sham 1 was not used`);
    return { type: "error", text: TLDM_NO_FALLBACK, reason: "no-fallback" };
  }
  if (calledBase && reply.type === "tool_request") reply.tldmBase = calledBase;
  return reply;
}

/** Sham Pro's coordinator (owner-only, Sham v2 only): start a multi-step task or read its status / one of its files. A task lives in ONE Studio process, so start reports which
 *  Studio took it (`studio`) and status goes back to that exact Studio. No other model's Studio is ever used. */
export async function shamCoordinate(
  action: "start" | "status",
  args: { goal?: string; taskId?: string; session: string; file?: string; studio?: string; owner?: boolean },
  timeoutMs = 60000,
): Promise<Record<string, unknown>> {
  if (shamVariant.getStore() !== "v2") return { type: "error", text: "المنسّق متاح لشام برو فقط." };
  let used = "";
  const body = action === "start"
    ? await shamCall("coordinate_start", { goal: String(args.goal || "").slice(0, 2000), session: args.session, owner: args.owner ? 1 : 0 }, timeoutMs, { onUsedBase: (b) => { used = b; } })
    : await shamCall("coordinate_status", { task_id: String(args.taskId || ""), session: args.session, file: args.file || "" }, timeoutMs, { preferredBase: args.studio, onUsedBase: (b) => { used = b; } });
  if (!body) return { type: "error", text: "تعذّر الوصول إلى استوديو شام برو." };
  try {
    const obj = JSON.parse(parseShamSse(body) ?? body.trim());
    if (obj && typeof obj === "object") return action === "start" && used ? { ...obj, studio: used } : obj;
  } catch { /* fall through */ }
  return { type: "error", text: "ردّ المنسّق غير مقروء." };
}

/** The T-LDM head's own text with no command that worked behind it. The 4.5M head writes command lines, not conversation: on an ordinary question it
 *  answers the SAME fixed line («تعذّر عليّ تحديد أمر مناسب لهذا الطلب.», live repeat probe 2026-11-25: 3 of 5 different questions) or a garbled log.
 *  Such a text is never shown as Sham Pro's answer; the body (same model) writes it. Confirmations, tool requests, errors and busy notices pass as they are. */
export function tldmHeadOnlyText(reply: ShamReply | null | undefined): boolean {
  if (!reply || reply.type !== "text") return false;
  // `body: true`: Sham Pro's own body already wrote this answer inside the T-LDM endpoint (sham_tldm_serve: a conversation turn, or the reply after the head's work).
  // Live probe 2026-12-11: generate_chat threw that answer away and asked the body a second time (8 s instead of ~4 s for «مرحبا»).
  if (reply.body === true && String(reply.text || "").trim()) return false;
  const worked = Array.isArray(reply.computer_steps) && reply.computer_steps.some((step) => step && step.ok !== false && String(step.command || "").trim());
  return !worked;
}

/** Send native conversation turns to Qwen3. This v2-only endpoint adds no system prompt. */
export async function shamGenerateChat(messages: ShamChatMessage[], maxNewTokens = 4096, timeoutMs = 90000, opts: { bypassContentHeuristics?: boolean; direct?: boolean; temperature?: number } = {}): Promise<ShamReply | null> {
  if (shamVariant.getStore() !== "v2") {
    setFailure("generate_chat refused outside the Sham v2 variant");
    return null;
  }
  const deadline = Date.now() + timeoutMs;
  // `direct`: the answer is written by Sham Pro's own body from a long tool result handed to it (the T-LDM head decided to call the tool; a 4.5M head cannot summarise a file).
  if (shamTldmOn() && !opts.direct) {
    const headed = await shamGenerateTldm(messages, shamTldmSessionId(), Math.max(1500, deadline - Date.now()), opts);
    if (!tldmHeadOnlyText(headed)) return headed;
    if (deadline - Date.now() < 1500) {
      setFailure("generate_chat: budget exhausted after tldm head");
      return null;
    }
    // the head ran nothing: its text is a fixed line or a garbled command log, never an answer; Sham Pro's own body answers below (same model, same Studio)
  }
  const valid = messages.filter((m) => (m.role === "user" || m.role === "assistant") && typeof m.content === "string");
  if (!valid.length || valid[valid.length - 1].role !== "user") {
    setFailure("generate_chat requires a final user turn");
    return null;
  }
  const knobs = shamKnobs(shamModeCtx.getStore(), "v2");
  if (typeof opts.temperature === "number") knobs.temperature = opts.temperature;      // a caller that wants steadier text (the Business secretary)
  const body = await shamCall("generate_chat", {
    messages_json: JSON.stringify(shamRecentChatTurns(valid)),
    max_new_tokens: maxNewTokens,
    temperature: knobs.temperature,
    think_tokens: knobs.thinkTokens,
  }, Math.max(1500, deadline - Date.now()));
  let reply = body ? await vetShamReply(parseShamReply(body), opts) : null;
  const lastUser = valid[valid.length - 1].content;
  if (reply?.type === "text" && isPersianLeak(lastUser, String(reply.text || ""))) {
    const retryTurns = [...shamRecentChatTurns(valid).slice(0, -1), { role: "user" as const, content: lastUser + ARABIC_ONLY_NOTE }];
    const again = await shamCall("generate_chat", { messages_json: JSON.stringify(retryTurns), max_new_tokens: maxNewTokens, temperature: knobs.temperature, think_tokens: knobs.thinkTokens }, Math.max(1500, deadline - Date.now()));
    const fixed = again ? await vetShamReply(parseShamReply(again), opts) : null;
    if (fixed?.type === "text" && String(fixed.text || "").trim()) reply = fixed;
  }
  if (body && !reply) setFailure(`generate_chat: unreadable answer (${body.slice(0, 120).replace(/\s+/g, " ")})`);
  return reply;
}

/**
 * Read a Gradio SSE response and hand each streamed piece to `onDelta` as it arrives: a generator endpoint
 * (generate_chat_stream) yields one data line per piece, so the caller can append deltas and grow the answer in place.
 * A non-generator endpoint sends a single data line, so this also reads an older Studio and never loses the answer.
 */
export async function readShamSseDeltas(response: Response, onDelta: (piece: string) => void): Promise<string> {
  const reader = response.body?.getReader();
  if (!reader) {
    const whole = parseShamSse(await response.text());
    if (whole) onDelta(whole);
    return whole || "";
  }
  const decoder = new TextDecoder();
  let buffered = "";
  let full = "";
  let event = "";
  let streamed = 0;
  const consume = (line: string) => {
    if (line.startsWith("event:")) { event = line.slice(6).trim(); return; }
    if (!line.startsWith("data:")) return;
    // Gradio's `complete` event of a generator repeats its LAST yielded value. Appended as one more delta it doubled the answer's last piece
    // (live repeat probe 2026-11-25: «باريسيس», «شامام», «511»). After streamed pieces it is skipped; alone (a one-shot endpoint) it is the answer.
    if (event === "complete" && streamed > 0) return;
    let data: unknown;
    try { data = JSON.parse(line.slice(5).trim()); } catch { return; }
    if (!Array.isArray(data) || !data.length) return;
    // The piece is kept verbatim (never trimmed): a leading/trailing space is part of the answer, and trimming
    // each delta would join two words together.
    const piece = typeof data[0] === "string" ? data[0] : JSON.stringify(data[0]);
    if (event !== "complete") streamed++;
    full += piece;
    onDelta(piece);
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffered += decoder.decode(value, { stream: !done });
      let newline = buffered.indexOf("\n");
      while (newline !== -1) {
        consume(buffered.slice(0, newline).replace(/\r$/, ""));
        buffered = buffered.slice(newline + 1);
        newline = buffered.indexOf("\n");
      }
      if (done) break;
    }
    if (buffered) consume(buffered);
  } finally {
    try { reader.releaseLock(); } catch { /* already closed */ }
  }
  return full;
}

function commonPrefix(a: string, b: string): number {
  let i = 0;
  while (i < a.length && i < b.length && a[i] === b[i]) i++;
  return i;
}

/** A typed Studio reply ({type:"busy"|"error"|...}) is not streamed text: it is one JSON object, never a written answer. */
function looksTypedReply(piece: string): boolean {
  const t = piece.trim();
  if (!t.startsWith("{")) return false;
  try {
    const o = JSON.parse(t) as { type?: unknown };
    return Boolean(o && typeof o === "object" && typeof o.type === "string");
  } catch {
    return false;
  }
}

/**
 * Token-by-token native chat (Sham v2): each decoded piece is handed to `onDelta` as the Studio writes it, and the
 * full answer is returned. A typed reply (busy / error / a Studio without the streaming endpoint) is never streamed as
 * text — it is returned as-is, so the caller's normal handling applies.
 */
export async function shamGenerateChatStream(
  messages: ShamChatMessage[],
  maxNewTokens = 4096,
  timeoutMs = 90000,
  onDelta?: (piece: string) => void,
  opts: { bypassContentHeuristics?: boolean; direct?: boolean } = {},
): Promise<ShamReply | null> {
  if (shamVariant.getStore() !== "v2") {
    setFailure("generate_chat_stream refused outside the Sham v2 variant");
    return null;
  }
  // `direct`: Sham Pro's own body writes this answer (conversation, or the reply after the T-LDM head's work), streamed; see shamAgent.ts.
  if (shamTldmOn() && !opts.direct) {
    const reply = await shamGenerateTldm(messages, shamTldmSessionId(), timeoutMs, opts);
    if (!tldmHeadOnlyText(reply)) {
      const text = String(reply?.text || "");
      if (reply?.type === "text" && text && onDelta) onDelta(text);
      return reply;
    }
    // the head ran nothing: Sham Pro's body streams the answer below (same model), instead of the head's fixed line
  }
  const valid = messages.filter((m) => (m.role === "user" || m.role === "assistant") && typeof m.content === "string");
  if (!valid.length || valid[valid.length - 1].role !== "user") {
    setFailure("generate_chat_stream requires a final user turn");
    return null;
  }
  if (!await shamStudioEnabledAsync()) { setFailure("generate_chat_stream: the Sham Studio token is empty in this environment"); return null; }
  const base = (await shamBasesAsync())[0];
  if (!base) { setFailure("generate_chat_stream: no dedicated Studio endpoint for the selected variant"); return null; }
  const knobs = shamKnobs(shamModeCtx.getStore(), "v2");
  const headers = await shamHeadersForBase(base);
  const payload = { messages_json: JSON.stringify(shamRecentChatTurns(valid)), max_new_tokens: maxNewTokens, temperature: knobs.temperature, think_tokens: knobs.thinkTokens };
  const deadline = Date.now() + timeoutMs;
  let seen = 0;
  const emit = (piece: string) => {
    seen++;
    if (seen === 1 && looksTypedReply(piece)) return;      // a busy / error reply, not a written answer
    if (piece) onDelta?.(piece);
  };
  try {
    const submitStream = shamGradioSubmit(base, "generate_chat_stream", payload);
    const sub = await fetch(submitStream.url, { method: "POST", headers, body: submitStream.body, cache: "no-store", signal: AbortSignal.timeout(Math.max(1, deadline - Date.now())) });
    if (sub.status === 404 || sub.status === 405) {
      // An older Studio has no streaming endpoint: answer with the one-shot chat and hand it over as a single piece.
      const one = await shamGenerateChat(valid, maxNewTokens, timeoutMs, opts);
      if (one?.type === "text" && one.text && onDelta) onDelta(String(one.text));
      return one;
    }
    if (!sub.ok) { setFailure(`generate_chat_stream: HTTP ${sub.status} on submit`); return null; }
    const { event_id } = (await sub.json()) as { event_id?: string };
    if (!event_id) { setFailure("generate_chat_stream: no event id"); return null; }
    // The Studio keeps generating under this event id if our GET drops. Reconnect to the same id
    // (never resubmit) until the deadline, and merge a replay so tokens already shown are not doubled.
    let full = "";
    let lastErr = "";
    // Each piece is a DELTA (the Studio yields only the new text). Live 2026-11-25: every delta went through mergeResumedStream(full, piece), whose
    // prefix / overlap rules are for whole replays: a delta that matched the start of the answer was dropped and one that overlapped its end lost
    // letters («قاط الضوء» for «التقاط»), and the final merge of the clean text with the corrupted one wrote the answer twice
    // («17 ضرب 3 يساوي **5**17 ضرب 3 يساوي **51**»). Now deltas are appended; only a reconnect that replays from the start is merged.
    let attempt = 0;
    while (Date.now() < deadline) {
      const left = Math.max(1, deadline - Date.now());
      let conn = "";
      let replay: boolean | null = attempt++ === 0 || !full ? false : null;
      const collect = (piece: string) => {
        if (!piece) return;
        conn += piece;
        if (replay === null) replay = full.startsWith(conn) || conn.startsWith(full);     // first piece after a reconnect: replay from the start, or a continuation?
        if (!replay) { full += piece; emit(piece); return; }
        if (conn.length <= full.length) {
          if (!full.startsWith(conn)) { replay = false; const extra = conn.slice(commonPrefix(full, conn)); full += extra; if (extra) emit(extra); }
          return;
        }
        if (conn.startsWith(full)) { const extra = conn.slice(full.length); full = conn; emit(extra); return; }
        replay = false;
        full += piece;
        emit(piece);
      };
      try {
        const res = await fetch(`${base}/gradio_api/call/generate_chat_stream/${event_id}`, { headers, cache: "no-store", signal: AbortSignal.timeout(left) });
        if (!res.ok) {
          lastErr = `HTTP ${res.status} on result`;
          if (res.status === 404 || res.status === 410 || left < 800) break;
          if (!isRetryableStreamError(new Error(lastErr))) break;
          await new Promise((r) => setTimeout(r, 400));
          continue;
        }
        await readShamSseDeltas(res, collect);
        if (full.trim()) break;
        lastErr = "empty answer";
        if (left < 800) break;
        await new Promise((r) => setTimeout(r, 400));
      } catch (e) {
        lastErr = `${(e as { name?: string })?.name || "error"}: ${String((e as Error)?.message || "").slice(0, 80)}`;
        if (!isRetryableStreamError(e) || Date.now() + 800 >= deadline) break;
        await new Promise((r) => setTimeout(r, 400));
      }
    }
    if (!full.trim()) { setFailure(`generate_chat_stream: ${lastErr || "empty answer"}`); return null; }
    const reply = await vetShamReply(parseShamReply(full) ?? ({ type: "text", text: full.trim() } as ShamReply), opts);
    if (!reply) setFailure(`generate_chat_stream: unreadable answer (${full.slice(0, 120).replace(/\s+/g, " ")})`);
    return reply;
  } catch (e) {
    setFailure(`generate_chat_stream: ${(e as { name?: string })?.name || "error"}: ${String((e as Error)?.message || "").slice(0, 80)}`);
    return null;
  }
}

/** Ask Sham v2's dedicated Studio for one structured agent step. The Studio turns the model's
 * constrained call into a typed {type:"tool_calls", tool_calls:[...]} response; the app executor
 * still validates every argument and permission. This never routes to Sham v1 or Nova. */
export async function shamOpenUserPage(url: string, session = "", timeoutMs = 60000): Promise<{ ok: boolean; error?: string }> {
  const bases = await shamBasesAsync();
  if (!bases[0]) return { ok: false, error: "no Sham Studio" };
  const { studioCall } = await import("@/lib/browserComputer");
  try {
    const reply = await studioCall(bases[0], "open_user_page", { url, session: session || "default" }, globalThis.fetch, timeoutMs, await shamStudioTokenAsync(bases[0]));
    if (reply && reply.ok === false) return { ok: false, error: String(reply.error || "the page could not be opened").slice(0, 200) };
    return { ok: true };
  } catch (e) {
    return { ok: false, error: String((e as Error)?.message || e).slice(0, 200) };
  }
}

let sham1Ready = { at: 0, ready: false, owner: false };
/** Is Sham 1's agent open? Its host examines each new set of weights itself and says; SHAM1_AGENT=1 forces it on, 0 off. Asked at most every five minutes. */
export async function sham1AgentReady(owner = false): Promise<boolean> {
  const forced = process.env.SHAM1_AGENT;
  if (forced === "1") return true;
  if (forced === "0" || shamVariant.getStore() === "v2" || !shamStudioEnabled()) return false;
  if (Date.now() - sham1Ready.at < 300_000 && sham1Ready.owner === owner) return sham1Ready.ready;
  const out = await shamCall("sham1_agent", { body_json: JSON.stringify({ ready_check: true, ...(owner ? { owner: true } : {}) }) }, 6000).catch(() => null);
  const reply = out ? parseShamReply(out) : null;
  sham1Ready = { at: Date.now(), ready: reply?.type === "text" && reply.text === "ready", owner };
  return sham1Ready.ready;
}

/** One move of Sham 1's own agent (its code decides: sham_one_agent.py). Sham 1 only; Sham Pro has its own endpoint below. */
export async function shamSham1Move(body: Record<string, unknown>, timeoutMs: number): Promise<ShamReply | null> {
  if (shamVariant.getStore() !== "v1") { setFailure("sham1_agent refused outside Sham 1"); return null; }
  const out = await shamCall("sham1_agent", { body_json: JSON.stringify(body) }, timeoutMs);
  return out ? parseShamReply(out) : null;
}

export async function shamGenerateAgentStep(prompt: string, tools: ShamTool[], maxNewTokens = 160, timeoutMs = 90000, session = ""): Promise<ShamReply | null> {
  if (shamVariant.getStore() !== "v2") {
    setFailure("agent_step refused outside the Sham v2 variant");
    return null;
  }
  const body = await shamCall("agent_step", { prompt, tools_json: JSON.stringify(tools), max_new_tokens: maxNewTokens, session }, timeoutMs);
  const reply = body ? parseShamReply(body) : null;
  if (reply?.type === "tool_calls") {
    const calls = Array.isArray(reply.tool_calls) ? reply.tool_calls : reply.message?.tool_calls;
    if (!calls?.length || calls.some((c) => !c || c.type !== "function" || !c.function?.name || typeof c.function.arguments !== "string")) {
      setFailure("agent_step: malformed structured tool_calls envelope");
      return { type: "tool_call_error", text: "استجابة استدعاء الأدوات المنظّمة غير صالحة؛ لم تُنفّذ أي أداة." };
    }
    return { ...reply, tool_calls: calls };
  }
  if (reply?.type === "embedded_step") {
    if (!reply.tool_call?.function?.name || typeof reply.tool_call.function.arguments !== "string") {
      setFailure("agent_step: malformed embedded_step envelope");
      return { type: "tool_call_error", text: "استجابة خطوة الحاسوب المدمج غير صالحة." };
    }
    return reply;
  }
  if (reply?.type === "tool_call_error" || reply?.type === "text" || reply?.type === "busy" || reply?.type === "loading" || reply?.type === "notice" || reply?.type === "error") return reply;
  if (body) setFailure(`agent_step: unreadable answer (${body.slice(0, 120).replace(/\s+/g, " ")})`);
  return null;
}

/** The two media paths a Sham Studio really has, by the exact label its panel API validates (ai-system/modelscope-sham/app.py PANEL_BACKENDS). */
export const SHAM_BACKEND_LABELS = { internal: "شام الداخلي (الأساسي)" } as const;
export type ShamMediaBackend = keyof typeof SHAM_BACKEND_LABELS;

/**
 * Media on ONE explicit path, never a silent switch: "internal" = the model's own tokens + decoder (still training: usually refused by the quality gate), "ready" = the CPU
 * SDXS-512 image / Piper speech / video-model path. Both go through the Studio's `generate_media_from_panel` (the old `generate_media` endpoint is not registered on the Studio,
 * which made every internal call fail with HTTP 500). The Hugging Face route is gone (the owner's rule: no external providers).
 */
export async function shamGenerateMedia(
  kind: "image" | "audio" | "video",
  prompt: string,
  timeoutMs = 180000,
  backend: ShamMediaBackend = "internal",
  opts: { scenes?: unknown; narration?: unknown; bypassQuality?: boolean; seconds?: number } = {},
): Promise<ShamReply | null> {
  const api = "generate_media_from_panel";
  if (!(backend in SHAM_BACKEND_LABELS)) return { type: "error", reason: "unknown_route", text: `مسار الوسائط «${String(backend)}» غير مدعوم.` };
  const scenes = Array.isArray(opts.scenes)
    ? opts.scenes.map((x) => String(x).trim().slice(0, 300)).filter(Boolean).slice(0, 6)
    : [];
  const payload = { kind, prompt, backend_label: SHAM_BACKEND_LABELS[backend], scenes_json: JSON.stringify(scenes), narration: String(opts.narration || "").slice(0, 1500), raw_test: Boolean(opts.bypassQuality), seconds: kind === "video" ? Math.max(0, Math.min(300, Number(opts.seconds) || 0)) : 0 };
  const body = await shamCall(api, payload, timeoutMs);
  const reply = body ? await vetShamReply(parseShamReply(body), { bypassContentHeuristics: opts.bypassQuality }) : null;
  if (body && !reply) setFailure(api + ": unreadable answer (" + body.slice(0, 120).replace(/\s+/g, " ") + ")");
  return reply;
}


/** 2026-11-13 task suite: the Sham v1 MODEL itself starts a picture for plain messages (a web question, a file read, a memory note); the quality gate then refuses the blank picture
 *  and the user got "no valid picture" for every task. The model's first choice stays its own; only when that choice FAILED and the message was not a media request at all
 *  (the same cheap pre-check the fast lane uses) the same message is asked once more in words only ("[[sham text=1]]", read by sham_studio_chat.split_modes). */
const MEDIA_FAILED = new Set(["blank_image", "noise_image", "invalid_image", "silent_audio", "invalid_audio", "empty_video"]);
export const failedMediaOnPlainMessage = (reply: ShamReply | null | undefined, userText: string): boolean => {
  if (!reply || (reply.type !== "notice" && reply.type !== "error")) return false;
  if (!MEDIA_FAILED.has(String((reply as { reason?: string }).reason || ""))) return false;
  // Sham modules never import Nova's (src/lib/__tests__/novaShamBoundary.test.ts): the cheap "is this a media request?" pre-check is handed in by the control plane (novaBotLogic).
  // Without it no retry happens (the old behaviour).
  try { return mediaProbe ? !mediaProbe(String(userText || "").slice(-400)) : false; } catch { return false; }
};
let mediaProbe: ((text: string) => boolean) | null = null;
export const setShamMediaProbe = (fn: ((text: string) => boolean) | null): void => { mediaProbe = fn; };
export const wordsOnlyPrompt = (prompt: string): string => (/^\s*\[\[sham /.test(prompt) ? prompt.replace(/^(\s*\[\[sham )/, "$1text=1 ") : `[[sham text=1]]\n${prompt}`);

// chat_auto (app.py): one entry for a plain message — the Studio's sham_intent routes the clear cases (media request, live search) and the rest goes to
// generate_any. Same JSON as generate_any plus "route". An older Studio without chat_auto answers null, and the caller falls back to generate_any.
export async function shamChatAuto(prompt: string, maxNewTokens = 80, timeoutMs = 55000, opts: { bypassContentHeuristics?: boolean } = {}): Promise<ShamReply | null> {
  const body = await shamCall("chat_auto", { prompt, max_new_tokens: maxNewTokens }, timeoutMs);
  const reply = body ? await vetShamReply(parseShamReply(body), opts) : null;
  if (failedMediaOnPlainMessage(reply, prompt)) {
    const again = await shamCall("chat_auto", { prompt: wordsOnlyPrompt(prompt), max_new_tokens: maxNewTokens }, timeoutMs);
    const words = again ? await vetShamReply(parseShamReply(again), opts) : null;
    if (words && words.type === "text") return words;
  }
  return reply;
}

// chat_memory (app.py, 2026-10-14): chat_auto WITH memory — the chat's recent turns, rolling summary and facts from the database
// (src/lib/shamMemory.ts) plus the Studio's own per-user memory (sham_memory.py). An older Studio without chat_memory answers null, and the
// caller falls back to chat_auto. memory_forget deletes the Studio-side memory of one user.
export async function shamChatMemory(
  prompt: string,
  mem: { userId: string; history: { q: string; a: string }[]; summary: string; facts: Record<string, string> },
  maxNewTokens = 80,
  timeoutMs = 48000,
  opts: { bypassContentHeuristics?: boolean } = {},
): Promise<ShamReply | null> {
  const body = await shamCall(
    "chat_memory",
    { prompt, max_new_tokens: maxNewTokens, user_id: mem.userId, history: JSON.stringify(mem.history), summary: mem.summary, facts: JSON.stringify(mem.facts) },
    timeoutMs,
  );
  const reply = body ? await vetShamReply(parseShamReply(body), opts) : null;
  if (failedMediaOnPlainMessage(reply, prompt)) {
    const again = await shamCall(
      "chat_memory",
      { prompt: wordsOnlyPrompt(prompt), max_new_tokens: maxNewTokens, user_id: mem.userId, history: JSON.stringify(mem.history), summary: mem.summary, facts: JSON.stringify(mem.facts) },
      timeoutMs,
    );
    const words = again ? await vetShamReply(parseShamReply(again), opts) : null;
    if (words && words.type === "text") return words;
  }
  return reply;
}

export async function shamMemoryForget(userId: string, timeoutMs = 15000): Promise<boolean> {
  const body = await shamCall("memory_forget", { user_id: userId }, timeoutMs);
  return Boolean(body);
}

// ---- think (2026-10-14): ONE step where the model decides (reply / its own search / picture / sound / clip). No keyword rules on this path.
// Each call has its own short timeout; the outcome says WHY when there is no answer, so the bot can tell the user the truth.
export type ShamOutcome = { reply: ShamReply | null; failure?: "off" | "timeout" | "http" | "network" | "unreadable" };

/** Failure diagnostics are model-local so concurrent Sham v1/v2 calls cannot overwrite each other's error. */
const lastFailureByVariant = new Map<"v1" | "v2", string>();
const failureVariant = (): "v1" | "v2" => shamVariant.getStore() || "v1";
const getFailure = (): string => lastFailureByVariant.get(failureVariant()) || "";
const setFailure = (why: string): void => { lastFailureByVariant.set(failureVariant(), why); };
export const shamLastFailure = (): string => getFailure();
export const shamNoteFailure = (why: string): void => { setFailure(why); };
const note = (base: string, api: string, why: string) => { setFailure(api + " @ " + base.replace(/^https?:\/\//, "").replace(/\.api-inference\.modelscope\.(net|ai)/i, "").replace(/^studio-[^-]+-/, "").slice(0, 40) + ": " + why); };

async function shamCallOnceAt(base: string, api: string, payload: Record<string, unknown>, timeoutMs: number, bypassContentHeuristics = false): Promise<ShamOutcome> {
  const headers = await shamHeadersForBase(base);
  const deadline = Date.now() + timeoutMs;
  try {
    const submit = shamGradioSubmit(base, api, payload);
    const sub = await fetch(submit.url, { method: "POST", headers, body: submit.body, signal: AbortSignal.timeout(Math.max(1, deadline - Date.now())) });
    if (!sub.ok) { note(base, api, `HTTP ${sub.status} on submit`); return { reply: null, failure: "http" }; }
    const { event_id } = (await sub.json()) as { event_id?: string };
    if (!event_id) { note(base, api, "no event id"); return { reply: null, failure: "http" }; }
    const res = await fetch(`${base}/gradio_api/call/${api}/${event_id}`, { headers, signal: AbortSignal.timeout(Math.max(1000, deadline - Date.now())) });
    if (!res.ok) { note(base, api, `HTTP ${res.status} on result`); return { reply: null, failure: "http" }; }
    const rawReply = await readShamSse(res);
    const reply = await vetShamReply(rawReply === null ? null : parseShamReply(rawReply), { bypassContentHeuristics });
    if (!reply) note(base, api, "unreadable answer");
    return reply ? { reply } : { reply: null, failure: "unreadable" };
  } catch (e) {
    const name = (e as { name?: string })?.name || "";
    note(base, api, `${name || "error"} after ${Math.round((timeoutMs) / 1000)} s limit: ${String((e as Error)?.message || "").slice(0, 80)}`);
    return { reply: null, failure: name === "TimeoutError" || name === "AbortError" ? "timeout" : "network" };
  }
}

async function shamCallOnce(api: string, payload0: Record<string, unknown>, timeoutMs: number, bypassContentHeuristics = false): Promise<ShamOutcome> {
  if (!await shamStudioEnabledAsync()) { setFailure(`${api}: the Sham Studio token is empty in this environment`); return { reply: null, failure: "off" }; }
  const variant = shamVariant.getStore();
  if (variant !== "v1" && variant !== "v2") {
    setFailure(`${api}: no selected Sham variant; refusing model fallback`);
    return { reply: null, failure: "off" };
  }
  const payload = withMode(payload0, variant);
  const bases = await shamBasesAsync();
  if (!bases.length) {
    setFailure(`${api}: no dedicated Studio endpoint for the selected variant`);
    return { reply: null, failure: "off" };
  }
  const t0 = Date.now();
  let out: ShamOutcome = { reply: null, failure: "network" };
  for (let i = 0; i < bases.length; i++) {
    out = await tracked(bases[i], () => shamCallOnceAt(bases[i], api, payload, Math.max(3000, timeoutMs - (Date.now() - t0)), bypassContentHeuristics), (o) => o.failure === "network" || o.failure === "http" || shamBusyHop(o.reply));
    const hop = shamBusyHop(out.reply) || out.failure === "network" || out.failure === "http";        // busy, down or refusing: the next Studio (a timeout is not repeated: it may be working on it)
    if (!hop || i === bases.length - 1 || Date.now() - t0 > timeoutMs - 4000) return out;
  }
  return out;
}

export function shamThink(
  prompt: string,
  userId: string,
  mem?: { history: { q: string; a: string }[]; summary: string; facts: Record<string, string> } | null,
  maxNewTokens = 80,
  timeoutMs = 28000,
  bypassContentHeuristics = false,
): Promise<ShamOutcome> {
  return shamCallOutcome(
    "think",
    { prompt, max_new_tokens: maxNewTokens, user_id: userId, history: mem ? JSON.stringify(mem.history) : "", summary: mem?.summary || "", facts: mem ? JSON.stringify(mem.facts) : "" },
    timeoutMs,
    bypassContentHeuristics,
  );
}

// a Studio that has no `think` yet (not restarted): the endpoint answers 500 / not JSON at once -> the bot uses the older path, never a dead reply
export function shamThinkUnavailable(o: ShamOutcome): boolean {
  return !o.reply && (o.failure === "http" || o.failure === "unreadable");
}

export async function shamJobResult(job: string, detach = false, timeoutMs = 8000, bypassContentHeuristics = false): Promise<ShamOutcome> {
  const payload = { job_id: job, detach: detach ? "1" : "" };
  const bases = await shamStudioEnabledAsync() ? await shamBasesAsync() : [];
  if (bases.length <= 1) return shamCallOutcome("job_result", payload, timeoutMs, bypassContentHeuristics);
  let out: ShamOutcome = { reply: null, failure: "http" };            // a job lives on the Studio that started it: ask each one until it is found
  for (const b of bases) {
    out = await shamCallOnceAt(b, "job_result", payload, timeoutMs, bypassContentHeuristics);
    if (out.reply && out.reply.type !== "gone") return out;
  }
  return out;
}

// what the user is told when there is no answer (never "loading" unless the Studio itself says it is loading)
export function shamStatusText(o: ShamOutcome): string {
  const r = o.reply;
  if (r?.type === "loading") return "⏳ شام يحمّل النموذج الآن. أعد إرسال رسالتك بعد دقيقة.";
  if (r?.type === "busy") return "⌛ شام مشغول بطلب آخر الآن. أعد المحاولة بعد قليل.";
  if (r?.type === "gone") return "انتهت صلاحية هذا الطلب على الخادم. أعد إرسال رسالتك.";
  if (o.failure === "timeout") return "⌛ لم يكمل شام الرد في الوقت المتاح. أعد المحاولة بعد قليل.";
  if (o.failure === "http" || o.failure === "network") return "تعذّر الاتصال بخادم شام الآن. أعد المحاولة بعد قليل.";
  if (o.failure === "unreadable") return "خادم شام يعمل بنسخة أقدم لا تعرف هذا الطلب بعد.";
  return "تعذّر الرد الآن.";
}

export function shamPendingText(decision?: string): string {
  if (decision === "image") return "🎨 قرّر شام أن يرسم — سأرسل الصورة حين تجهز.";
  if (decision === "audio") return "🔊 قرّر شام أن يرد بصوت — سأرسله حين يجهز.";
  if (decision === "video") return "🎬 قرّر شام أن يصنع مقطعاً — سأرسله حين يجهز.";
  return "🧠 شام ما زال يفكّر (وقد يبحث) — سأرسل الرد حين يجهز.";
}

// A network blip (the connection never reached the Studio: a restart, a dropped link) is tried once more after a moment, as long as time is left;
// a timeout or an HTTP answer is never repeated (the Studio may already be working on it). Learned on Nova: a short outage is not worth an error message.
export async function shamCallOutcome(api: string, payload: Record<string, unknown>, timeoutMs: number, bypassContentHeuristics = false): Promise<ShamOutcome> {
  const t0 = Date.now();
  const first = await shamCallOnce(api, payload, timeoutMs, bypassContentHeuristics);
  if (first.failure !== "network" || Date.now() - t0 > timeoutMs - 6000) return first;
  await new Promise((res) => setTimeout(res, process.env.NODE_ENV === "test" ? 0 : 1500));
  return shamCallOnce(api, payload, Math.max(3000, timeoutMs - (Date.now() - t0)), bypassContentHeuristics);
}

// What Nova's loop does when a step comes back with nothing usable, for Sham's one-step `think` (the webhook has ~60 s, so every wait is bounded):
// "busy" (the Studio is on another request) is asked again after a moment, twice at most; a text reply with no text at all is asked once more.
// Whatever the model writes is passed on untouched; nothing is invented. `budgetMs` is the time this call may use in total.
export async function shamThinkPatient(
  prompt: string,
  userId: string,
  mem: Parameters<typeof shamThink>[2],
  maxNewTokens: number,
  timeoutMs: number,
  budgetMs = 40000,
  bypassContentHeuristics = false,
): Promise<ShamOutcome> {
  const t0 = Date.now();
  let out = await shamThink(prompt, userId, mem, maxNewTokens, timeoutMs, bypassContentHeuristics);
  let busy = 0, empty = 0;
  for (;;) {
    const r = out.reply;
    const left = budgetMs - (Date.now() - t0);
    if (r?.type === "busy" && busy < 2 && left > timeoutMs / 2) {
      busy++;
      await new Promise((res) => setTimeout(res, process.env.NODE_ENV === "test" ? 0 : 3000));
    } else if (r?.type === "text" && !(r.text || "").trim() && empty < 1 && left > timeoutMs / 2) {
      empty++;
    } else return out;
    out = await shamThink(prompt, userId, mem, maxNewTokens, Math.max(5000, Math.min(timeoutMs, budgetMs - (Date.now() - t0))), bypassContentHeuristics);
  }
}

/** How many new tokens one reply may use. Sham Pro / open: the Studio cap (4096). The model stops at EOS, so a short reply is not delayed. The closed small body stays at 80. SHAM_REPLY_TOKENS overrides. */
export const shamReplyTokens = (): number => Number(process.env.SHAM_REPLY_TOKENS) || ((process.env.SHAM_LIMITS || "").trim().toLowerCase() === "open" || shamVariant.getStore() === "v2" ? 4096 : 80);
