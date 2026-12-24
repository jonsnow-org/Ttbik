/**
 * The newest videos of our general-content YouTube channel (promo/content, workflow content-engine.yml), read from the public
 * feed.json of the `content-state` release. The promo supervisor puts them at the head of its portfolio: the owner requires every
 * promo supervisor to share each new channel video (2026-12-24). Read-only, cached 10 minutes, never throws (an empty list on failure).
 */
import type { Project } from "@/lib/promoSupervisor";

export const CHANNEL_FEED_URL = "https://github.com/jonsnow-org/Ttbik/releases/download/content-state/feed.json";
/** Videos newer than this are "fresh" and must be shared; older ones stay in the portfolio as ordinary items. */
export const FRESH_HOURS = 72;
const ID_BASE = -500;

export type ChannelVideo = { tag: string; date: string; title: string; category?: string; youtube: string; video?: string; cover?: string; post?: string };

let cache: { at: number; rows: ChannelVideo[] } | null = null;

export async function channelVideos(now = Date.now(), fetcher: typeof fetch = fetch): Promise<ChannelVideo[]> {
  if (cache && now - cache.at < 10 * 60_000) return cache.rows;
  try {
    const r = await fetcher(CHANNEL_FEED_URL, { signal: AbortSignal.timeout(8000) });
    if (!r.ok) return cache?.rows || [];
    const j = (await r.json()) as { videos?: ChannelVideo[] };
    const rows = (Array.isArray(j.videos) ? j.videos : [])
      .filter((v) => v && typeof v.title === "string" && /^https:\/\/(www\.)?youtube\.com\/shorts\/[\w-]{6,20}$/.test(String(v.youtube || "")))
      .slice(0, 12);
    cache = { at: now, rows };
    return rows;
  } catch {
    return cache?.rows || [];
  }
}

export const isFresh = (v: ChannelVideo, now = Date.now()) => now - Date.parse(v.date) < FRESH_HOURS * 3600_000;

/** Channel videos as portfolio projects (stable negative ids by tag), fresh ones marked so the strategist puts them first. */
export function videoProjects(rows: ChannelVideo[], now = Date.now()): Project[] {
  return rows.map((v) => {
    const n = Number(String(v.tag).replace(/\D/g, "").slice(-8)) || 0;
    const fresh = isFresh(v, now);
    return {
      id: ID_BASE - (n % 1_000_000),
      title: `🎬 ${fresh ? "فيديو جديد: " : ""}${v.title}`.slice(0, 80),
      link: v.youtube,
      pitch: `${fresh ? "[FRESH] " : ""}فيديو قصير مفيد من قناتنا على يوتيوب${v.category ? ` (${v.category})` : ""}. يناسب أي مجموعة عامة: معلومة صحيحة في أقل من دقيقة، وندعو الناس للاشتراك في القناة.`,
      enabled: true,
    };
  });
}

export async function channelVideoProjects(now = Date.now()): Promise<Project[]> {
  return videoProjects(await channelVideos(now), now);
}

/** The rule the strategist reads (kept in one place so docs and code say the same thing). */
export const VIDEO_RULE =
  "Items whose title starts with 🎬 are videos of our own YouTube channel. The owner requires every new video to be shared: when an item marked [FRESH] has not been posted in this group yet and links are allowed here, choose it before any other project (unless the group's rules forbid videos or links), and write a short post that invites people to watch and subscribe.";
