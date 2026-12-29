/**
 * Promotion strategist: the MODEL decides what to promote where, as a promotion engineer would, instead of a rotation over a list the owner typed in.
 *
 * It is given the whole portfolio (the projects the owner registered plus every free tool of the site), the group's own profile (title, description, type) and what was
 * already posted there, and answers with ONE project (or nothing at all when no project fits that audience) and the post for it. Everything that protects the group and the
 * owner stays in code and is applied to the model's answer afterwards (promoSupervisor.ts): the link must be the chosen project's own, no other link or mention, caps, cadence,
 * quiet hours, no repeat of a project in a group within the dedup window, links only where the group allows them, no earnings promises.
 * A good skip is better than a bad post: when the model sees no fit it says so and the group is looked at again later.
 */
import { FREE_TOOLS } from "@/lib/freeTools";
import { publicSiteUrl } from "@/lib/siteUrl";
import { familyBrief, mergePortfolio } from "@/lib/promoKnowledge";
import type { Compose, Project, PromoLog, Target } from "@/lib/promoSupervisor";
import { VIDEO_RULE } from "@/lib/channelVideos";

export type Plan = { projectId: number | null; text: string; reason: string };
export type Strategist = (ctx: { portfolio: Project[]; target: Target; recent: PromoLog[]; performance?: string }) => Promise<Plan | null>;

/** Click results of earlier tracked posts (promo_clicks), one short line per project for the strategist: what really brought people, overall and in this group. */
export function performanceSummary(rows: { projectId: number; chatId: string; clicks: number }[], chatId: string, portfolio: Project[]): string {
  const title = new Map(portfolio.map((p) => [p.id, p.title]));
  const agg = new Map<number, { posts: number; clicks: number; here: number }>();
  for (const r of rows) {
    if (!title.has(r.projectId)) continue;
    const a = agg.get(r.projectId) || { posts: 0, clicks: 0, here: 0 };
    a.posts += 1; a.clicks += r.clicks; if (r.chatId === chatId) a.here += r.clicks;
    agg.set(r.projectId, a);
  }
  return [...agg.entries()].sort((x, y) => y[1].clicks / y[1].posts - x[1].clicks / x[1].posts).slice(0, 12)
    .map(([id, a]) => id + " | " + title.get(id) + " | " + a.posts + " posts, " + a.clicks + " clicks, " + a.here + " in this group").join("\n");
}

/** The site's free tools as projects of the portfolio (negative ids: stable by position in the tools list, never clashing with the owner's registered ids). */
/** Registered projects plus the catalog and the free tools, de-duplicated. */
export const fullPortfolio = (owner: Project[]): Project[] => mergePortfolio(owner);

export function toolProjects(): Project[] {
  const base = publicSiteUrl().replace(/\/$/, "");
  return FREE_TOOLS.map((t, i) => ({ id: -(i + 1), title: String(t.title).replace(/\s+/g, " ").trim().slice(0, 80), link: `${base}${t.href}`, pitch: String(t.desc || "").slice(0, 300), enabled: true }));
}

export function strategistPrompt(portfolio: Project[], t: Target, recent: PromoLog[], instructions = "", performance = ""): { system: string; user: string } {
  const system = [
    "You are the promotion engineer of our family of free projects (free tools, Telegram bots and their Mini Apps, and offers for advertisers). You have read the briefing of our work. You choose, for ONE destination, the single project whose audience really matches it, or none.",
    "If no project fits this group's topic and people, answer project_id null: skipping is better than a post that does not belong there.",
    VIDEO_RULE,
    "Write the post yourself: 3-5 short lines, in the group's language (Arabic unless the group is clearly in another language), friendly and honest, no exaggeration, no promises of profit or returns, at most 2 hashtags and 3 emojis, never copy an earlier post, and speak to what this group cares about. Include ONLY the chosen project's own link and no @mentions.",
    instructions.trim() ? "Follow the owner's instructions below for tone, content and limits. Do not violate them." : "",
    'Answer with JSON only: {"project_id": <number or null>, "reason": "<one short line>", "text": "<the post, empty when project_id is null>"}',
  ].filter(Boolean).join("\n");
  const list = portfolio.map((p) => `${p.id} | ${p.title} | ${p.pitch || "-"} | ${p.link}`).join("\n");
  const prior = recent.filter((l) => l.status === "sent").slice(0, 6).map((l) => `- (${l.at.slice(0, 10)}) ${l.text.replace(/\s+/g, " ").slice(0, 160)}`).join("\n") || "(nothing posted here yet)";
  const user = [
    `Group: ${t.title || "(untitled)"}${t.username ? ` @${t.username}` : ""} · type ${t.type || "?"}`,
    `Group description: ${(t as Target & { about?: string }).about || "(none)"}`,
    `Already posted in this group:\n${prior}`,
    `Who we are and what we ship:\n${familyBrief()}`,
    `Portfolio (id | title | what it is | link):\n${list}`,
    performance.trim() ? "Results of earlier tracked posts (id | title | posts, clicks). Prefer what really brings people when it fits this group; never force a weak fit.\n" + performance.trim() : "",
    instructions.trim() ? `Owner's instructions:\n${instructions.trim()}` : "",
  ].filter(Boolean).join("\n\n");
  return { system, user };
}

/** Lenient parse: the first JSON object in the answer. null = unreadable (the caller falls back to the plain rotation). */
export function parsePlan(raw: string | null | undefined): Plan | null {
  const s = String(raw || "");
  const m = s.match(/\{[\s\S]*\}/);
  if (!m) return null;
  try {
    const o = JSON.parse(m[0]) as { project_id?: unknown; text?: unknown; reason?: unknown };
    const id = o.project_id === null || o.project_id === undefined || o.project_id === "" ? null : Number(o.project_id);
    if (id !== null && !Number.isFinite(id)) return null;
    return { projectId: id, text: String(o.text || "").trim(), reason: String(o.reason || "").replace(/\s+/g, " ").slice(0, 160) };
  } catch { return null; }
}

/** Production strategist: our own Nova Studio (no external API). null = it did not answer in time. */
export function novaStrategistFor(instructions = ""): Strategist {
  return async ({ portfolio, target, recent, performance }) => {
    const { coderChat } = await import("@/lib/openCoderStudio");
    const { system, user } = strategistPrompt(portfolio, target, recent, instructions, performance);
    const o = await coderChat([{ role: "system", content: system }, { role: "user", content: user }] as never, { tools: [], maxTokens: 420, think: false, temperature: 0.7, waitS: 20, timeoutMs: 45000, model: "coder", tag: "promo-strategy" }).catch(() => null);
    const reply = (o as { reply?: { type?: string; text?: string } } | null)?.reply;
    return reply?.type === "done" ? parsePlan(String(reply.text || "")) : null;
  };
}
export const novaStrategist: Strategist = novaStrategistFor("");

/** Sham Pro writes the post itself (its own Studio, never Nova). null = it did not answer. */
/** Sham Pro's body runs on a CPU host at a few tokens a second: a 250-token post needs ~1-2 minutes (the tick route allows 300 s). 35 s / 45 s timed out every time, so every post fell back to a template (live log 2026-12-23). */
export const SHAM_STRATEGIST_MS = 120000;
export const SHAM_COMPOSE_MS = 160000;       // measured 2026-12-29: 260 tokens did not finish in 80 s, so every post was a template. Strategist + this stay under the 300 s route.
export const SHAM_COMPOSE_TOKENS = 150;       // a 3-5 line post
export function shamComposeFor(instructions = ""): Compose {
  return async (p, t) => {
    const S = await import("@/lib/shamStudio");
    const system = [
      "اكتب منشوراً ترويجياً واحداً قصيراً في تيليجرام بالعربية (3 إلى 5 أسطر). ودّي وصادق، بلا مبالغة وبلا وعود ربح، وهاشتاغ واحد أو اثنان على الأكثر، و3 رموز تعبيرية على الأكثر. ضع الرابط المعطى مرة واحدة فقط ولا تضع أي رابط أو ذكر آخر. أخرج المنشور فقط.",
      instructions.trim() ? "التزم بتعليمات المالك أدناه في النبرة والمحتوى والحدود، ولا تخالفها." : "",
    ].filter(Boolean).join("\n");
    const user = `المشروع: ${p.title}\nماذا يقدّم: ${p.pitch || "-"}\nالرابط: ${p.link}\nالمجموعة: ${t.title || "مجموعة عامة"}${instructions.trim() ? `\nتعليمات المالك:\n${instructions.trim()}` : ""}\nاكتب صياغة جديدة.`;
    const r = await S.shamVariant.run("v2", () => S.shamGenerateChat([{ role: "user", content: `${system}\n\n${user}` }], SHAM_COMPOSE_TOKENS, SHAM_COMPOSE_MS, { bypassContentHeuristics: false, direct: true })).catch((err) => { console.warn("[promoStrategy] sham call failed:", err instanceof Error ? err.message : String(err)); return null; });
    const text = r && r.type === "text" ? String(r.text || "").trim() : "";
    return text || null;
  };
}
export const shamCompose: Compose = shamComposeFor("");

/** Sham Pro's own strategist (its Studio only, never Nova). */
export function shamStrategistFor(instructions = ""): Strategist {
  return async ({ portfolio, target, recent, performance }) => {
    const S = await import("@/lib/shamStudio");
    const { system, user } = strategistPrompt(portfolio, target, recent, instructions, performance);
    const r = await S.shamVariant.run("v2", () => S.shamGenerateChat([{ role: "user", content: `${system}\n\n${user}` }], 320, SHAM_STRATEGIST_MS, { bypassContentHeuristics: false, direct: true })).catch((err) => { console.warn("[promoStrategy] sham call failed:", err instanceof Error ? err.message : String(err)); return null; });
    const text = r && r.type === "text" ? String(r.text || "") : "";
    return text ? parsePlan(text) : null;
  };
}
export const shamStrategist: Strategist = shamStrategistFor("");
