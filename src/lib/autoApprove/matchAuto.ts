/**
 * Marriage/dating bot: the last owner-review points made automatic (owner 2026-12-17).
 *   - profile photos (main + paid extra slots): NSFW check (strict) right after saving; a refused photo is removed and the member is
 *     told why, the rest of the profile stays live.
 *   - voice intro: accepted (no free CPU speech model fits a webhook); members can still report it, which the report flow handles.
 *   - ☑️ verified badge: a fresh selfie decided on the spot (one clear face, decent, not forwarded, never used by another account);
 *     the fee is charged only when it passes, so a refusal costs nothing and the member can try again.
 * A transient fault (Telegram download, model load) is retried in place, then queued in auto_media_queue for the cron sweep, so
 * nothing ever waits for a person. Every decision is written to auto_decisions (see audit.ts).
 */
import type { Bot as TelegramBot } from "grammy";
import { prisma } from "@/lib/prisma";
import { logDecision } from "@/lib/autoApprove/audit";
import { checkImage, downloadTelegramFile, withRetry } from "@/lib/autoApprove/imageSafety";

/** The ☑️ badge request text (bot chat and Mini App): a fresh selfie, decided automatically, charged only when accepted. */
export const VERIFY_SELFIE_PROMPT = (price: number) =>
  `☑️ التوثيق آلي وفوري: التقط الآن صورة سيلفي واضحة لوجهك وحدك بالكاميرا وأرسلها هنا (لا صورة قديمة ولا مُعاد توجيهها).\n\nيُخصم ${price} فقط إذا قُبلت الصورة؛ إن رُفضت يصلك السبب فوراً دون أي خصم. لن تُعرض الصورة لأي مستخدم آخر.`;

const botIds = new Map<string, string>();
/** bot row id for a bot token (used to queue a retry with the bot that owns the Telegram file). */
export async function botIdForToken(token: string): Promise<string> {
  const hit = botIds.get(token);
  if (hit) return hit;
  const row = await prisma.bot.findFirst({ where: { token }, select: { id: true } }).catch(() => null);
  const id = row?.id || "unknown";
  if (row?.id) botIds.set(token, row.id);
  return id;
}

export type PhotoField = "photoFileId" | "photoFileId2" | "photoFileId3";
const FIELD_LABEL: Record<PhotoField, string> = { photoFileId: "صورة الملف", photoFileId2: "الصورة الإضافية 2", photoFileId3: "الصورة الإضافية 3" };

let queueReady: Promise<unknown> | null = null;
function ensureQueue() {
  if (!queueReady) {
    queueReady = (async () => {
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS auto_media_queue (id BIGSERIAL PRIMARY KEY, bot_id TEXT NOT NULL, user_id TEXT NOT NULL, field TEXT NOT NULL, file_id TEXT NOT NULL, attempts INT NOT NULL DEFAULT 0, last_error TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE (user_id, field, file_id))`);
      await prisma.$executeRawUnsafe(`ALTER TABLE auto_media_queue ENABLE ROW LEVEL SECURITY`).catch(() => null);
      await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS match_verify_photos (file_unique_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, at TIMESTAMPTZ NOT NULL DEFAULT now())`);
      await prisma.$executeRawUnsafe(`ALTER TABLE match_verify_photos ENABLE ROW LEVEL SECURITY`).catch(() => null);
    })().catch((e) => { queueReady = null; throw e; });
  }
  return queueReady;
}

/** Checks one stored profile photo. "kept" = still the current photo and clean; "removed" = refused and cleared; "stale" = replaced meanwhile. */
export async function reviewProfilePhoto(token: string, botId: string, userId: string, field: PhotoField, fileId: string, notify?: (text: string) => Promise<unknown>): Promise<"kept" | "removed" | "stale" | "retry"> {
  let verdict;
  try {
    const buf = await withRetry(() => downloadTelegramFile(token, fileId));
    verdict = await withRetry(() => checkImage(buf, { mode: "strict" }), 2);
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    await ensureQueue().catch(() => null);
    await prisma.$executeRawUnsafe(
      `INSERT INTO auto_media_queue (bot_id, user_id, field, file_id, last_error) VALUES ($1,$2,$3,$4,$5) ON CONFLICT (user_id, field, file_id) DO UPDATE SET attempts = auto_media_queue.attempts + 1, last_error = $5`,
      botId, userId, field, fileId, msg.slice(0, 200),
    ).catch(() => null);
    await logDecision({ bot: "match", kind: "profile_photo", ref: userId, verdict: "retry", reasons: [msg], meta: { field } });
    return "retry";
  }
  await ensureQueue().catch(() => null);
  await prisma.$executeRawUnsafe(`DELETE FROM auto_media_queue WHERE user_id = $1 AND field = $2 AND file_id = $3`, userId, field, fileId).catch(() => null);
  if (verdict.ok) {
    await logDecision({ bot: "match", kind: "profile_photo", ref: userId, verdict: "approve", meta: { field, scores: verdict.scores } });
    return "kept";
  }
  // compare-and-clear: only if this exact photo is still the one on the profile (a newer upload is reviewed by its own call)
  const n = await prisma.matchProfile.updateMany({ where: { userId, [field]: fileId }, data: { [field]: null } });
  await logDecision({ bot: "match", kind: "profile_photo", ref: userId, verdict: "reject", reasons: verdict.reasons, meta: { field, scores: verdict.scores } });
  if (n.count === 0) return "stale";
  if (notify) await notify(`⚠️ أُزيلت «${FIELD_LABEL[field]}» تلقائياً: ${verdict.reasons.join("، ")}.\nبقية ملفك ظاهر كما هو. أرسل صورة أخرى لائقة من «✏️ تعديل ملفي».`).catch(() => null);
  return "removed";
}

/** Called right after a profile is saved (or an extra photo is added): reviews every new photo, logs the voice intro. */
export async function autoReviewProfileMedia(bot: TelegramBot, botId: string, chatId: number, userId: string, media: { photoFileId?: string | null; photoFileId2?: string | null; photoFileId3?: string | null; voiceFileId?: string | null }): Promise<void> {
  const notify = (text: string) => bot.api.sendMessage(chatId, text);
  for (const field of ["photoFileId", "photoFileId2", "photoFileId3"] as PhotoField[]) {
    const id = media[field];
    if (id) await reviewProfilePhoto(bot.token, botId, userId, field, id, notify);
  }
  if (media.voiceFileId) await logDecision({ bot: "match", kind: "profile_voice", ref: userId, verdict: "approve", reasons: ["مقبول آلياً؛ يبقى خاضعاً لبلاغات الأعضاء"] });
}

export type VerifyInput = { userId: string; fileId: string; fileUniqueId?: string | null; forwarded: boolean; profilePhotoUniqueIds?: string[] };
export type VerifyOutcome = { ok: true } | { ok: false; reasons: string[]; transient?: boolean };

/** Pure gate checks that need no image: forwarded, reused, same as the profile photo. Unit-tested. */
export function verifyPrechecks(input: VerifyInput, usedBy: string | null): string[] {
  const reasons: string[] = [];
  if (input.forwarded) reasons.push("الصورة مُعاد توجيهها: التقط صورة سيلفي جديدة بالكاميرا وأرسلها مباشرة");
  if (usedBy && usedBy !== input.userId) reasons.push("هذه الصورة استُخدمت للتوثيق من حساب آخر");
  if (input.fileUniqueId && (input.profilePhotoUniqueIds || []).includes(input.fileUniqueId)) reasons.push("هذه صورة ملفك نفسها: أرسل سيلفي جديدة الآن");
  return reasons;
}

/** Decides a ☑️ badge selfie. Does not charge or change the profile: the caller charges only on ok. */
export async function autoDecideVerification(token: string, input: VerifyInput): Promise<VerifyOutcome> {
  await ensureQueue().catch(() => null);
  let usedBy: string | null = null;
  if (input.fileUniqueId) {
    const rows = await prisma.$queryRawUnsafe<{ user_id: string }[]>(`SELECT user_id FROM match_verify_photos WHERE file_unique_id = $1`, input.fileUniqueId).catch(() => []);
    usedBy = rows[0]?.user_id ?? null;
  }
  const pre = verifyPrechecks(input, usedBy);
  if (pre.length) {
    await logDecision({ bot: "match", kind: "verify_badge", ref: input.userId, verdict: "reject", reasons: pre });
    return { ok: false, reasons: pre };
  }
  let v;
  try {
    const buf = await withRetry(() => downloadTelegramFile(token, input.fileId));
    v = await withRetry(() => checkImage(buf, { mode: "strict", requireSelfie: true }), 2);
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    await logDecision({ bot: "match", kind: "verify_badge", ref: input.userId, verdict: "error", reasons: [msg] });
    return { ok: false, transient: true, reasons: ["تعذّر فحص الصورة الآن (عطل مؤقت). أعد الإرسال بعد دقيقة، ولم يُخصم أي مبلغ."] };
  }
  if (!v.ok) {
    await logDecision({ bot: "match", kind: "verify_badge", ref: input.userId, verdict: "reject", reasons: v.reasons, meta: { scores: v.scores, faces: v.faces } });
    return { ok: false, reasons: v.reasons };
  }
  if (input.fileUniqueId) await prisma.$executeRawUnsafe(`INSERT INTO match_verify_photos (file_unique_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING`, input.fileUniqueId, input.userId).catch(() => null);
  await logDecision({ bot: "match", kind: "verify_badge", ref: input.userId, verdict: "approve", meta: { scores: v.scores, faces: v.faces } });
  return { ok: true };
}

/** Cron: photos whose check hit a transient fault, and legacy items still marked for the owner (PENDING profiles / badges). */
export async function sweepMatchAuto(): Promise<{ photos: number; removed: number; profiles: number; badges: number }> {
  const out = { photos: 0, removed: 0, profiles: 0, badges: 0 };
  await ensureQueue();
  const bots = await prisma.bot.findMany({ where: { template: "MARRIAGE_BOT" }, select: { id: true, token: true } }).catch(() => [] as { id: string; token: string }[]);
  const tokenOf = new Map(bots.map((b) => [b.id, b.token]));
  const queued = await prisma.$queryRawUnsafe<{ bot_id: string; user_id: string; field: string; file_id: string; attempts: number }[]>(`SELECT bot_id, user_id, field, file_id, attempts FROM auto_media_queue ORDER BY created_at ASC LIMIT 10`);
  for (const q of queued) {
    const token = tokenOf.get(q.bot_id);
    if (!token) continue;
    const r = await reviewProfilePhoto(token, q.bot_id, q.user_id, q.field as PhotoField, q.file_id, (text) => fetch(`https://api.telegram.org/bot${token}/sendMessage`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ chat_id: q.user_id, text }) }));
    out.photos++;
    if (r === "removed") out.removed++;
  }
  // Legacy profiles left in PENDING by the old manual queue: the text rules decide them now.
  const { classifyProfile } = await import("@/lib/profileAutoReview");
  const pending = await prisma.matchProfile.findMany({ where: { status: "PENDING" }, take: 50 }).catch(() => []);
  for (const p of pending) {
    const v = classifyProfile({ name: p.name, job: p.job, education: p.education, attributes: p.attributes, city: p.city, age: p.age });
    const n = await prisma.matchProfile.updateMany({ where: { userId: p.userId, status: "PENDING" }, data: { status: v.ok ? "APPROVED" : "REJECTED" } });
    if (n.count) { out.profiles++; await logDecision({ bot: "match", kind: "profile", ref: p.userId, verdict: v.ok ? "approve" : "reject", reasons: v.reasons, meta: { legacy: true } }); }
  }
  // Legacy badge requests (old ID-photo flow, already paid): decided automatically by the bot that received the photo. The old flow
  // asked for an ID card, whose portrait is small, so here "decent + at least one face anywhere" is enough; a refusal refunds the fee.
  const badges = await prisma.matchProfile.findMany({ where: { verificationStatus: "PENDING" }, take: 5, select: { userId: true, verificationPhotoFileId: true } }).catch(() => []);
  for (const b of badges) {
    if (!b.verificationPhotoFileId) continue;
    for (const bot of bots) {
      let v: Awaited<ReturnType<typeof checkImage>> | null = null;
      try {
        const buf = await downloadTelegramFile(bot.token, b.verificationPhotoFileId);
        v = await withRetry(() => checkImage(buf, { mode: "strict" }), 2);
        const { detectFaces } = await import("@/lib/autoApprove/imageSafety");
        const faces = await detectFaces(buf);
        if (v.ok && !faces.some((f) => f.prob >= 0.75)) v = { ...v, ok: false, reasons: ["لم يظهر وجه في صورة الهوية"] };
      } catch { v = null; }
      if (!v) continue;                                     // that bot does not know this file, or a transient fault: next bot / next run
      const ok = v.ok;
      const decided = await prisma.$transaction(async (tx) => {
        const n = await tx.matchProfile.updateMany({ where: { userId: b.userId, verificationStatus: "PENDING" }, data: { verificationStatus: ok ? "VERIFIED" : "REJECTED" } });
        if (n.count !== 1) return false;
        if (!ok) {
          const { PRICE_VERIFIED_BADGE } = await import("@/lib/match/entitlementRules");
          await tx.matchUser.update({ where: { id: b.userId }, data: { balance: { increment: PRICE_VERIFIED_BADGE } } });
          await tx.matchTransaction.create({ data: { userId: b.userId, amount: PRICE_VERIFIED_BADGE, currency: "internal", type: "VERIFIED_BADGE_REFUND", status: "COMPLETED" } });
        }
        return true;
      }).catch(() => false);
      if (decided) {
        out.badges++;
        await logDecision({ bot: "match", kind: "verify_badge", ref: b.userId, verdict: ok ? "approve" : "reject", reasons: v.reasons, meta: { legacy: true, refunded: !ok } });
        const text = ok ? "☑️ تم توثيق ملفك! ستظهر الشارة بجانب اسمك في نتائج البحث." : `❌ لم يُقبل طلب التوثيق: ${v.reasons.join("، ")}\nأُعيد رسم التوثيق إلى رصيدك، ويمكنك المحاولة مجدداً من «الترقيات» بصورة سيلفي حديثة.`;
        await fetch(`https://api.telegram.org/bot${bot.token}/sendMessage`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ chat_id: b.userId, text }) }).catch(() => null);
      }
      break;
    }
  }
  return out;
}
