/**
 * The channel exchange's honest showcase: the owner's real public channels with their public numbers (the same free audit the
 * exchange already runs, cached 6 h per channel in channel_audits), clearly labelled as a directory of Sham AI's own channels —
 * never as "for sale" — plus labelled educational examples. Real listings stay exactly as they are.
 */
import { auditByUsername } from "@/lib/channels/exchange";
import { OWNER_CHANNELS, advertiseLinks, educationalItems, type Lang, type ShowItem } from "@/lib/liveContent/showcase";

export type OwnerChannelCard = { username: string; title: string; about: string; subscribers: number | null; medianViews: number | null; url: string; badge: string };

const withTimeout = <T,>(p: Promise<T>, ms: number, fallback: T) => Promise.race([p.catch(() => fallback), new Promise<T>((r) => setTimeout(() => r(fallback), ms))]);

export async function ownerChannelCards(lang: Lang = "ar"): Promise<OwnerChannelCard[]> {
  return Promise.all(OWNER_CHANNELS.map(async (c) => {
    const a = await withTimeout(auditByUsername(c.username), 3500, null as Awaited<ReturnType<typeof auditByUsername>> | null);
    const rep = a && a.ok ? a.report : null;
    // Only real numbers; a zero or missing number is hidden by the Mini App, never padded.
    return {
      username: c.username, title: rep?.title || "@" + c.username, about: lang === "en" ? c.en : c.ar,
      subscribers: rep?.subscribers || null, medianViews: rep?.medianViews || null, url: "https://t.me/" + c.username,
      badge: lang === "en" ? "Sham AI's own channel" : "قناة من مشاريع شام AI",
    };
  }));
}

export async function exchangeShowcase(lang: Lang = "ar"): Promise<{ channels: OwnerChannelCard[]; educational: ShowItem[]; advertise: ReturnType<typeof advertiseLinks> }> {
  return { channels: await ownerChannelCards(lang), educational: educationalItems("channels", lang), advertise: advertiseLinks(lang) };
}
