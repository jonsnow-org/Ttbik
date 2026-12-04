// Hourly supervision of the owner's three models, running inside the always-on app host (Oracle, started from
// src/instrumentation-node.ts). Owner's order 2026-12-04: the watch belongs in the app, not in GitHub Actions.
//
// It only probes the endpoints that are already configured (environment variable or the owner's encrypted
// /secret value) with each model's own bearer token, groups them per model (Nova, Sham Pro, Sham 1), and tells
// the owner in Telegram when a model stops or starts answering. It never invents a fallback, never prints a
// token, and never tries to wake a Studio itself: waking needs the Lightning account, which only the owner has.
import { getSecret } from "@/lib/hostedSecrets";

export type WatchedModel = "nova" | "sham-pro" | "sham";
export const MODELS: readonly WatchedModel[] = ["nova", "sham-pro", "sham"] as const;
export type ModelState = "ok" | "down" | "unconfigured";
export type WatchStates = Record<WatchedModel, ModelState>;
export type WatchTarget = { model: WatchedModel; url: string };
export type ProbeResult = WatchTarget & { status: string; ok: boolean };
export type WatchReport = {
  at: string;
  states: WatchStates;
  results: ProbeResult[];
  noToken: WatchedModel[];
};

export const MODEL_LABEL: Record<WatchedModel, string> = { nova: "نوفا", "sham-pro": "شام برو", sham: "شام 1" };

const URL_KEYS: Record<WatchedModel, string[]> = {
  nova: ["NOVA_STUDIO_URLS"],
  "sham-pro": ["SHAM_V2_URL"],
  sham: ["SHAM_MODELSCOPE_URL", "SHAM_V1_URL", "SHAM_V1_LIGHTNING_URLS"],
};

/** Encrypted /secret names read when the matching environment variable is empty. */
const URL_SECRETS: Record<string, string> = {
  NOVA_STUDIO_URLS: "AI_NOVA_LIGHTNING_URLS",
  SHAM_V2_URL: "AI_SHAM_V2_LIGHTNING_URL",
  SHAM_MODELSCOPE_URL: "AI_SHAM_V1_URL",
  SHAM_V1_URL: "AI_SHAM_V1_URL",
  SHAM_V1_LIGHTNING_URLS: "AI_SHAM_V1_LIGHTNING_URLS",
};

const TOKEN_KEYS: Record<WatchedModel, string[]> = {
  nova: ["NOVA_LIGHTNING_TOKEN", "AI_NOVA_LIGHTNING_TOKEN"],
  "sham-pro": ["SHAM_V2_LIGHTNING_TOKEN", "AI_SHAM_V2_LIGHTNING_TOKEN"],
  sham: ["SHAM_V1_LIGHTNING_TOKEN", "AI_SHAM_V1_LIGHTNING_TOKEN", "SHAM_V1_TOKEN", "AI_SHAM_V1_TOKEN"],
};

const TOKEN_SECRETS: Record<WatchedModel, string[]> = {
  nova: ["AI_NOVA_LIGHTNING_TOKEN"],
  "sham-pro": ["AI_SHAM_V2_LIGHTNING_TOKEN"],
  sham: ["AI_SHAM_V1_TOKEN", "AI_SHAM_V1_LIGHTNING_TOKEN"],
};

function hostOf(url: string): string {
  try { return new URL(url).hostname.toLowerCase(); } catch { return ""; }
}

/** A Lightning service host, or (Sham 1 only) its own ModelScope Studio. Another model's host is never accepted. */
function hostAllowed(model: WatchedModel, raw: string): boolean {
  let url: URL;
  try { url = new URL(raw.trim()); } catch { return false; }
  if (url.protocol !== "https:") return false;
  const host = url.hostname.toLowerCase();
  const lightning = /\.lightning\.ai$/.test(host) || /\.litng\.ai$/.test(host);
  if (model === "sham") {
    if (/^nova-|nova-inference-server|coder-inference/.test(host)) return false;     // another model's Studio is never Sham's route
    if (lightning) return !/sham-v2/.test(host);
    return /\.modelscope\.(net|ai|cn)$/.test(host) && !/sham-v2/.test(host);
  }
  if (!lightning) return false;
  return model === "sham-pro" ? !/sham-v1/.test(host) : !/sham-/.test(host);
}

/** Every configured endpoint, per model, from the environment alone (no I/O). */
export function modelTargets(env: Record<string, string | undefined> = process.env): WatchTarget[] {
  const out: WatchTarget[] = [];
  for (const model of MODELS) {
    const seen = new Set<string>();
    for (const key of URL_KEYS[model]) {
      for (const part of String(env[key] || "").split(",")) {
        const url = part.trim().replace(/\/+$/, "");
        if (!hostAllowed(model, url)) continue;
        if (seen.has(url)) continue;
        seen.add(url);
        out.push({ model, url });
      }
    }
  }
  return out;
}

async function firstValue(env: Record<string, string | undefined>, keys: string[], secrets: string[]): Promise<string> {
  for (const key of keys) {
    const value = String(env[key] || "").trim();
    if (value) return value;
  }
  for (const secret of secrets) {
    const value = String((await getSecret(secret)) || "").trim();
    if (value) return value;
  }
  return "";
}

/** Targets plus the models that have no endpoint or no token at all (named, never printed). */
export async function resolveTargets(env: Record<string, string | undefined> = process.env): Promise<{ targets: WatchTarget[]; noToken: WatchedModel[] }> {
  const resolved: Record<string, string> = {};
  for (const [key, secret] of Object.entries(URL_SECRETS)) {
    const value = String(env[key] || "").trim();
    if (value) resolved[key] = value;
    else {
      const stored = String((await getSecret(secret)) || "").trim();
      if (stored) resolved[key] = stored;
    }
  }
  const targets = modelTargets({ ...env, ...resolved });
  const noToken: WatchedModel[] = [];
  for (const model of MODELS) {
    if (!targets.some((t) => t.model === model)) continue;
    if (!(await firstValue(env, TOKEN_KEYS[model], TOKEN_SECRETS[model]))) noToken.push(model);
  }
  return { targets, noToken };
}

async function tokenFor(model: WatchedModel, env: Record<string, string | undefined>): Promise<string> {
  return firstValue(env, TOKEN_KEYS[model], TOKEN_SECRETS[model]);
}

async function probe(target: WatchTarget, token: string, fetchFn: typeof fetch): Promise<ProbeResult> {
  if (!token) return { ...target, status: "no_token", ok: false };
  try {
    const res = await fetchFn(target.url + "/", {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      signal: AbortSignal.timeout(20_000),
    });
    return { ...target, status: String(res.status), ok: res.status >= 200 && res.status < 400 };
  } catch (error) {
    const name = String((error as { name?: string })?.name || "error");
    return { ...target, status: name === "TimeoutError" ? "timeout" : name, ok: false };
  }
}

/** One model is "ok" when any of its endpoints answers; "unconfigured" when none is set. */
export function modelStates(targets: WatchTarget[], results: ProbeResult[]): WatchStates {
  const states = {} as WatchStates;
  for (const model of MODELS) {
    if (!targets.some((t) => t.model === model)) { states[model] = "unconfigured"; continue; }
    states[model] = results.some((r) => r.model === model && r.ok) ? "ok" : "down";
  }
  return states;
}

/** What to tell the owner, or null when there is nothing new. Pure: no clock, no network. */
export function watchMessage(previous: WatchStates | null, next: WatchStates): string | null {
  const down = MODELS.filter((m) => next[m] === "down");
  const back = MODELS.filter((m) => next[m] === "ok" && previous?.[m] === "down");
  const newlyDown = previous ? down.filter((m) => previous[m] !== "down") : down;
  if (!newlyDown.length) {
    if (!back.length) return null;
    return `✅ رجع للعمل: ${back.map((m) => MODEL_LABEL[m]).join(" و")}.`;
  }
  const lines = [
    `⚠️ لا يرد الآن: ${newlyDown.map((m) => MODEL_LABEL[m]).join(" و")}.`,
    back.length ? `عاد: ${back.map((m) => MODEL_LABEL[m]).join(" و")}.` : "",
    "السبب الغالب: استوديو Lightning نائم (جلسة CPU المجانية تنتهي كل 4 ساعات).",
    "افتح الاستوديو من lightning.ai واضغط Start، ثم في طرفيته:",
    "bash hosting/lightning-one-studio/publish_both.sh",
    "إن كان شام برو وحده: bash hosting/sham-pro-lightning/prepare_assets.sh ثم أعد الأمر أعلاه.",
    back.length ? "" : "سأفحص كل ساعة وأخبرك عند أي تغيير.",
  ];
  return lines.filter(Boolean).join("\n");
}

let lastStates: WatchStates | null = null;
let lastReport: WatchReport | null = null;

export function lastWatchReport(): WatchReport | null {
  return lastReport;
}

/** Probe everything once; send the owner at most one Telegram notice per state change. Never throws. */
export async function runModelWatch(
  fetchFn: typeof fetch = fetch,
  env: Record<string, string | undefined> = process.env,
  notice: (text: string) => Promise<unknown> = async (text) => {
    const { shamAdminNotice } = await import("@/lib/shamAdminNotice");
    return shamAdminNotice(text);
  },
): Promise<WatchReport> {
  const { targets, noToken } = await resolveTargets(env);
  const results: ProbeResult[] = [];
  for (const target of targets) {
    results.push(await probe(target, await tokenFor(target.model, env), fetchFn));
  }
  const states = modelStates(targets, results);
  const report: WatchReport = { at: new Date().toISOString(), states, results, noToken };
  lastReport = report;

  const summary = MODELS.map((m) => `${m}=${states[m]}${noToken.includes(m) ? "(no_token)" : ""}`).join(" ");
  console.log("[model-watch]", summary);

  const message = watchMessage(lastStates, states);
  lastStates = states;
  if (message) await notice(message).catch(() => undefined);
  return report;
}

export const WATCH_MS = 60 * 60_000;

/** Hourly tick on the always-on host. MODEL_WATCH=0 turns it off; MODEL_WATCH_MS overrides the period. */
export function startModelWatch(): void {
  const off = (process.env.MODEL_WATCH || "").trim();
  if (off === "0" || off.toLowerCase() === "false") return;
  const period = Number(process.env.MODEL_WATCH_MS) > 0 ? Number(process.env.MODEL_WATCH_MS) : WATCH_MS;
  const tick = () => { void runModelWatch().catch(() => undefined); };
  const first = setTimeout(tick, 5 * 60_000);
  first.unref?.();
  const timer = setInterval(tick, period);
  timer.unref?.();
}
