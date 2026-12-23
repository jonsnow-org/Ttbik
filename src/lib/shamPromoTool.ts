/**
 * The `promo` tool of Sham Pro (owner 2026-12-23): it can see the state of its own promotion supervisor, register the projects it may promote,
 * and post once by itself. The model decides; every post still goes through the supervisor's own guards (switch, enabled group, links
 * confirmed, quiet hours, 2-minute gap, flood backoff, no repeat of the same project in one group within the window).
 * Model-neutral plumbing lives in src/lib/promoSupervisor.ts; this file only exposes it to Sham Pro's agent. Owner-only.
 */
import type { Project, PromoLog, postNow as PostNow } from "@/lib/promoSupervisor";

export const PROMO_TOOL_DESC = "Your own promotion supervisor for the owner's Telegram groups (owner only). action=status: the switch, the projects you may promote, the groups, when each project was last posted, and the last posts. action=sync: register the owner's projects into your list (Athar, the ads/earn bot and the medical bot are never added). action=post: post ONE promotion now to a group you choose (chat_id, optional project_id; without it the least recently shown project is used). Choose by the status: never repeat a project in the same group inside the window, prefer what a group has not seen, and say why.";

/** Titles that are never promoted from here (promo/README.md): Athar, the ads-and-earn bot, the medical bot, dating/marriage, and anything adult. */
export const NEVER_PROMOTE = /(athar|أثر|ads|إعلان|اعلان|أرباح|ارباح|ربح|طبي|medical|تعارف|زواج|dating|marriage|18\+|adult)/i;

const ago = (iso: string, now: number): string => { const h = (now - Date.parse(iso)) / 3600_000; return h < 48 ? `${Math.round(h)}h` : `${Math.round(h / 24)}d`; };

export type PromoToolDeps = { now?: Date; post?: typeof PostNow; source?: () => Promise<Project[]>; store?: import("@/lib/promoSupervisor").Store };

export async function shamPromo(owner: boolean, a: Record<string, unknown>, deps: PromoToolDeps = {}): Promise<string> {
  if (!owner) return "error: promo is the owner's tool";
  const now = deps.now || new Date();
  const S = await import("@/lib/promoSupervisor");
  const { LIMITS, sqlStore, postNow, normLink } = S;
  const store = deps.store || sqlStore(undefined, "sham_v2");
  const action = String(a.action || "status");
  if (action === "status") {
    const [projects, targets, logs] = await Promise.all([store.projects(), store.targets(), store.logs(200)]);
    const sent = logs.filter((l: PromoLog) => l.status === "sent");
    const last = (p: Project) => { const l = sent.find((x) => x.projectId === p.id); return l ? ago(l.at, now.getTime()) : "never"; };
    const on = (await import("@/lib/tgFeatures")).promoShamAudience;
    return JSON.stringify({
      switch: await on().catch(() => "unknown"),
      window_days: LIMITS.dedupDaysSham,
      projects: projects.map((p) => ({ id: p.id, title: p.title, link: p.link, enabled: p.enabled, last_posted: last(p) })),
      groups: targets.map((t) => ({ chat_id: t.chatId, title: t.title, enabled: t.enabled, links_ok: t.allowLinks, cadence_h: t.cadenceH, max_per_day: t.maxPerDay, last_post: t.lastPostAt ? ago(t.lastPostAt, now.getTime()) : "never" })),
      recent: logs.slice(0, 10).map((l) => ({ at: l.at.slice(0, 16), chat_id: l.chatId, project_id: l.projectId, status: l.status, note: String(l.note || "").slice(0, 80) })),
    });
  }
  if (action === "sync") {
    const have = await store.projects();
    const known = new Set(have.map((p) => normLink(p.link)));
    const from = await (deps.source || (() => sqlStore(undefined, "coder").projects()))();
    const added: string[] = [], skipped: string[] = [];
    for (const p of from) {
      if (!p.enabled) continue;
      if (NEVER_PROMOTE.test(p.title) || NEVER_PROMOTE.test(p.link)) { skipped.push(p.title); continue; }
      const link = normLink(p.link);
      if (!link || known.has(link)) continue;
      await store.addProject({ title: p.title, link, pitch: p.pitch || "", enabled: true });
      known.add(link); added.push(p.title);
    }
    return JSON.stringify({ added, skipped_by_rule: skipped, total: (await store.projects()).length });
  }
  if (action === "post") {
    const chatId = String(a.chat_id || "").trim();
    if (!chatId) return "error: chat_id is required (see action=status for the groups)";
    const projectId = a.project_id == null || a.project_id === "" ? undefined : Number(a.project_id);
    if (projectId !== undefined) {
      const p = (await store.projects()).find((x) => x.id === projectId);
      if (!p) return "error: unknown project_id";
      if (NEVER_PROMOTE.test(p.title)) return "error: this project is never promoted from here";
    }
    const r = await (deps.post || postNow)({ model: "sham_v2", chatId, projectId, now });
    return JSON.stringify(r);
  }
  return "error: action must be status, sync or post";
}
