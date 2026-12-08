/**
 * Per-model photorealistic image Studio router.
 * Each identity must name its dedicated non-ModelScope endpoint and its matching Lightning credential.
 * This module never tries another Studio and refuses mismatched model/hash output.
 */
import { defaultModelId } from "@/lib/defaultModel";
import { getSecret, secretCached } from "@/lib/hostedSecrets";
import { modelHostAllowed } from "@/lib/modelHosts";

export type PhotoModelId = "coder";
export type PhotoWeightProfile = {
  modelId: PhotoModelId; displayName: string; sourceModel: string; modelRepo: string;
  endpointEnv: string; defaultEndpoint: string; resolution: string; steps: number; cfg: number; negative: string; validationStatus: "previously_passed" | "needs_retest"; expectedCheckpointSha256?: string;
};
export type PhotoMediaMetadata = Record<string, unknown> & {
  result: "image_generated"; model_repo: string; checkpoint_sha256: string; image_sha256?: string; seconds?: number;
};
export type PhotoMediaReply =
  | { type: "image"; b64: string; mime: "image/png"; text: string; metadata: PhotoMediaMetadata }
  | { type: "error"; reason: string; text: string };

const COMMON_NEGATIVE =
  "cartoon, anime, illustration, drawing, painting, cgi, 3d render, doll, plastic skin, waxy skin, airbrushed, deformed eyes, asymmetrical eyes, bad anatomy, bad proportions, malformed hands, extra fingers, fused fingers, missing fingers, extra limbs, blurry, low quality, jpeg artifacts, watermark, logo, text";

export const PHOTO_WEIGHT_PROFILES: Record<PhotoModelId, PhotoWeightProfile> = {
  // Existing Nova route is preserved during the donor bake-off; no candidate points to this repo.
  coder: { modelId: "coder", displayName: "Nova AI", sourceModel: "emilianJR/epiCRealism",
    modelRepo: "novaai2026/epicrealism-image-test-models", endpointEnv: "NOVA_IMAGE_STUDIO_URL",
    defaultEndpoint: "",
    expectedCheckpointSha256: "657a6b9cf3594b1c30f1b7bc35418e07caaaa0ca668fbefb13bbecc5391181e0",
    resolution: "512 × 768", steps: 24, cfg: 7, negative: COMMON_NEGATIVE,
    validationStatus: "previously_passed" },
  // Sham v2 has no entry: it makes every picture with its OWN internal generator (sham-v2-server). realistic-vision-v6-test was the removed
  // Gemma candidate's weight (owner 2026-11-11: no external generator for Sham v2).
};

const cleanBase = (value: string): string => value.trim().replace(/\/+$/, "");
export function photoWeightProfile(model: string | undefined): PhotoWeightProfile | null {
  const id = (model || defaultModelId()) as PhotoModelId;
  return Object.prototype.hasOwnProperty.call(PHOTO_WEIGHT_PROFILES, id) ? PHOTO_WEIGHT_PROFILES[id] : null;
}
export function photoWeightEndpoint(profile: PhotoWeightProfile): string {
  const value = (process.env[profile.endpointEnv] || "").trim();
  if (!value || /^(off|none|0)$/i.test(value)) return "";
  if (!modelHostAllowed(value)) return "";
  return cleanBase(value);
}
function photoToken(): string {
  return (process.env.NOVA_IMAGE_LIGHTNING_TOKEN || secretCached("AI_NOVA_IMAGE_LIGHTNING_TOKEN") || "").trim();
}
async function photoTokenAsync(): Promise<string> {
  return ((process.env.NOVA_IMAGE_LIGHTNING_TOKEN || await getSecret("AI_NOVA_IMAGE_LIGHTNING_TOKEN") || "") as string).trim();
}

/** Configuration-only preflight. This does not claim the Studio is live or that its checkpoint is ready. */
export function photoWeightConfigured(model: string | undefined): boolean {
  const profile = photoWeightProfile(model);
  if (!profile) return false;
  const endpoint = photoWeightEndpoint(profile);
  return /^https:\/\//i.test(endpoint) && Boolean(photoToken());
}
function dataValues(sse: string): unknown[] {
  const out: unknown[] = [];
  for (const line of sse.split(/\r?\n/)) {
    if (!line.startsWith("data:")) continue;
    const raw = line.slice(5).trim();
    if (!raw) continue;
    try { out.push(JSON.parse(raw)); } catch { /* ignore Gradio event metadata */ }
  }
  return out;
}
function walk(value: unknown, visit: (value: Record<string, unknown>) => void): void {
  if (Array.isArray(value)) { for (const item of value) walk(item, visit); return; }
  if (!value || typeof value !== "object") return;
  const obj = value as Record<string, unknown>;
  visit(obj);
  for (const child of Object.values(obj)) if (child && (Array.isArray(child) || typeof child === "object")) walk(child, visit);
}
function decodeInner(value: unknown): unknown {
  if (typeof value !== "string") return value;
  try { return JSON.parse(value); } catch { return value; }
}
async function sseUntilComplete(response: Response): Promise<string> {
  if (!response.body) return response.text();
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let raw = "";
  try {
    while (true) {
      const result = await reader.read();
      raw += decoder.decode(result.value, { stream: !result.done });
      if (/\bevent: complete\b/.test(raw) || /\bevent: error\b/.test(raw) || result.done) break;
    }
    return raw;
  } finally {
    try { await reader.cancel(); } catch { /* stream already closed */ }
    try { reader.releaseLock(); } catch { /* closed */ }
  }
}
function findStatus(values: unknown[]): Record<string, unknown> | null {
  let found: Record<string, unknown> | null = null;
  for (const value of values) walk(decodeInner(value), (obj) => { if (!found && typeof obj.phase === "string") found = obj; });
  return found;
}
function findImageAndMetadata(values: unknown[]): { file: Record<string, unknown> | null; metadata: Record<string, unknown> | null } {
  let file: Record<string, unknown> | null = null;
  let metadata: Record<string, unknown> | null = null;
  for (const value of values) walk(decodeInner(value), (obj) => {
    if (!file && (typeof obj.path === "string" || typeof obj.url === "string")) file = obj;
    if (!metadata && obj.result === "image_generated") metadata = obj;
  });
  return { file, metadata };
}
function safeRelativeFilePath(file: Record<string, unknown>): string | null {
  let path = typeof file.path === "string" ? file.path : "";
  if (!path && typeof file.url === "string") {
    try { path = new URL(file.url).pathname; } catch { return null; }
  }
  const marker = "/gradio_api/file=";
  if (path.includes(marker)) path = path.slice(path.indexOf(marker) + marker.length);
  path = path.replace(/^\/+/, "");
  if (!path || path.includes("..") || path.includes("\0")) return null;
  return path;
}
function encodedGradioPath(path: string): string {
  return path.split("/").map((segment) => encodeURIComponent(segment)).join("/");
}
async function submitAndRead(
  base: string, api: string, payload: Record<string, unknown>, headers: Record<string, string>,
  timeoutMs: number, fetchImpl: typeof fetch,
): Promise<string> {
  // A refused submit (the ModelScope gateway answers 429 when asked in a burst, 500/502-504 while a Studio is under memory pressure or restarting) created no job yet, so asking again is safe.
  let submit!: Response;
  for (let attempt = 0; attempt < 4; attempt++) {
    submit = await fetchImpl(base + "/gradio_api/call/" + api, {
      method: "POST", headers, body: JSON.stringify(payload), signal: AbortSignal.timeout(Math.min(timeoutMs, 30000)),
    });
    if (submit.ok || ![429, 500, 502, 503, 504].includes(submit.status) || attempt === 3) break;
    await new Promise((resolve) => setTimeout(resolve, [3000, 8000, 15000][attempt] + Math.floor(Math.random() * 1500)));
  }
  if (!submit.ok) throw new Error("HTTP " + submit.status + " while submitting " + api);
  const eventId = String((await submit.json() as { event_id?: string }).event_id || "");
  if (!eventId) throw new Error("The image Studio did not return an event id for " + api + ".");
  const stream = await fetchImpl(base + "/gradio_api/call/" + api + "/" + encodeURIComponent(eventId), {
    headers, signal: AbortSignal.timeout(timeoutMs),
  });
  if (!stream.ok) throw new Error("HTTP " + stream.status + " while waiting for " + api);
  const body = await sseUntilComplete(stream);
  if (/\bevent: error\b/.test(body)) {
    const m = /event: error\s*\n\s*data:\s*([^\n]*)/.exec(body);
    const why = String(m?.[1] || "").replace(/\\n/g, " ").slice(0, 200);
    throw new Error("The Studio returned an error event for " + api + (why && why !== "null" ? ": " + why : "") + ".");
  }
  if (!/\bevent: complete\b/.test(body)) throw new Error("The Studio did not complete " + api + " within " + timeoutMs + "ms.");
  return body;
}

/** Generate with exactly the image Studio assigned to the selected chat model. */
/** wide = 768 × 512 (scenes, several subjects), square = 512 × 512, tall = the portrait frame; no aspect = the model profile\'s own frame. Every image Studio offers these three. */
export function frameFor(profileResolution: string, aspect?: "wide" | "tall" | "square"): string {
  if (aspect === "wide") return "768 × 512";
  if (aspect === "square") return "512 × 512";
  if (aspect === "tall") return profileResolution.startsWith("512 × 768") ? profileResolution : "512 × 768";
  return profileResolution;
}
export async function makePhotoMedia(
  model: string | undefined, prompt: string,
  opts: { negativePrompt?: string; seed?: number; timeoutMs?: number; fetchImpl?: typeof fetch; bypassNegativePrompt?: boolean; aspect?: "wide" | "tall" | "square" } = {},
): Promise<PhotoMediaReply> {
  const profile = photoWeightProfile(model);
  if (!profile) return { type: "error", reason: "model_not_mapped", text: "No independent image weight is assigned to model " + (model || "unknown") + ". Nothing was sent to another Studio." };
  const base = photoWeightEndpoint(profile);
  if (!base) return { type: "error", reason: "studio_disabled", text: profile.displayName + "'s dedicated image Studio is disabled. No fallback was attempted." };
  const token = await photoTokenAsync();
  if (!token) return { type: "error", reason: "missing_token", text: "The dedicated Lightning image token is not configured on the bot server. No fallback was attempted." };
  let description = String(prompt || "").trim();
  // A short subject such as "a lion" is a valid request: give it a minimal frame instead of refusing it.
  if (description.length >= 2 && description.length < 8) description = "a photo of " + description;
  if (description.length < 8 || description.length > 1800) return { type: "error", reason: "bad_prompt", text: "The image description must be between 8 and 1800 characters." };
  const fetchImpl = opts.fetchImpl || fetch;
  const timeoutMs = Math.max(30000, Math.min(900000, Number(opts.timeoutMs) || 360000));
  const headers: Record<string, string> = { "Content-Type": "application/json", Authorization: "Bearer " + token };
  const startedAt = Date.now();

  try {
    // a Studio that is warming up answers phase=loading; wait for it inside the deadline instead of losing the picture to a cold start
    let status = findStatus(dataValues(await submitAndRead(base, "status", { data: [] }, headers, Math.min(timeoutMs, 15000), fetchImpl)));
    for (let i = 0; status && status.phase === "loading" && Date.now() < startedAt + timeoutMs - 20000 && i < 12; i++) {
      await new Promise((r) => setTimeout(r, process.env.NODE_ENV === "test" ? 0 : 5000));
      status = findStatus(dataValues(await submitAndRead(base, "status", { data: [] }, headers, Math.min(timeoutMs, 15000), fetchImpl)));
    }
    if (!status || status.phase !== "ready") {
      const phase = String(status?.phase || "unreadable");
      return { type: "error", reason: "studio_not_ready", text: profile.displayName + "'s own image Studio is " + phase + ". No other model or Studio was used." };
    }
    const statusRepo = String(status.model_repo || status.modelscope_model_repo || "");
    const statusHash = String(status.checkpoint_sha256 || "");
    if (statusRepo !== profile.modelRepo || !/^[a-f0-9]{64}$/i.test(statusHash) || (profile.expectedCheckpointSha256 && statusHash !== profile.expectedCheckpointSha256)) {
      return { type: "error", reason: "model_identity_mismatch", text: profile.displayName + "'s image Studio did not prove the expected private model repository and SHA-256 checkpoint. Generation was refused." };
    }

    const seed = Number.isInteger(opts.seed) ? Number(opts.seed) : Math.floor(Date.now() / 1000) % 2147483647;
    const payload = { data: [
      description, opts.bypassNegativePrompt ? "" : String(opts.negativePrompt ?? profile.negative).slice(0, 1800),
      frameFor(profile.resolution, opts.aspect), profile.steps, profile.cfg, seed,
    ] };
    const outputSse = await submitAndRead(base, "image", payload, headers, timeoutMs, fetchImpl);
    const found = findImageAndMetadata(dataValues(outputSse));
    if (!found.file || !found.metadata) return { type: "error", reason: "missing_image_metadata", text: profile.displayName + "'s Studio completed without a verifiable image file and model metadata." };
    if (found.metadata.model_repo !== profile.modelRepo || String(found.metadata.checkpoint_sha256 || "") !== statusHash) {
      return { type: "error", reason: "generated_checkpoint_mismatch", text: "The generated image metadata did not match " + profile.displayName + "'s ready checkpoint. The image was discarded; no fallback was attempted." };
    }
    if (found.metadata.result !== "image_generated") return { type: "error", reason: "generation_not_confirmed", text: "The Studio did not confirm a successful image generation." };
    const path = safeRelativeFilePath(found.file);
    if (!path) return { type: "error", reason: "bad_file_path", text: "The Studio returned an invalid image file path." };
    const fileResponse = await fetchImpl(base + "/gradio_api/file=/" + encodedGradioPath(path), {
      headers, signal: AbortSignal.timeout(Math.min(timeoutMs, 120000)),
    });
    if (!fileResponse.ok) throw new Error("HTTP " + fileResponse.status + " while downloading the generated image");
    const mime = (fileResponse.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
    if (mime && !mime.startsWith("image/") && mime !== "application/octet-stream") throw new Error("The Studio returned a non-image file (" + mime + ").");
    const bytes = Buffer.from(await fileResponse.arrayBuffer());
    if (bytes.length < 1000) throw new Error("The generated image file is empty or truncated.");
    return {
      type: "image", b64: bytes.toString("base64"), mime: "image/png",
      text: "Generated by " + profile.displayName + "'s dedicated image-weight Studio.",
      metadata: found.metadata as PhotoMediaMetadata,
    };
  } catch (error) {
    const message = String((error as Error)?.message || error).slice(0, 240);
    return { type: "error", reason: "studio_error", text: profile.displayName + "'s own image Studio failed: " + message + ". No other Studio or model was used." };
  }
}


export type PhotoWeightStatus = {
  modelId: PhotoModelId;
  displayName: string;
  sourceModel: string;
  modelRepo: string;
  endpoint: string;
  ready: boolean;
  validationStatus: "previously_passed" | "needs_retest";
  phase: string;
  checkpointSha256: string | null;
  sourceRevision: string | null;
  memoryGb: number | null;
  detail: string;
};

/** Owner-panel probe for every image weight; status only, no generation. */
export async function photoWeightStatus(fetchImpl: typeof fetch = fetch): Promise<PhotoWeightStatus[]> {
  const token = await photoTokenAsync();
  return Promise.all(Object.values(PHOTO_WEIGHT_PROFILES).map(async (profile) => {
    const endpoint = photoWeightEndpoint(profile);
    const base: PhotoWeightStatus = {
      modelId: profile.modelId, displayName: profile.displayName, sourceModel: profile.sourceModel,
      modelRepo: profile.modelRepo, endpoint, ready: false, validationStatus: profile.validationStatus, phase: endpoint ? "unknown" : "off",
      checkpointSha256: null, sourceRevision: null, memoryGb: null, detail: "",
    };
    if (!endpoint) return { ...base, detail: "Studio endpoint disabled" };
    if (!token) return { ...base, phase: "no_token", detail: "No ModelScope API token configured" };
    try {
      const headers = { "Content-Type": "application/json", Authorization: "Bearer " + token };
      const sse = await submitAndRead(endpoint, "status", { data: [] }, headers, 12000, fetchImpl);
      const state = findStatus(dataValues(sse));
      if (!state) return { ...base, phase: "unreadable", detail: "Studio status payload was not readable" };
      const phase = String(state.phase || "unknown");
      const repo = String(state.model_repo || state.modelscope_model_repo || "");
      const hash = String(state.checkpoint_sha256 || "");
      const validHash = /^[a-f0-9]{64}$/i.test(hash);
      const expectedMatches = !profile.expectedCheckpointSha256 || profile.expectedCheckpointSha256 === hash;
      const ready = phase === "ready" && repo === profile.modelRepo && validHash && expectedMatches;
      const reason = phase !== "ready" ? String(state.error || ("phase=" + phase))
        : repo !== profile.modelRepo ? "Model repository mismatch"
        : !validHash ? "Checkpoint SHA-256 missing"
        : !expectedMatches ? "Checkpoint SHA-256 differs from the previously verified source" : "";
      return {
        ...base, ready, phase: ready ? "ready" : phase,
        checkpointSha256: validHash ? hash : null,
        sourceRevision: typeof state.source_revision === "string" ? state.source_revision : null,
        memoryGb: Number.isFinite(Number(state.memory_gb)) ? Number(state.memory_gb) : null,
        detail: reason.slice(0, 240),
      };
    } catch (error) {
      return { ...base, phase: "down", detail: String((error as Error)?.message || error).slice(0, 180) };
    }
  }));
}
