/**
 * «سوق المدينة» (2026-12-25): public city pages built from the jobs & store bot's own data, so a search for "وظائف في حلب" or
 * "كهربائي في حمص" lands on our site and every contact goes through the bot (no phone numbers or handles on the web).
 * - Products: escrow listings of sellers whose profile is in the city (the same listings /shop already shows).
 * - Jobs: open vacancies posted for the city.
 * - Professionals and craftsmen: «مهني» profiles in the city, first name and trade only; remote freelancers are listed separately.
 * Nothing here writes or moves money.
 */
import { prisma } from "@/lib/prisma";
import { REMOTE_CATEGORIES, isRemoteCategory } from "@/lib/jobs/core";
import { ensureShopTables } from "@/lib/jobs/shop";
import { STORE_BOT_USERNAME } from "@/config/navigation";
import { botLink, itemStart } from "@/lib/jobs/shopRules";
import { cityTerms, type SyriaCity } from "@/lib/local/syriaCities";

export const storeBot = (start: string) => botLink(STORE_BOT_USERNAME, start);
export const firstName = (n: string) => String(n || "").trim().split(/\s+/)[0]?.slice(0, 20) || "مهني";
const short = (s: string | null | undefined, n: number) => { const t = String(s || "").replace(/\s+/g, " ").trim(); return t.length > n ? t.slice(0, n - 1) + "…" : t; };
/** Strips phone numbers, links and @handles from free text shown on a public page. */
export const publicText = (s: string | null | undefined, n = 160) => short(String(s || "").replace(/https?:\/\/\S+|www\.\S+|@\w+|\+?\d[\d\s\-()]{6,}\d/g, " "), n);

const cityWhere = (c: SyriaCity) => ({ OR: cityTerms(c).flatMap((t) => [{ city: { contains: t, mode: "insensitive" as const } }, { governorate: { contains: t, mode: "insensitive" as const } }]) });

export type CityProduct = { id: string; title: string; price: number; shop: string | null; link: string };
export type CityJob = { id: string; title: string; place: string; workers: number; description: string; at: string };
export type CityPro = { name: string; category: string; place: string; description: string; remote: boolean };

export async function cityMarket(c: SyriaCity) {
  await ensureShopTables().catch(() => null);
  const profiles = await prisma.jobsProfile.findMany({
    where: { ...cityWhere(c), isPaused: false, user: { isBanned: false } },
    select: { userId: true, name: true, roleType: true, city: true, governorate: true, professionalCategory: true, professionalDescription: true },
    take: 500,
  }).catch(() => []);
  const sellers = profiles.filter((p) => p.roleType === "TRADER" || p.roleType === "EMPLOYER" || p.roleType === "PROFESSIONAL").map((p) => p.userId);
  const [listings, jobs, shops] = await Promise.all([
    sellers.length
      ? prisma.storeListing.findMany({ where: { sellerId: { in: sellers }, status: "ACTIVE", paymentMethod: "ESCROW" }, orderBy: { created_at: "desc" }, take: 24 }).catch(() => [])
      : Promise.resolve([]),
    prisma.jobPosting.findMany({ where: { ...cityWhere(c), status: "OPEN", poster: { isBanned: false } }, orderBy: { created_at: "desc" }, take: 24 }).catch(() => []),
    sellers.length ? prisma.$queryRaw<{ seller_id: string; slug: string }[]>`SELECT seller_id, slug FROM jobs_shops WHERE seller_id = ANY(${sellers})`.catch(() => []) : Promise.resolve([]),
  ]);
  const slugOf = new Map(shops.map((s) => [s.seller_id, s.slug]));
  const products: CityProduct[] = listings.map((l) => ({
    id: l.id, title: publicText(l.title, 70), price: l.price, shop: slugOf.get(l.sellerId) || null, link: storeBot(itemStart(l.id)),
  }));
  const jobRows: CityJob[] = jobs.map((j) => ({
    id: j.id, title: publicText(j.title, 70), place: short([j.city, j.governorate].filter(Boolean).join("، "), 50), workers: j.workersCount,
    description: publicText(j.description, 140), at: j.created_at.toISOString(),
  }));
  const pros: CityPro[] = profiles
    .filter((p) => p.roleType === "PROFESSIONAL" && p.professionalCategory)
    .map((p) => ({ name: firstName(p.name), category: short(p.professionalCategory, 40), place: short(p.city, 30), description: publicText(p.professionalDescription, 110), remote: isRemoteCategory(p.professionalCategory) }));
  return { products, jobs: jobRows, pros };
}

/** Remote freelancers from every area (design, programming, translation…), newest first. */
export async function remotePros(take = 30): Promise<CityPro[]> {
  const rows = await prisma.jobsProfile.findMany({
    where: { roleType: "PROFESSIONAL", isPaused: false, user: { isBanned: false }, OR: REMOTE_CATEGORIES.map((r) => ({ professionalCategory: { contains: r, mode: "insensitive" as const } })) },
    orderBy: { updated_at: "desc" }, take,
    select: { name: true, city: true, country: true, professionalCategory: true, professionalDescription: true },
  }).catch(() => []);
  return rows.map((p) => ({ name: firstName(p.name), category: short(p.professionalCategory, 40), place: short([p.city, p.country].filter(Boolean).join("، "), 40), description: publicText(p.professionalDescription, 110), remote: true }));
}

/** Counts per city for the index pages. */
export async function cityCounts(cities: SyriaCity[]): Promise<Record<string, { jobs: number; pros: number }>> {
  const out: Record<string, { jobs: number; pros: number }> = {};
  await Promise.all(cities.map(async (c) => {
    const [jobs, pros] = await Promise.all([
      prisma.jobPosting.count({ where: { ...cityWhere(c), status: "OPEN" } }).catch(() => 0),
      prisma.jobsProfile.count({ where: { ...cityWhere(c), roleType: "PROFESSIONAL", isPaused: false } }).catch(() => 0),
    ]);
    out[c.slug] = { jobs, pros };
  }));
  return out;
}
