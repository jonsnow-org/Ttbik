/**
 * The supervisor finds the owner's projects by itself (owner 2026-12-29: «فهم المشرف لمشاريعك وحده … خطوة ضرورية»): the platform's active bots that belong to the owner,
 * each with the name and the description it ALREADY shows publicly on Telegram. Nothing is invented: a bot without a public description is left out.
 * Only the kinds listed here are ever added (never Athar, ads, medical, marriage, coins). A link once added is remembered, so one the owner removes does not come back.
 */
import type { Project, Store } from "@/lib/promoSupervisor";

export const PROMOTABLE_TEMPLATES = new Set(["FADAA_BOT", "STREAK_BOT", "JOBS_BOT", "CONFESSION_BOT", "NAME_COMPAT_BOT", "STORE", "CHANNEL_PUBLISH_BOT", "HUB_APP_BOT", "NOVA_BOT"]);
const EVERY_MS = 24 * 3600_000;

export type OwnedBot = { template: string; ownerId: string; token: string };
export type PublicFace = { username: string; name: string; description: string };
export type DiscoverDeps = { bots?: () => Promise<OwnedBot[]>; face?: (token: string) => Promise<PublicFace | null>; isOwner?: (id: string) => boolean | Promise<boolean> };

const liveBots = async (): Promise<OwnedBot[]> => (await import("@/lib/prisma")).prisma.bot.findMany({ where: { isActive: true }, select: { template: true, ownerId: true, token: true } });

async function liveFace(token: string): Promise<PublicFace | null> {
  const { Api } = await import("grammy");
  const api = new Api(token);
  const me = await api.getMe();
  const short = (await api.getMyShortDescription().catch(() => null))?.short_description || "";
  const long = short.trim() ? "" : (await api.getMyDescription().catch(() => null))?.description || "";
  return me.username ? { username: me.username, name: me.first_name || me.username, description: (short || long).trim() } : null;
}

/** The assistant bot's public profile still carried the retired name (owner: Nova is deleted, remove what is left of it). Only that name is changed, the rest of the owner's text stays. */
export const withoutNova = (text: string): string => text.replace(/nova\s*ai/gi, "SHAM AI").replace(/nova/gi, "SHAM").replace(/نوفا/g, "شام");

export type ProfileApi = {
  getMyShortDescription(): Promise<{ short_description: string }>;
  getMyDescription(): Promise<{ description: string }>;
  setMyShortDescription(text: string): Promise<unknown>;
  setMyDescription(text: string): Promise<unknown>;
};

export async function renameRetired(api: ProfileApi): Promise<boolean> {
  const short = (await api.getMyShortDescription()).short_description || "";
  const long = (await api.getMyDescription()).description || "";
  let changed = false;
  if (withoutNova(short) !== short) { await api.setMyShortDescription(withoutNova(short).slice(0, 120)); changed = true; }
  if (withoutNova(long) !== long) { await api.setMyDescription(withoutNova(long).slice(0, 512)); changed = true; }
  return changed;
}

export async function discoverOwnBots(store: Store, now: Date = new Date(), deps: DiscoverDeps = {}): Promise<Project[]> {
  if (now.getTime() - (Number(await store.getState("discovered_at")) || 0) < EVERY_MS) return [];
  await store.setState("discovered_at", String(now.getTime()));
  const { normLink } = await import("@/lib/promoSupervisor");
  const { NEVER_PROMOTE } = await import("@/lib/shamPromoTool");
  const isOwner = deps.isOwner || (async (id: string) => (await import("@/lib/platformOwner")).isPlatformOwner(id));
  const seen = new Set<string>(String((await store.getState("discovered_links")) || "").split("\n").filter(Boolean));
  const known = new Set((await store.projects()).map((p) => normLink(p.link)));
  const added: Project[] = [];
  for (const b of await (deps.bots || liveBots)()) {
    if (!PROMOTABLE_TEMPLATES.has(b.template) || !(await isOwner(b.ownerId))) continue;
    if (b.template === "NOVA_BOT" && !deps.face) await import("grammy").then(({ Api }) => renameRetired(new Api(b.token))).catch(() => false);
    const face = await (deps.face || liveFace)(b.token).catch(() => null);
    if (!face?.description) continue;
    const link = normLink(`https://t.me/${face.username}`);
    if (!link || known.has(link) || seen.has(link)) continue;
    if ([face.name, link, face.description].some((s) => NEVER_PROMOTE.test(s))) continue;
    added.push(await store.addProject({ title: face.name.slice(0, 80), link, pitch: face.description.slice(0, 300), enabled: true }));
    seen.add(link);
  }
  if (added.length) await store.setState("discovered_links", [...seen].join("\n"));
  return added;
}
