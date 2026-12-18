/**
 * Jobs bot: job posts, store listings and buy requests went live with no check at all. Now every one is moderated automatically
 * the moment it is submitted (owner 2026-12-17): field rules, scam/adult/illegal patterns, link spam, contact details outside the
 * contact field, duplicates and a daily rate limit. A refusal comes back with reasons the member can fix; nothing waits for a person.
 */
import { prisma } from "@/lib/prisma";
import { logDecision } from "@/lib/autoApprove/audit";
import { dupKey, moderateFields, type TextVerdict } from "@/lib/autoApprove/textRules";

export const JOB_POSTS_PER_DAY = 5;
export const LISTINGS_PER_DAY = 15;

export type JobPostingInput = { title?: string | null; keywords?: string | null; governorate?: string | null; city?: string | null; description?: string | null; contactValue?: string | null; workersCount?: number | null };

/** Pure: the text rules for a job post (unit-tested). */
export function moderateJobPosting(d: JobPostingInput): TextVerdict {
  const v = moderateFields([
    { label: "المسمى الوظيفي", value: d.title, required: true, min: 3, max: 120 },
    { label: "الكلمات المفتاحية", value: d.keywords, required: true, max: 200 },
    { label: "المحافظة", value: d.governorate, required: true, max: 60 },
    { label: "المدينة", value: d.city, required: true, max: 60 },
    { label: "الوصف", value: d.description, max: 2000 },
    { label: "وسيلة التواصل", value: d.contactValue, required: true, max: 120, allowContact: true },
  ]);
  const reasons = [...v.reasons];
  if (d.workersCount !== undefined && d.workersCount !== null && (!(Number(d.workersCount) >= 1) || Number(d.workersCount) > 1000)) reasons.push("عدد العمال غير منطقي");
  return { ok: reasons.length === 0, reasons };
}

/** Pure: the text rules for a sell listing / buy request. */
export function moderateListingText(d: { title?: string | null; description?: string | null }): TextVerdict {
  return moderateFields([
    { label: "العنوان", value: d.title, required: true, max: 120 },
    { label: "الوصف", value: d.description, max: 2000 },
  ]);
}

/** Full check for a new job post: rules + duplicate + daily limit. Logs the decision. */
export async function autoCheckJobPosting(userId: string, d: JobPostingInput): Promise<TextVerdict> {
  const v = moderateJobPosting(d);
  const reasons = [...v.reasons];
  if (v.ok) {
    const since = new Date(Date.now() - 24 * 3600_000);
    const [today, open] = await Promise.all([
      prisma.jobPosting.count({ where: { posterId: userId, created_at: { gte: since } } }).catch(() => 0),
      prisma.jobPosting.findMany({ where: { posterId: userId, status: "OPEN" }, select: { title: true, description: true }, take: 100 }).catch(() => [] as { title: string; description: string | null }[]),
    ]);
    if (today >= JOB_POSTS_PER_DAY) reasons.push(`وصلت إلى حد النشر اليومي (${JOB_POSTS_PER_DAY} وظائف في 24 ساعة)، حاول غداً`);
    const key = dupKey(d.title, d.description);
    if (open.some((p) => dupKey(p.title, p.description) === key)) reasons.push("نشرت هذه الوظيفة نفسها من قبل وهي ما زالت مفتوحة");
  }
  const out = { ok: reasons.length === 0, reasons };
  await logDecision({ bot: "jobs", kind: "job_posting", ref: userId, verdict: out.ok ? "approve" : "reject", reasons: out.reasons, meta: { title: String(d.title || "").slice(0, 80) } });
  return out;
}

/** Full check for a sell listing or a buy request (shared by the chat and the Mini App through jobs/core.ts). */
export async function autoCheckListing(kind: "listing" | "wanted", userId: string, d: { title?: string | null; description?: string | null }, editingId?: string | null): Promise<TextVerdict> {
  const v = moderateListingText(d);
  const reasons = [...v.reasons];
  if (v.ok && !editingId) {
    const since = new Date(Date.now() - 24 * 3600_000);
    const key = dupKey(d.title, d.description);
    if (kind === "listing") {
      const [today, mine] = await Promise.all([
        prisma.storeListing.count({ where: { sellerId: userId, created_at: { gte: since } } }).catch(() => 0),
        prisma.storeListing.findMany({ where: { sellerId: userId, status: { in: ["ACTIVE", "PAUSED"] } }, select: { title: true, description: true }, take: 200 }).catch(() => [] as { title: string; description: string | null }[]),
      ]);
      if (today >= LISTINGS_PER_DAY) reasons.push(`وصلت إلى حد النشر اليومي (${LISTINGS_PER_DAY} منتجاً في 24 ساعة)`);
      if (mine.some((p) => dupKey(p.title, p.description) === key)) reasons.push("لديك منتج بنفس العنوان والوصف معروض بالفعل");
    } else {
      const [today, mine] = await Promise.all([
        prisma.storeWantedListing.count({ where: { buyerId: userId, created_at: { gte: since } } }).catch(() => 0),
        prisma.storeWantedListing.findMany({ where: { buyerId: userId, status: { in: ["ACTIVE", "PAUSED"] } }, select: { title: true, description: true }, take: 200 }).catch(() => [] as { title: string; description: string | null }[]),
      ]);
      if (today >= LISTINGS_PER_DAY) reasons.push(`وصلت إلى حد النشر اليومي (${LISTINGS_PER_DAY} طلباً في 24 ساعة)`);
      if (mine.some((p) => dupKey(p.title, p.description) === key)) reasons.push("لديك طلب شراء بنفس العنوان والوصف منشور بالفعل");
    }
  }
  const out = { ok: reasons.length === 0, reasons };
  await logDecision({ bot: "jobs", kind: kind === "listing" ? "store_listing" : "store_wanted", ref: editingId || userId, verdict: out.ok ? "approve" : "reject", reasons: out.reasons, meta: { title: String(d.title || "").slice(0, 80), edit: !!editingId } });
  return out;
}
