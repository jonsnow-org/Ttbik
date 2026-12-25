/**
 * «ترتيب قنوات تيليجرام العربية» (2026-12-25): a public, weekly-fresh ranking of every public channel anyone has audited on the
 * site (channel_audits), by the views a post really gets, with a topic guessed from the title and description. ☑️ verified channels
 * (paid badge, ownership proven in the exchange) are marked, and a listed channel links straight to "advertise in it". Each audit
 * adds a channel, so the directory grows as owners and advertisers use the free audit. Read only: no money and no new table.
 */
import { prisma } from "@/lib/prisma";
import { ensureChannelTables } from "@/lib/channels/exchange";
import type { AuditReport, Grade } from "@/lib/channels/auditRules";

export const TOPICS = [
  { id: "news", label: "📰 أخبار", re: /اخبار|أخبار|خبر|عاجل|نيوز|news|breaking/i },
  { id: "tech", label: "💻 تقنية", re: /تقني|برمج|تكنولوج|ذكاء اصطناعي|tech|ai\b|android|iphone|كمبيوتر|تطبيقات/i },
  { id: "money", label: "💰 ربح ومال", re: /ربح|اسهم|أسهم|تداول|عملات|كريبتو|crypto|بيتكوين|فوركس|forex|استثمار|money|earn/i },
  { id: "religion", label: "🕌 ديني", re: /قرآن|القران|حديث|دعاء|اسلام|إسلام|اذكار|أذكار|سنة|islam|quran/i },
  { id: "education", label: "📚 تعليم", re: /تعليم|دروس|دورة|كورس|لغة|انجليزي|إنجليزي|منح|جامعة|study|course|learn/i },
  { id: "sports", label: "⚽ رياضة", re: /رياض|كرة|مباريات|مباراة|دوري|sport|football|goal/i },
  { id: "jobs", label: "💼 وظائف", re: /وظائف|وظيفة|فرص عمل|توظيف|jobs|hiring|عمل حر|فريلانس/i },
  { id: "fun", label: "😂 ترفيه", re: /نكت|ضحك|مضحك|ترفيه|افلام|أفلام|مسلسل|اغاني|أغاني|ميمز|memes|fun/i },
  { id: "literature", label: "✍️ أدب وخواطر", re: /شعر|خواطر|اقتباس|رواية|روايات|كتب|ادب|أدب|حكم|quotes|book/i },
] as const;
export type TopicId = (typeof TOPICS)[number]["id"];

export function topicOf(title: string, description: string): TopicId | "other" {
  const t = `${title} ${description}`;
  for (const x of TOPICS) if (x.re.test(t)) return x.id;
  return "other";
}

export type DirectoryRow = {
  username: string; title: string; topic: TopicId | "other"; subscribers: number | null; medianViews: number; reachPct: number | null; grade: Grade;
  verified: boolean; listed: boolean; auditedAt: string;
};

/** Channels audited in the last 30 days, best real reach first; suspicious ones are left out of the ranking. */
export async function channelDirectory(limit = 300): Promise<DirectoryRow[]> {
  await ensureChannelTables();
  const rows = await prisma.$queryRaw<{ username: string; report: any; at: Date; status: string | null; verified_until: Date | null }[]>`
    SELECT a.username, a.report, a.at, l.status, l.verified_until FROM channel_audits a LEFT JOIN channel_listings l ON lower(l.username) = a.username
    WHERE a.at > now() - interval '30 days' ORDER BY a.at DESC LIMIT 2000`;
  const now = new Date();
  const out: DirectoryRow[] = [];
  for (const r of rows) {
    const rep = r.report?.report as AuditReport | undefined;
    if (!rep || rep.grade === "suspicious" || !rep.medianViews) continue;
    out.push({
      username: rep.username || r.username, title: String(rep.title || r.username).slice(0, 80), topic: topicOf(String(rep.title || ""), String(r.report?.description || "")),
      subscribers: rep.subscribers ?? null, medianViews: rep.medianViews, reachPct: rep.reachPct ?? null, grade: rep.grade,
      verified: !!(r.verified_until && r.verified_until > now), listed: r.status === "LISTED", auditedAt: r.at.toISOString(),
    });
  }
  // Verified channels first among equals: sort by views, then a small lift for ☑️.
  out.sort((a, b) => b.medianViews * (b.verified ? 1.15 : 1) - a.medianViews * (a.verified ? 1.15 : 1));
  return out.slice(0, limit);
}

/** The card a channel owner can show (views, reach, grade, ☑️), from the cached audit only: never fetches t.me. */
export async function cachedAudit(username: string): Promise<{ report: AuditReport; verified: boolean } | null> {
  await ensureChannelTables();
  const key = username.toLowerCase();
  const rows = await prisma.$queryRaw<{ report: any; verified_until: Date | null }[]>`
    SELECT a.report, l.verified_until FROM channel_audits a LEFT JOIN channel_listings l ON lower(l.username) = a.username WHERE a.username = ${key} LIMIT 1`;
  const rep = rows[0]?.report?.report as AuditReport | undefined;
  if (!rep) return null;
  return { report: rep, verified: !!(rows[0].verified_until && rows[0].verified_until > new Date()) };
}
