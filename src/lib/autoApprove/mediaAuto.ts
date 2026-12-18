/**
 * Media bot / media Mini App feed (owner 2026-12-17): posts and reports decided automatically.
 *   new post : illegal/scam titles are hidden; the thumbnail goes through the NSFW check ("public" thresholds); an adult-looking
 *              title is hidden only when its thumbnail also looks sexual. Clean posts stay public. A fault in the image check
 *              leaves the post public (the report flow below stays the safety net) and is logged.
 *   reports  : a "sexual" report triggers the same NSFW check on the post at once; 3 open reports from different members hide the
 *              post for good. A single report stays open only as a counter toward that threshold; the decision is automatic and nothing waits for the owner.
 */
import { ADULT, ILLEGAL, SCAM } from "@/lib/contentRules";
import { logDecision } from "@/lib/autoApprove/audit";
import { checkImage, downloadImage } from "@/lib/autoApprove/imageSafety";

export const AUTO_HIDE_REPORTS = 3;
export type MediaVerdict = { hidden: boolean; reasons: string[] };

/** Pure title rules (unit-tested). "adult" is a soft signal that needs the image to agree. */
export function mediaTitleSignals(title: string | null | undefined): { hard: string[]; adult: boolean } {
  const t = String(title || "");
  const hard: string[] = [];
  if (ILLEGAL.test(t)) hard.push("عنوان يروّج لمحتوى غير قانوني");
  if (SCAM.test(t)) hard.push("عنوان بنمط احتيال");
  return { hard, adult: ADULT.test(t) };
}

/** Pure: combines the title signals and the image scores. */
export function mediaVerdict(sig: { hard: string[]; adult: boolean }, img: { ok: boolean; reasons: string[]; sexy?: number } | null): MediaVerdict {
  if (sig.hard.length) return { hidden: true, reasons: sig.hard };
  if (img && !img.ok) return { hidden: true, reasons: img.reasons };
  if (sig.adult && img && (img.sexy ?? 0) >= 0.5) return { hidden: true, reasons: ["عنوان وصورة مصغرة غير لائقين"] };
  return { hidden: false, reasons: [] };
}

async function thumbCheck(thumbnail: string | null | undefined) {
  if (!thumbnail || !/^https?:\/\//i.test(thumbnail)) return null;
  const buf = await downloadImage(thumbnail);
  const v = await checkImage(buf, { mode: "public" });
  return { ok: v.ok, reasons: v.reasons, sexy: v.scores?.Sexy ?? 0, scores: v.scores };
}

/** Decides a brand-new feed post. Never throws; at most ~8 s (the image check is skipped past that). */
export async function autoReviewMediaPost(post: { id: string; title?: string | null; thumbnail?: string | null; sharer_id?: string | null }): Promise<MediaVerdict> {
  const sig = mediaTitleSignals(post.title);
  if (sig.hard.length) {
    const v = mediaVerdict(sig, null);
    await logDecision({ bot: "media", kind: "feed_post", ref: post.id, verdict: "reject", reasons: v.reasons, meta: { title: String(post.title || "").slice(0, 80) } });
    return v;
  }
  let img: Awaited<ReturnType<typeof thumbCheck>> = null;
  try {
    img = await Promise.race([thumbCheck(post.thumbnail), new Promise<null>((_, rej) => setTimeout(() => rej(new Error("image check timeout")), 8000))]);
  } catch (e) {
    await logDecision({ bot: "media", kind: "feed_post", ref: post.id, verdict: "error", reasons: [e instanceof Error ? e.message : String(e)], meta: { note: "نُشر؛ البلاغات تبقى شبكة الأمان" } });
  }
  const v = mediaVerdict(sig, img);
  await logDecision({ bot: "media", kind: "feed_post", ref: post.id, verdict: v.hidden ? "reject" : "approve", reasons: v.reasons, meta: { scores: img?.scores } });
  return v;
}

/** Decides what a new report changes. distinctOpen = open reports on the post from different members (including this one). */
export async function autoDecideReport(post: { id: string; title?: string | null; thumbnail?: string | null }, reason: string, distinctOpen: number): Promise<MediaVerdict> {
  if (distinctOpen >= AUTO_HIDE_REPORTS) {
    const v = { hidden: true, reasons: [`${distinctOpen} بلاغات من أعضاء مختلفين`] };
    await logDecision({ bot: "media", kind: "report", ref: post.id, verdict: "reject", reasons: v.reasons, meta: { reason } });
    return v;
  }
  if (reason === "sexual") {
    try {
      const img = await thumbCheck(post.thumbnail);
      const v = mediaVerdict(mediaTitleSignals(post.title), img);
      await logDecision({ bot: "media", kind: "report", ref: post.id, verdict: v.hidden ? "reject" : "approve", reasons: v.hidden ? v.reasons : ["فُحصت الصورة بعد البلاغ ولم تظهر مخالفة"], meta: { reason, scores: img?.scores } });
      return v;
    } catch (e) {
      await logDecision({ bot: "media", kind: "report", ref: post.id, verdict: "error", reasons: [e instanceof Error ? e.message : String(e)], meta: { reason } });
    }
  }
  await logDecision({ bot: "media", kind: "report", ref: post.id, verdict: "approve", reasons: [`بلاغ واحد (${reason}) دون مخالفة مؤكدة؛ يُخفى تلقائياً عند ${AUTO_HIDE_REPORTS} بلاغات`] });
  return { hidden: false, reasons: [] };
}
