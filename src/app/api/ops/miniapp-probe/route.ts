// Live check of every Mini App screen for Sham Pro (owner item 5, 2026-12-10). READ-ONLY (GET): each op the Mini App calls to draw a screen is
// run once on THIS server, through the same appOp the app uses, as the platform owner with the model Sham Pro (sham_v2). The answer is the op,
// ok/error, seconds, the top-level keys, and whether the answer still names Nova or ModelScope, so a broken screen is read from numbers.
// No write op is called (no send, no create, no switch); nothing of the answers' contents is returned except short shapes. Auth: CRON_SECRET or the ops key.
import { NextRequest, NextResponse } from "next/server";
import { Bot } from "grammy";
import { prisma } from "@/lib/prisma";
import { hookSecret, safeEqual } from "@/lib/mediaFrontDoor";
import { appOp, AppError } from "@/lib/coderApp";
import { ownerIds } from "@/lib/coderAuth";

export const dynamic = "force-dynamic";
export const maxDuration = 300;

function authed(req: NextRequest): boolean {
  const s = hookSecret();
  const cron = process.env.CRON_SECRET || "";
  return (!!s && safeEqual(req.headers.get("x-ops-key") || "", s)) || (!!cron && safeEqual(req.headers.get("authorization") || "", `Bearer ${cron}`));
}

/** Every screen-drawing op of src/app/coder-app (read-only bodies only). */
const PROBE_OPS: [string, Record<string, unknown>][] = [
  ["me", {}], ["models", {}], ["chats", {}], ["tasks", { limit: 5 }], ["screen_offer", {}], ["schedules", {}], ["sham_memory", {}],
  ["billing", {}], ["connectors", {}], ["repos", {}], ["secret_list", {}], ["mesh_flag", {}], ["ai_supply", {}], ["mesh_devices", {}],
  ["panel", {}], ["promo", {}], ["biz", {}], ["tg_features", {}], ["lessons", {}], ["model_health", {}], ["media_status", {}],
  ["qalam_status", {}], ["qalam_host", {}], ["owner_training", {}], ["status", {}], ["stalls", {}],
  ["desktop", { args: { action: "status" } }], ["sham_coordinate", { action: "status" }],
];

const NOVA = /nova|نوفا|modelscope|ms-?studio/i;

export async function GET(req: NextRequest) {
  if (!authed(req)) return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  const owner = Number(ownerIds()[0] || 0);
  if (!owner) return NextResponse.json({ error: "no owner id configured" }, { status: 503 });
  const id = process.env.CODER_BOT_ID || "";
  let botRow: any = id ? await prisma.bot.findUnique({ where: { id } }).catch(() => null) : null;
  if (!botRow) botRow = await prisma.bot.findFirst({ where: { template: "NOVA_BOT", isActive: true }, orderBy: { created_at: "asc" } as any }).catch(() => null);
  if (!botRow) return NextResponse.json({ error: "bot not configured" }, { status: 503 });
  // each model is checked on its own screens (owner 2026-12-31): `?model=sham|qalam|sham_v2`, Sham Pro when not said
  const asked = req.nextUrl.searchParams.get("model") || "";
  const model = ["sham", "qalam", "sham_v2"].includes(asked) ? asked : "sham_v2";
  const only = (req.nextUrl.searchParams.get("ops") || "").split(",").filter(Boolean);
  const deps = { bot: new Bot(botRow.token), botRow };
  const out: Record<string, unknown>[] = [];
  // Qalam (owner t140u): `?qalam_say=<text>` sends ONE message to Qalam through the op the Mini App's Qalam screen uses (qalam_chat) and reports its words, step and timing. Writes nothing.
  const say = (req.nextUrl.searchParams.get("qalam_say") || "").slice(0, 300);
  const ops: [string, Record<string, unknown>][] = say && model !== "sham" ? [...PROBE_OPS, ["qalam_chat", { text: say }]] : PROBE_OPS;
  if (say && model === "sham") {
    // Sham 1's own words, as a chat gets them (up to five messages split by «|»): the only way to see whether new weights answer better. Writes nothing.
    const { shamChatAuto, shamVariant } = await import("@/lib/shamStudio");
    for (const text of say.split("|").map((t) => t.trim()).filter(Boolean).slice(0, 5)) {
      const t0 = Date.now();
      const r = await shamVariant.run("v1", () => shamChatAuto(text, 60, 60_000)).catch(() => null);
      out.push({ op: "sham_say", ok: Boolean(r), s: Math.round((Date.now() - t0) / 100) / 10, asked: text.slice(0, 80), reply: r ? String((r as { text?: unknown }).text ?? (r as { type?: unknown }).type ?? "").slice(0, 300) : "no answer" });
    }
  }
  // Owner 2027-01-02: «NOVA AI» is a retired project, take it out of the saved promo descriptions. `promo_nova_dry` shows, `promo_nova_drop` writes.
  if (only.includes("promo_nova_dry") || only.includes("promo_nova_drop")) {
    const { sqlStore, dropRetiredName } = await import("@/lib/promoSupervisor");
    for (const m of ["coder", "sham_v2"] as const) {
      const store = sqlStore(undefined, m);
      for (const p of await store.projects().catch(() => [])) {
        const title = dropRetiredName(p.title) || p.title, pitch = dropRetiredName(p.pitch);
        if (title === p.title && pitch === p.pitch) continue;
        if (only.includes("promo_nova_drop")) await store.updateProject(p.id, { ...p, title, pitch });
        out.push({ op: "promo_nova", ok: true, store: m, id: p.id, written: only.includes("promo_nova_drop"), before: `${p.title} | ${p.pitch}`.slice(0, 600), after: `${title} | ${pitch}`.slice(0, 600) });
      }
    }
  }
  if (only.includes("shampro_ready")) {
    // Diagnostic (booleans and host suffixes only, never a value): why is Sham Pro "not ready" for the owner?
    const t0 = Date.now();
    try {
      const E = await import("@/lib/modelEndpoints");
      const H = await import("@/lib/modelHosts");
      const S = await import("@/lib/hostedSecrets");
      await E.refreshEndpoint("shampro");
      const suf = (v: string) => { try { const u = new URL(v.trim().split(",")[0]); return `${u.protocol}//…${u.hostname.split(".").slice(-2).join(".")}${u.pathname}`; } catch { return v ? "unparsable" : ""; } };
      const envUrl = (process.env.SHAM_V2_URL || "").trim();
      const envAiUrl = (process.env.AI_SHAM_V2_LIGHTNING_URL || "").trim();
      const stored = await S.getSecret("AI_SHAM_V2_LIGHTNING_URL").catch(() => "");
      out.push({ op: "shampro_ready", ok: true, s: Math.round((Date.now() - t0) / 100) / 10, diag: {
        registryPhase: await E.endpointPhase("shampro"), registryUrl: suf(E.registryValue("AI_SHAM_V2_LIGHTNING_URL")), registryToken: Boolean(E.registryValue("AI_SHAM_V2_LIGHTNING_TOKEN")),
        envUrl: suf(envUrl), envUrlAllowed: envUrl ? H.modelHostAllowed(envUrl) && envUrl.startsWith("https:") : null,
        envAiUrl: suf(envAiUrl), envToken: Boolean((process.env.SHAM_V2_LIGHTNING_TOKEN || "").trim()), envAiToken: Boolean((process.env.AI_SHAM_V2_LIGHTNING_TOKEN || "").trim()),
        cronSecret: Boolean((process.env.CRON_SECRET || "").trim()), endpointsOff: /^(0|off|false)$/i.test(process.env.MODEL_ENDPOINTS || ""),
        secretCachedUrl: suf(S.secretCached("AI_SHAM_V2_LIGHTNING_URL")), secretCachedToken: Boolean(S.secretCached("AI_SHAM_V2_LIGHTNING_TOKEN").trim()), resolvedUrl: suf(stored),
      } });
    } catch (e) { out.push({ op: "shampro_ready", ok: false, s: 0, error: String((e as Error)?.message || e).slice(0, 200) }); }
  }
  if (only.includes("computer_smoke") && model !== "sham_v2") {
    // Each model's OWN computer and browser, used for real in a throw-away session «probe» (owner 2027-01-01: nothing missing when the agents open). Only short shapes back.
    const session = `probe:${model}`;
    const step = async (name: string, run: () => Promise<unknown>) => {
      const t0 = Date.now();
      try {
        const r = await run();
        const text = typeof r === "string" ? r : JSON.stringify(r) || "";
        out.push({ op: name, ok: !/^\s*error|"ok":false/i.test(text), s: Math.round((Date.now() - t0) / 100) / 10, said: text.replace(/[A-Za-z0-9_-]{32,}/g, "…").slice(0, 500) });
      } catch (e) { out.push({ op: name, ok: false, s: Math.round((Date.now() - t0) / 100) / 10, error: String((e as Error)?.message || e).slice(0, 200) }); }
    };
    const { boxDo, boxRaw } = await import("@/lib/computerBox");
    const { browserDo } = await import("@/lib/browserComputer");
    const { desktopDo } = await import("@/lib/desktopComputer");
    if (model === "qalam") await step("computer_run", () => boxDo(model, session, { action: "run", command: "echo ok; python3 -V; git --version; node -v; ffmpeg -version | head -1" }));
    else await step("computer_env", () => boxRaw(model, session, { action: "env" }));       // Sham 1's computer is inside its host: looked at, not driven, from here
    await step("browser_open", () => browserDo(model, session, { action: "open", url: "https://example.com" } as never));
    await step("desktop_status", () => desktopDo(model, session, { action: "status" } as never));
    // the screen and its windows, really: started, looked at, closed again
    await step("desktop_start", () => desktopDo(model, session, { action: "start" } as never));
    await new Promise((r) => setTimeout(r, 12_000));
    await step("desktop_frame", async () => {
      const r = await desktopDo(model, session, { action: "frame" } as never);
      const { image, frame, jpeg, png, data, ...rest } = r as Record<string, unknown>;     // the picture itself is never returned: only that there is one
      return { ...rest, picture_bytes: String(image || frame || jpeg || png || data || "").length };
    });
    await step("desktop_stop", () => desktopDo(model, session, { action: "stop" } as never));
  }
  for (const [op, body] of ops) {
    if (only.length && !only.includes(op)) continue;
    const t0 = Date.now();
    try {
      const r = await Promise.race([
        appOp({ chatId: owner, tier: "owner" }, op, { ...body, model }, deps as never),
        new Promise((_, rej) => setTimeout(() => rej(new Error("timeout 90s")), 90_000)),
      ]) as Record<string, unknown>;
      const s = JSON.stringify(r) || "";
      const hit = s.match(NOVA);
      out.push({
        op, ok: !(r && (r as any).ok === false), s: Math.round((Date.now() - t0) / 100) / 10, keys: Object.keys(r || {}).slice(0, 14), bytes: s.length,
        ...(hit ? { mentions: s.slice(Math.max(0, (hit.index || 0) - 60), (hit.index || 0) + 60) } : {}),
        ...((r as any)?.ok === false ? { error: String((r as any).error || "").slice(0, 200) } : {}),
        ...(op === "me" ? { model: (r as any)?.settings?.model, features: (r as any)?.features } : {}),
        ...(op === "models" ? { visible: ((r as any)?.owner || (r as any)?.models || []).map((m: any) => `${m.id}${m.selected ? "*" : ""}${m.visible === false ? "(hidden)" : ""}${m.ready === false ? "(not ready)" : ""}`) } : {}),
        ...(op === "qalam_chat" ? { reply: String((r as any)?.reply ?? "").slice(0, 200), step: (r as any)?.step, total_ms: (r as any)?.totalMs, load_ms: (r as any)?.loadMs, new_tokens: (r as any)?.newTokens } : {}),
        ...(op === "qalam_host" ? { host: (r as any)?.host } : {}),
        ...(op === "desktop" ? { phase: (r as any)?.phase, can_start: (r as any)?.can_start } : {}),
        // the owner's three Sham Pro features (owner 2026-12-18 round): counts and switches only, never names, messages or instructions
        ...(op === "promo" ? { on: (r as any)?.on, projects: ((r as any)?.projects || []).length, targets: ((r as any)?.targets || []).length, outlets: ((r as any)?.outlets || []).length,
          connectors: ((r as any)?.connectors || []).length, pendingDrafts: ((r as any)?.drafts || []).length, clicks: ((r as any)?.clicks || []).length,
          lastLog: ((r as any)?.log || [])[0]?.at ?? ((r as any)?.log || [])[0]?.created_at ?? null, logLines: ((r as any)?.log || []).length } : {}),
        ...(op === "biz" ? { available: (r as any)?.available, connections: ((r as any)?.connections || []).map((c: any) => ({ enabled: c.enabled, model: c.model, rights: Array.isArray(c.rights) ? c.rights.length : typeof c.rights === "object" && c.rights ? Object.values(c.rights).filter(Boolean).length : null, activity30d: Array.isArray(c.activity) ? c.activity.length : null })) } : {}),
        ...(op === "mesh_flag" || op === "mesh_devices" ? { on: (r as any)?.on } : {}),
      });
    } catch (e) {
      out.push({ op, ok: false, s: Math.round((Date.now() - t0) / 100) / 10, status: e instanceof AppError ? e.status : 500, error: String((e as Error)?.message || e).slice(0, 200) });
    }
  }
  return NextResponse.json({ at: new Date().toISOString(), commit: (process.env.SOURCE_COMMIT || process.env.VERCEL_GIT_COMMIT_SHA || "").slice(0, 9), results: out }, { headers: { "Cache-Control": "no-store" } });
}
