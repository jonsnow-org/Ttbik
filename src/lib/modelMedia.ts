/**
 * ONE place that decides which Studio makes a model's picture / sound / clip (owner 2026-11-04: every model makes all three kinds,
 * each on ITS OWN Studio and weights; nothing silently falls back to another model's generator).
 *   Nova (coder):  image = its photoreal Studio (photoWeightMedia "coder"); speech + video = Nova's media Studio (NOVA_MEDIA_URL).
 */
import { defaultModelId } from "@/lib/defaultModel";
import { makePhotoMedia, photoWeightConfigured, photoWeightProfile } from "@/lib/photoWeightMedia";
import { modelHostAllowed } from "@/lib/modelHosts";
import { novaMakeMedia, novaMediaConfigured, novaMediaUrl, type MediaReply } from "@/lib/novaMedia";
import { nova2Urls } from "@/lib/openCoderStudio";

export type MediaKind = "image" | "audio" | "video";
/** Nova 2 has no implicit Nova generator. Its media endpoint must be provisioned separately. */
export function nova2MediaUrl(): string {
  const raw = (process.env.NOVA2_MEDIA_STUDIO_URL || "").trim();
  if (!raw || /^(off|none|0)$/i.test(raw) || !/^https:\/\//i.test(raw)) return "";
  if (!modelHostAllowed(raw)) return "";
  const base = raw.replace(/\/+$/, "");
  const forbidden = [
    novaMediaUrl(),
    (process.env.NOVA_COMPUTER_STUDIO_URL || process.env.COMPUTER_STUDIO_URL || "").trim(),
    (process.env.NOVA2_COMPUTER_STUDIO_URL || "").trim(),
    (process.env.NOVA_IMAGE_STUDIO_URL || "").trim(),
    ...(process.env.SHAM_V1_LIGHTNING_URLS || "").split(",").map((x) => x.trim()),
    (process.env.SHAM_V2_URL || "").trim(),
    (process.env.SHAM_MEDIA_STUDIO_URL || "").trim(),
    (process.env.SHAM_V2_MEDIA_STUDIO_URL || "").trim(),
    ...nova2Urls(),
  ].map((x) => x.replace(/\/+$/, "")).filter(Boolean);
  if (forbidden.includes(base) || /\.modelscope\.(net|ai)(\/|$)/i.test(base) || /nova-inference-server|coder-inference-server|epicrealism-image-test|sham/i.test(base)) return "";
  return base;
}

/** The selected model's own media Studio. No address from another model is ever borrowed. */
export function ownMediaBase(model: string | undefined): string {
  const id = model || defaultModelId();
  const base = id === "coder" ? novaMediaUrl() : id === "nova2" ? nova2MediaUrl() : "";
  return /nova-inference-server/i.test(base) ? "" : base;
}

const MODEL_NAMES: Record<string, string> = { coder: "Nova", nova2: "Nova 2", sham_v2: "Sham v2" };
export const mediaModelName = (model: string | undefined): string => MODEL_NAMES[model || defaultModelId()] || String(model);

/** Is the selected model's own route configured with an HTTPS endpoint and matching credentials? This is not a live health probe. */
export function modelMediaConfigured(model: string | undefined, kind: MediaKind): boolean {
  const id = model || defaultModelId();
  if (kind === "image" && photoWeightProfile(id)) return photoWeightConfigured(id);
  const base = ownMediaBase(id);
  return Boolean(base && novaMediaConfigured(base, id));
}

/** Makes media with the selected model's OWN generator. A model without one gets a typed error, never another model's output. */
export async function makeModelMedia(
  model: string | undefined,
  kind: MediaKind,
  prompt: string,
  opts: { seconds?: number; aspect?: "wide" | "tall" | "square"; timeoutMs?: number; raw?: boolean; fetchImpl?: typeof fetch } = {},
): Promise<MediaReply | null> {
  const id = model || defaultModelId();
  if (kind === "image" && photoWeightProfile(id)) {
    return makePhotoMedia(id, prompt, { timeoutMs: opts.timeoutMs ?? 420000, bypassNegativePrompt: opts.raw, aspect: opts.aspect, ...(opts.fetchImpl ? { fetchImpl: opts.fetchImpl } : {}) });
  }
  const base = ownMediaBase(id);
  if (!base) return { type: "error", reason: "no_own_generator", text: `لا يوجد مولّد ${kind === "image" ? "صور" : kind === "audio" ? "صوت" : "فيديو"} خاص بـ ${mediaModelName(id)} مُعدّ حالياً؛ لم يُستخدم مولّد نموذج آخر.` };
  return novaMakeMedia(kind, prompt, {
    base,
    timeoutMs: opts.timeoutMs ?? (kind === "video" ? 300000 : 240000),
    bypassContentHeuristics: opts.raw,
    ...(kind === "video" ? { seconds: opts.seconds ?? 10 } : {}),
    ...(opts.fetchImpl ? { fetchImpl: opts.fetchImpl } : {}),
  });
}
