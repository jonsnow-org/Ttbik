// The owner's isolated graphical Linux desktop: Nova 1 uses the shared hub; Nova 2 requires its own configured Studio.
// A verified user+model session owns its own display, home directory and UID;
// only bounded input actions and JPEG frames cross the authenticated Gradio API.
import { browserStudioFor, sharedHubStudio, studioCall, studioStream } from "@/lib/browserComputer";
import { shamEndpointFor, shamTokenFor, shamEndpointForAsync, shamTokenForAsync } from "@/lib/shamStudio";

export type DesktopArgs = {
  action?: string;
  app?: "browser" | "terminal" | "files" | "writer" | "calc" | "impress" | "draw" | "inkscape" | "gimp" | "audacity";
  url?: string;
  x?: number;
  y?: number;
  x2?: number;
  nopic?: boolean;
  y2?: number;
  button?: "left" | "middle" | "right";
  text?: string;
  key?: string;
  direction?: "up" | "down" | "left" | "right";
  amount?: number;
  width?: number;
  height?: number;
};

/** Nova 1 uses the shared computer hub; Nova 2 uses only NOVA2_COMPUTER_STUDIO_URL.
 *  Sham/Sham Pro use their own embedded model Studio. The Mini App is a viewer/controller, not a shared backend. */
export function desktopTargetFor(modelId: string | undefined): { base: string; own: boolean } | null {
  if (modelId === "sham_v2") {      // owner 2026-12-10: Sham Pro's desktop and browser run on the strong shared hub (its own session), its own Studio is the fallback
    const hub = sharedHubStudio();
    if (hub) return { base: hub, own: false };
  }
  if (modelId === "sham" || modelId === "sham_v2") {
    const url = shamEndpointFor(modelId === "sham_v2" ? "v2" : "v1");
    return url ? { base: url, own: true } : null;
  }
  const hub = browserStudioFor(modelId);
  return hub ? { base: hub, own: false } : null;
}

export async function desktopTargetForAsync(modelId: string | undefined): Promise<{ base: string; own: boolean } | null> {
  if (modelId === "sham_v2") {
    const hub = sharedHubStudio();
    if (hub) return { base: hub, own: false };
  }
  if (modelId === "sham" || modelId === "sham_v2") {
    const variant = modelId === "sham_v2" ? "v2" : "v1";
    const base = await shamEndpointForAsync(variant);
    return base ? { base, own: true } : null;
  }
  return desktopTargetFor(modelId);
}

const ACTIONS = new Set([
  "status", "start", "frame", "state", "stop", "launch",
  "click", "move", "type", "key", "scroll",
  "dblclick", "drag", "mousedown", "mouseup", "clipboard_set", "clipboard_get", "pointer",
]);

export function cleanDesktopArgs(input: DesktopArgs): Record<string, unknown> | null {
  const action = String(input.action || "").toLowerCase();
  if (!ACTIONS.has(action)) return null;
  const out: Record<string, unknown> = { action };
  if (action === "start") {
    // the page asks for a desktop shaped like its own screen area (a phone is tall), so the picture fills it
    if (Number.isFinite(Number(input.width)) && Number.isFinite(Number(input.height))) {
      out.width = Math.max(640, Math.min(1600, Math.trunc(Number(input.width))));
      out.height = Math.max(600, Math.min(1500, Math.trunc(Number(input.height))));
    }
  }
  if (action === "launch") {
    const app = String(input.app || "");
    if (!["browser", "terminal", "files", "writer", "calc", "impress", "draw", "inkscape", "gimp", "audacity"].includes(app)) return null;
    out.app = app;
    if (input.url !== undefined) out.url = String(input.url).trim().slice(0, 2000);
  }
  if (["click", "move", "dblclick", "drag", "mousedown", "mouseup"].includes(action)) {
    if (!Number.isFinite(Number(input.x)) || !Number.isFinite(Number(input.y))) return null;
    out.x = Math.max(0, Math.min(1599, Math.trunc(Number(input.x))));
    out.y = Math.max(0, Math.min(1499, Math.trunc(Number(input.y))));
    if (action === "drag") {
      if (!Number.isFinite(Number(input.x2)) || !Number.isFinite(Number(input.y2))) return null;
      out.x2 = Math.max(0, Math.min(1599, Math.trunc(Number(input.x2))));
      out.y2 = Math.max(0, Math.min(1499, Math.trunc(Number(input.y2))));
    }
    if (action === "click" || action === "mousedown" || action === "mouseup") {
      const button = String(input.button || "left");
      if (!["left", "middle", "right"].includes(button)) return null;
      out.button = button;
    }
  }
  if (action === "type" || action === "clipboard_set") {
    if (input.text === undefined) return null;
    out.text = String(input.text).slice(0, action === "type" ? 1200 : 20000);
  }
  if (["type", "key", "scroll"].includes(action) && input.nopic === true) out.nopic = true;   // the live stream shows the result: no picture is waited for
  if (action === "key") {
    const key = String(input.key || "");
    if (!/^[A-Za-z0-9_+-]{1,40}$/.test(key)) return null;
    out.key = key;
  }
  if (action === "scroll") {
    const direction = String(input.direction || "down");
    if (!["up", "down", "left", "right"].includes(direction)) return null;
    out.direction = direction;
    if (Number.isFinite(Number(input.x)) && Number.isFinite(Number(input.y))) {
      out.x = Math.max(0, Math.min(1599, Math.trunc(Number(input.x))));
      out.y = Math.max(0, Math.min(1499, Math.trunc(Number(input.y))));
    }
    out.amount = Math.max(1, Math.min(8, Math.trunc(Number(input.amount) || 3)));
  }
  return out;
}

/** Stream screen frames and activity for one verified user:model session. */
export async function desktopLive(
  modelId: string | undefined,
  session: string,
  seconds = 20,
  fetchImpl: typeof fetch = globalThis.fetch,
): Promise<Response> {
  const target = await desktopTargetForAsync(modelId);
  if (!target) throw new Error("the graphical desktop is unavailable for this model");
  const base = target.base;
  if (!session || session.length > 240) throw new Error("invalid desktop session");
  const duration = Number.isFinite(Number(seconds)) ? Math.max(1, Math.min(25, Number(seconds))) : 20;
  if (target.own) return studioStream(
    base,
    "desktop_live",
    { session, seconds: duration },
    fetchImpl,
    (duration + 15) * 1000,
    modelId === "sham_v2" && target.own, // only Sham 2 retries 412 when the Studio explicitly reports a transient warm-up/deploy state
    target.own && (modelId === "sham" || modelId === "sham_v2") ? await shamTokenForAsync(modelId === "sham_v2" ? "v2" : "v1", base) : undefined,
  );
  return studioStream(base, "live", {
    session,
    seconds: duration,
    interval: 0.4,
    quality: 68,
    scale: 1,
  }, fetchImpl, (duration + 15) * 1000);
}

export async function desktopDo(
  modelId: string | undefined,
  session: string,
  args: DesktopArgs,
  fetchImpl: typeof fetch = globalThis.fetch,
): Promise<Record<string, any>> {
  const target = desktopTargetFor(modelId);
  if (!target) return { ok: false, error: "the graphical desktop is unavailable for this model" };
  const base = target.base;
  const clean = cleanDesktopArgs(args);
  if (!clean) return { ok: false, error: "invalid graphical desktop action or arguments" };
  // A Sham's own host takes "state" for a screen read; "frame" is the shared hub's action name (live 2027-01-01: Sham 1 answered
  // «unknown desktop action 'frame'»). Translate only this viewer fallback, never the model's learned desktop tool or the hub's path.
  const studioArgs = (modelId === "sham" || modelId === "sham_v2") && target.own && clean.action === "frame"
    ? { ...clean, action: "state" }
    : clean;
  try {
    return await studioCall(
      base,
      "desktop_do",
      { ...studioArgs, session },
      fetchImpl,
      45000,
      target.own && (modelId === "sham" || modelId === "sham_v2") ? shamTokenFor(modelId === "sham_v2" ? "v2" : "v1", base) : undefined,
    );
  } catch (error) {
    return { ok: false, error: String((error as Error)?.message || error).slice(0, 240) };
  }
}
