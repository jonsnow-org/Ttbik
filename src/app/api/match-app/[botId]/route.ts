import { NextRequest, NextResponse, after } from "next/server";
import { classifyProfile } from "@/lib/profileAutoReview";
import { logDecision } from "@/lib/autoApprove/audit";
import { VERIFY_SELFIE_PROMPT } from "@/lib/autoApprove/matchAuto";
import { randomInt } from "crypto";
import sharp from "sharp";
import { Bot as TelegramBot } from "grammy";
import { prisma } from "@/lib/prisma";
import { rateLimit, toPublicProfile, validatePrefInput, validateProfileInput, verifyInitData } from "@/lib/match/inline";
import { availableProfiles, botUsername, sendChatRequest } from "@/lib/match/hybrid";
import { COMPLIMENTS, COMPLIMENTS_PER_DAY, SUPERLIKE_NOTE_MAX, complimentText, countryFlag, onlineLabel, sanitizeAnonFilter } from "@/lib/match/premium";
import { addComplimentOnce, ensureMatchAppTables, getDaily, setAnonFilterValue, takeDaily } from "@/lib/match/appStore";
import {
  PRICE_VERIFIED_BADGE, UPGRADE_CATALOGUE, chargeSuperLike, entitlementSummary, hasAdvancedFilters, isVipActive,
  purchaseBoost, purchaseVip, purchaseAnonFilters, anonFiltersStatus, toggleIncognito, unlockAdvancedFilters, unlockExtraPhotos, unlockProfileVisitors, type Purchase,
} from "@/lib/match/entitlements";
import { pgRateLimit } from "@/lib/match/rateLimitPg";
import { nextProfileStatus } from "@/lib/match/guardRules";
import { buyMatchmakerCore, hasEligibleMatchmakerCandidates, markNotSuitable, matchmakerProgress, matchmakerStatus, submitMatchmakerNote } from "@/lib/match/trust";
import { completenessOf, digestOn, setDigest } from "@/lib/match/engage";
import { NOT_SUITABLE_REASONS, isNotSuitableReason, twoWayFit } from "@/lib/match/trustRules";
import { CARD_INLINE_QUERY, MATCHMAKER_NOTE_MAX, MATCHMAKER_SLA_HOURS, MATCHMAKER_STARS_KIND, PRICE_MATCHMAKER, cardLink, cardShareText } from "@/lib/match/trustRules";
import { adminBadges, handleAdminAction } from "@/lib/match/adminApp";
import { anonSessionTopic, realtimeConfig } from "@/lib/match/realtime";
import { STAR_DEPOSIT_TIERS, starsForUsd, starsPayload, usdForStars } from "@/lib/starsPayment";
import { trackFunnel } from "@/lib/match/growth";
import { atharClientConfig, atharDateLink, atharDay, dismissMoment, parseYmd, pendingMoments, ymdOf } from "@/lib/match/athar";
import { chargeMatchUser, PURCHASE_BUSY_TEXT, refundMatchCharge } from "@/lib/match/entitlements";
import { prepareRewind } from "@/lib/match/rewindGuard";
import { BUY_NOW_KEYS, BUY_NOW_PRICE, FIRST_PURCHASE_DISCOUNT, PRICE_REWIND, vipTrialAvailable, effectivePrice, firstPurchaseEligible, isBuyNowKey, purchaseByKey, purchaseRewind, recordPass, shortfallUsd } from "@/lib/match/entitlements";
import { ANON_EXIT_REASONS, anonTyping, anonContact, anonEnd, anonPoll, anonReport, anonSend, anonStart, anonVoiceGet, anonVoiceSend } from "@/lib/match/anon";
import { isMemberOf, normChannel } from "@/lib/forcedSub";
import { fileMatchReport, isMatchAdmin, trackProfileVisit, buildSearchQueue, compatibilityPercent, containsMatchBannedWords, defaultPref, grantReferralReward, notifyAdminNewProfile, notifyMutualLike, plainBackMenu } from "@/lib/matchBotLogic";
import { publicCardText, scrubContacts } from "@/lib/match/inline";
import { cardGenderStatus, setCardGender } from "@/lib/match/entitlements";
import { PRICE_CARD_GENDER } from "@/lib/match/entitlementRules";
import { dmState, dmThread, dmThreads, dmUnreadCount, notificationFeed, pushNotification, sendDm, unlockDm } from "@/lib/match/social";
import { miniAppUrl } from "@/lib/match/hybrid";
import { GIFTS, giftOf, giftsReceived, recordGift, QUIZ, explainWhy, identitiesOf, identityOf, inviteStats, quizOf, saveQuiz, validQuizAnswers, valuesPercent, verifyByTelegram } from "@/lib/match/extras";
import { aiAssist } from "@/lib/aiAssist";
import { improveListingText } from "@/lib/novaAssist";
import { OPENER_SYSTEM, buildOpenerInput, parseOpeners, cleanBio } from "@/lib/matchAi";

const REPORT_REASONS: Record<string, string> = { fake: "ملف مزيّف", photo: "صورة غير لائقة", harass: "تحرّش أو إزعاج", scam: "احتيال أو طلب مال", minor: "قاصر (أقل من 18)", other: "سبب آخر" };

/**
 * Premium Mini App backend for one MARRIAGE_BOT instance (/match-app/<botId>).
 * Every call carries Telegram WebApp initData verified with THIS bot's stored
 * token. Same tables as the bot (+ small match_app_* tables). Never returns
 * another member's name, contact, Telegram id or free-text bio.
 */
export const dynamic = "force-dynamic";
export const maxDuration = 30;

// Per-instance cache of permitted photos (keyed by Telegram file_id; permission is checked BEFORE every read).
const photoCache = new Map<string, string>();
const err = (message: string, status = 400) => NextResponse.json({ ok: false, error: message }, { status });
// Purchase result -> app message (same wording as the bot's insufficient-balance reply, minus the raw link).
function insufficientMsg(needed: number, balance: number): string {
  return `رصيدك $${balance.toFixed(2)} لا يكفي (المطلوب $${needed.toFixed(2)}). اشحن رصيدك من الأسفل.`;
}
/** Target actions that need a live (APPROVED) profile. Report/block/existing threads stay possible. */
const LIVE_TARGET_ACTIONS = new Set(["photo", "seen", "swipe", "request", "photo_request", "compliment", "dm_unlock", "dm_send", "gift_send", "ai_opener"]);
/** Actions refused on a hidden (isHidden) profile unless the two already matched. Banned targets are refused for every action above. */
const HIDDEN_GUARDED_ACTIONS = new Set(["photo", "swipe", "request", "photo_request", "compliment", "gift_send"]);

function purchaseError(r: Exclude<Purchase, { ok: true }>): string {
  if (r.reason === "insufficient") return `رصيدك $${r.balance.toFixed(2)} لا يكفي (المطلوب $${r.needed.toFixed(2)}). اشحن رصيدك من الأسفل.`;
  return ({ no_profile: "⚠️ يجب إنشاء ملفك الشخصي أولاً.", no_pref: "⚠️ يجب تحديد «💍 مواصفات الشريك» الأساسية أولاً.", vip_included: "✨ اشتراكك الذهبي (VIP) يشمل رفعاً مستمراً لملفك بالفعل.", not_vip: "🕶 وضع التخفي متاح فقط للأعضاء الذهبيين.", no_user: "ابدأ البوت أولاً.", busy: PURCHASE_BUSY_TEXT, trial_used: "✨ التجربة متاحة مرة واحدة لكل حساب — العضوية الذهبية الكاملة متاحة دائماً." } as const)[r.reason as "no_user"];
}


/** Stars invoice link with Telegram's length limits respected (title 32, description 255, price label 32) and the real error logged instead of swallowed. */
async function starsInvoiceLink(bot: TelegramBot, title: string, description: string, payload: string, stars: number): Promise<string | null> {
  try {
    return await bot.api.createInvoiceLink(title.slice(0, 32), description.slice(0, 255), payload, "", "XTR", [{ label: title.slice(0, 32), amount: stars }]);
  } catch (e) {
    console.error("match-app createInvoiceLink failed", (e as Error)?.message);
    return null;
  }
}

export async function POST(req: NextRequest, props: { params: Promise<{ botId: string }> }) {
  const { botId } = await props.params;
  const body = await req.json().catch(() => null);
  if (!body || typeof body.initData !== "string") return err("طلب غير صالح");
  const botRow = await prisma.bot.findUnique({ where: { id: botId } });
  if (!botRow || !botRow.isActive || botRow.template !== "MARRIAGE_BOT") return err("البوت غير متاح", 404);
  const tg = verifyInitData(body.initData, botRow.token);
  if (!tg) return err("افتح التطبيق من داخل تلجرام", 401);
  if (!rateLimit(`app:${botId}:${tg.id}`, 240, 60_000)) return err("طلبات كثيرة، تمهّل قليلاً", 429);
  await ensureMatchAppTables(); // v10 adds statusLine before Prisma selects MatchProfile fields.

  // 🛡 Admin dashboard: gated server-side by the bot's own admin check, on EVERY call.
  const isAdmin = isMatchAdmin(tg.id);
  if (typeof body.action === "string" && body.action.startsWith("admin_")) {
    if (!isAdmin) return err("غير مصرح", 403);
    const r = await handleAdminAction(new TelegramBot(botRow.token), botRow, tg.id, body.action, body).catch((e) => {
      console.error("match-app admin", body.action, (e as Error)?.message);
      return { status: 500, body: { ok: false, error: "حدث خطأ، حاول مجدداً" } };
    });
    return NextResponse.json(r.body, { status: r.status });
  }
  const adminInfo = isAdmin ? { isAdmin: true, adminBadges: await adminBadges(botId).catch(() => null) } : {};

  const user = await prisma.matchUser.findUnique({ where: { id: tg.id }, include: { profile: true, preference: true } });
  if (!user) return NextResponse.json({ ok: true, registered: false, reason: "start", ...adminInfo });
  if (user.isBanned) return err("حسابك محظور", 403);
  if (body.action === "tg_verify") {
    // Verification by the Telegram account itself (the signed Mini App data), as an alternative to sharing a phone number.
    const ok = await verifyByTelegram(tg.id, { username: tg.username, isPremium: tg.isPremium }).catch(() => false);
    return NextResponse.json(ok ? { ok: true } : { ok: false, error: "حسابك بلا اسم مستخدم (@username) ولا اشتراك Premium. أضف اسم مستخدم في إعدادات تيليجرام ثم أعد المحاولة، أو شارك رقمك من البوت." });
  }
  // a @username or Premium account is what «verify by Telegram» already accepts: no extra tap for it (most members stopped at this step)
  if (!user.phoneVerified && (await verifyByTelegram(tg.id, { username: tg.username, isPremium: tg.isPremium }).catch(() => false))) user.phoneVerified = true;
  if (!user.phoneVerified) return NextResponse.json({ ok: true, registered: false, reason: "phone", canTgVerify: !!(tg.username || tg.isPremium), ...adminInfo });
  if (user.mutedUntil && user.mutedUntil > new Date() && body.action !== "me") return err("حسابك مقيّد مؤقتاً", 403);
  void prisma.matchUser.update({ where: { id: tg.id }, data: { lastActiveAt: new Date() } }).catch(() => null);

  const bot = new TelegramBot(botRow.token);
  const action = String(body.action || "me");
  // same forced subscription as in the chat, checked when the app opens (the owner is never asked)
  if (action === "me" && !isAdmin && botRow.requiredChannel && tg.id !== botRow.ownerId && !(await isMemberOf(bot, botRow.requiredChannel, tg.id))) {
    return NextResponse.json({ ok: true, registered: false, reason: "channel", channel: normChannel(botRow.requiredChannel) });
  }
  const vip = isVipActive(user);

  try {
    if (action === "me") {
      const p = user.profile;
      void trackFunnel(tg.id, "app_open");
      const [daily, referralsRewarded, username] = await Promise.all([
        getDaily(tg.id).catch(() => null),
        prisma.matchUser.count({ where: { referredBy: tg.id, referralRewardGranted: true } }),
        botUsername(bot, botId),
      ]);
      let countryOnly = false;
      try { countryOnly = !!(await prisma.matchProfilePrivacy.findUnique({ where: { userId: tg.id } }))?.countryOnly; } catch { /* table optional */ }
      return NextResponse.json({
        ok: true,
        registered: true,
        ...adminInfo,
        realtime: realtimeConfig(),
        firstName: tg.firstName ?? null,
        username: tg.username ?? null,
        profile: p && {
          gender: p.gender, name: p.name, age: p.age, country: p.country, job: p.job, education: p.education,
          attributes: p.attributes, city: p.city, maritalStatus: p.maritalStatus, statusLine: p.statusLine, contactMethod: p.contactMethod,
          contactValue: p.contactValue, status: p.status, isHidden: p.isHidden, verified: p.verificationStatus === "VERIFIED",
          shortId: toPublicProfile(p).shortId, flag: countryFlag(p.country),
        },
        preference: user.preference,
        privacy: { countryOnly },
        ent: entitlementSummary(user, p),
        anonFilters: await anonFiltersStatus(tg.id).catch(() => ({ owned: false, until: null, viaVip: false, filter: {} })),
        anonExitReasons: ANON_EXIT_REASONS,
        firstDiscount: (await firstPurchaseEligible(tg.id)) ? FIRST_PURCHASE_DISCOUNT : 0,
        athar: await atharClientConfig().catch(() => null), // null = flag off or Athar unreachable → app hides every Athar card
        rewindPrice: PRICE_REWIND,
        cardGender: { ...(await cardGenderStatus(tg.id).catch(() => ({ owned: false, until: null, viaVip: false, gender: null }))), price: PRICE_CARD_GENDER },
        dmUnread: await dmUnreadCount(tg.id).catch(() => 0),
        reportReasons: REPORT_REASONS,
        buyNowKeys: BUY_NOW_KEYS,
        // the ✨ 3-day trial is listed only while this account can still take it
        catalogue: (await vipTrialAvailable(tg.id).catch(() => false)) ? UPGRADE_CATALOGUE : UPGRADE_CATALOGUE.filter((c) => c.key !== "vipTrial"),
        deposit: { stars: STAR_DEPOSIT_TIERS.map((s) => ({ stars: s, usd: usdForStars(s) })) }, // Digital services inside Telegram are topped up with Stars only.
        complimentsLeft: daily ? Math.max(0, COMPLIMENTS_PER_DAY - daily.compliments) : COMPLIMENTS_PER_DAY,
        // Bot's own referral reward: one golden day per invited friend whose profile goes live.
        referral: { link: username ? `https://t.me/${username}?start=ref_${tg.id}` : null, rewarded: referralsRewarded, ...(await inviteStats(tg.id).catch(() => null)) },
        identity: (await identityOf(tg.id).catch(() => null))?.method ?? (user.phoneNumber ? "phone" : null),
        gifts: GIFTS,
        giftsReceived: await giftsReceived(tg.id).catch(() => ({})),
        quizDone: (await quizOf([tg.id]).catch(() => new Map())).has(tg.id),
        compliments: COMPLIMENTS,
        completeness: await completenessOf(tg.id).catch(() => null), // 📊 meter + tips (2026-11-11)
        digest: await digestOn(tg.id).catch(() => false), // 🔔 opt-in daily «3 best matches»
      });
    }

    // ---- upgrades: exactly the bot's «⭐ الترقيات والمزايا» (shared functions) ----
    if (action === "upgrade") {
      if (!rateLimit(`buy:${tg.id}`, 10, 60_000) || !(await pgRateLimit(`buy:${tg.id}`, 10, 60))) return err("تمهّل قليلاً");
      const key = String(body.key);
      void trackFunnel(tg.id, "purchase_attempt", key);
      if (isBuyNowKey(key)) {
        // One shared purchase path (also used after a Stars buy-now payment).
        const r = await purchaseByKey(tg.id, key);
        if (r.ok) { void trackFunnel(tg.id, "purchase_success", key); return NextResponse.json({ ok: true, message: r.message, ...(key === "visitors" ? { open: "visitors" } : {}) }); }
        if (r.reason === "insufficient") {
          void trackFunnel(tg.id, "purchase_insufficient", key);
          const price = await effectivePrice(tg.id, BUY_NOW_PRICE[key].price, BUY_NOW_PRICE[key].type);
          return NextResponse.json({ ok: false, error: insufficientMsg(price, r.balance ?? 0), insufficient: true, key, shortfall: shortfallUsd(price, r.balance ?? 0), stars: starsForUsd(shortfallUsd(price, r.balance ?? 0)) }, { status: 400 });
        }
        return err(purchaseError(r as any));
      }
      if (key === "boost") { const r = await purchaseBoost(tg.id); return r.ok ? NextResponse.json({ ok: true, message: `🚀 تم رفع ملفك حتى ${r.boostedUntil.toLocaleString("ar")}` }) : err(purchaseError(r)); }
      if (key === "vip") { const r = await purchaseVip(tg.id); return r.ok ? NextResponse.json({ ok: true, message: `👑 تم تفعيل العضوية الذهبية حتى ${r.vipUntil.toLocaleString("ar")}` }) : err(purchaseError(r)); }
      if (key === "visitors") { const r = await unlockProfileVisitors(tg.id); return r.ok ? NextResponse.json({ ok: true, message: "👀 تم التفعيل", open: "visitors" }) : err(purchaseError(r)); }
      if (key === "filters") { const r = await unlockAdvancedFilters(tg.id); return r.ok ? NextResponse.json({ ok: true, message: "🎯 الفلاتر المتقدمة مفعّلة — أضف المدينة والحالة الاجتماعية في معايير الزواج" }) : err(purchaseError(r)); }
      if (key === "anonFilters") {
        const r = await purchaseAnonFilters(tg.id);
        return r.ok ? NextResponse.json({ ok: true, message: r.viaVip ? "👑 فلاتر الدردشة مشمولة في عضويتك الذهبية" : `🎛 تم تفعيل فلاتر الدردشة العشوائية حتى ${r.until?.toLocaleDateString("ar")}` }) : err(purchaseError(r));
      }
      if (key === "photos") {
        const r = await unlockExtraPhotos(tg.id);
        if (!r.ok) return err(purchaseError(r));
        const slot: 2 | 3 | null = !r.profile.photoFileId2 ? 2 : !r.profile.photoFileId3 ? 3 : null;
        if (!slot) return NextResponse.json({ ok: true, message: "لديك بالفعل الحد الأقصى من الصور (3)." });
        await prisma.matchUser.update({ where: { id: tg.id }, data: { pendingAction: { mode: "extra_photo_upload", slot } as any } });
        await bot.api.sendMessage(Number(tg.id), "🖼 أرسل الصورة الإضافية الآن:", { reply_markup: plainBackMenu() }).catch(() => null);
        return NextResponse.json({ ok: true, message: "🖼 افتح محادثة البوت وأرسل الصورة الإضافية", toBot: true });
      }
      if (key === "verify") {
        const p = user.profile;
        if (!p) return err("⚠️ يجب إنشاء ملفك الشخصي أولاً.");
        if (p.verificationStatus === "VERIFIED") return NextResponse.json({ ok: true, message: "✅ ملفك موثّق بالفعل." });
        if (p.verificationStatus === "PENDING") return NextResponse.json({ ok: true, message: "⏳ طلب التوثيق الخاص بك قيد المراجعة." });
        await prisma.matchUser.update({ where: { id: tg.id }, data: { pendingAction: { mode: "verify_badge_photo" } as any } });
        await bot.api.sendMessage(Number(tg.id), VERIFY_SELFIE_PROMPT(PRICE_VERIFIED_BADGE), { reply_markup: plainBackMenu() }).catch(() => null);
        return NextResponse.json({ ok: true, message: "☑️ افتح محادثة البوت وأرسل صورة سيلفي حديثة", toBot: true });
      }
      if (key === "incognito") { const r = await toggleIncognito(tg.id, typeof body.on === "boolean" ? body.on : undefined); return r.ok ? NextResponse.json({ ok: true, message: r.on ? "🕶 تم تفعيل وضع التخفي." : "👁 تم إيقاف وضع التخفي." }) : err(purchaseError(r)); }
      return err("ميزة غير معروفة");
    }
    if (action === "visitors") {
      if (!(user.profileVisitorsUnlocked || vip)) return err("فعّل «👀 من زار ملفي» أولاً");
      const allVisits = await prisma.matchProfileVisit.findMany({ where: { ownerId: tg.id }, orderBy: { visitedAt: "desc" }, take: 20 });
      const viewerIds = allVisits.map((v) => v.viewerId);
      // Same visibility as cards(): no blocked (either way), banned, hidden or non-approved visitors.
      const [profs, vblocks] = await Promise.all([
        prisma.matchProfile.findMany({ where: { userId: { in: viewerIds }, status: "APPROVED", isHidden: false, user: { isBanned: false } } }),
        prisma.matchBlock.findMany({ where: { OR: [{ blockerId: tg.id, blockedId: { in: viewerIds } }, { blockedId: tg.id, blockerId: { in: viewerIds } }] } }),
      ]);
      const vBlocked = new Set(vblocks.flatMap((b) => [b.blockerId, b.blockedId]));
      const byUser = new Map(profs.filter((p) => !vBlocked.has(p.userId)).map((p) => [p.userId, p]));
      const visits = allVisits.filter((v) => byUser.has(v.viewerId));
      return NextResponse.json({
        ok: true,
        items: visits.map((v) => {
          const p = byUser.get(v.viewerId);
          // Privacy in the app: public card fields only (no names/contacts).
          return p ? { ...toPublicProfile(p), flag: countryFlag(p.country), at: onlineLabel(v.visitedAt).label } : { ref: null, shortId: "—", at: onlineLabel(v.visitedAt).label };
        }),
      });
    }
    if (action === "deposit_stars") {
      const stars = Number(body.stars);
      if (!(STAR_DEPOSIT_TIERS as readonly number[]).includes(stars)) return err("باقة غير صالحة");
      // Same invoice as the bot's «mstars» button: payload MATCH_DEPOSIT:<uid>, credited by the bot's successful_payment handler.
      const link = await starsInvoiceLink(bot, "شحن رصيد بوت الزواج", `شحن $${usdForStars(stars).toFixed(2)} في رصيدك عبر نجوم تيليجرام`, starsPayload("MATCH_DEPOSIT", tg.id), stars);
      return link ? NextResponse.json({ ok: true, link }) : err("تعذّر إنشاء الفاتورة");
    }
    if (action === "buy_stars") {
      // ⚡ One tap: invoice for the exact shortfall; the bot's successful_payment handler
      // credits it (idempotent on the Stars charge id) and activates the feature from balance.
      const key = String(body.key);
      if (!isBuyNowKey(key)) return err("ميزة غير معروفة");
      if (key === "vipTrial" && !(await vipTrialAvailable(tg.id))) return err(purchaseError({ ok: false, reason: "trial_used" } as any));
      if (!(await pgRateLimit(`buystars:${tg.id}`, 10, 60))) return err("تمهّل قليلاً");
      const price = await effectivePrice(tg.id, BUY_NOW_PRICE[key].price, BUY_NOW_PRICE[key].type);
      const balance = Number(user.balance || 0);
      if (balance >= price) {
        const r = await purchaseByKey(tg.id, key);
        if (r.ok) void trackFunnel(tg.id, "purchase_success", key);
        return r.ok ? NextResponse.json({ ok: true, direct: true, message: r.message }) : err(purchaseError(r as any));
      }
      const usd = shortfallUsd(price, balance);
      const stars = starsForUsd(usd);
      const title = UPGRADE_CATALOGUE.find((c) => c.key === key)?.title || key;
      const link = await starsInvoiceLink(bot, `⚡ ${title}`, `شحن $${usdForStars(stars).toFixed(2)} (الفرق) ثم تفعيل «${title}» تلقائياً من رصيدك`, starsPayload(`MATCH_BUY_${key}`, tg.id), stars);
      if (!link) return err("تعذّر إنشاء الفاتورة");
      void trackFunnel(tg.id, "stars_invoice", key);
      return NextResponse.json({ ok: true, link, stars, usd });
    }
    // ---- 🕰 Athar (flag MATCH_ENABLE_ATHAR; links only, no payments) ----
    if (action.startsWith("athar_")) {
      const cfg = await atharClientConfig().catch(() => null);
      if (!cfg) return NextResponse.json({ ok: false, hidden: true });
      if (action === "athar_moments") return NextResponse.json({ ok: true, items: await pendingMoments(tg.id).catch(() => []) });
      if (action === "athar_dismiss") { await dismissMoment(tg.id, String(body.kind || ""), String(body.day || "")).catch(() => null); return NextResponse.json({ ok: true }); }
      if (action === "athar_link") {
        const y = parseYmd(String(body.date || ""));
        const link = y && atharDateLink(y);
        return link ? NextResponse.json({ ok: true, link }) : err("اختر تاريخاً بين 1950 و2049");
      }
      if (action === "athar_day") {
        // today by default; a chosen date (YYYY-MM-DD) from the picker otherwise
        const y = body.date ? parseYmd(String(body.date)) : ymdOf(new Date());
        const day = y && (await atharDay(y).catch(() => null));
        return day ? NextResponse.json({ ok: true, day }) : err("اختر تاريخاً بين 1950 و2049");
      }
      if (action === "athar_click") { void trackFunnel(tg.id, "athar_click", String(body.where || "").slice(0, 20)); return NextResponse.json({ ok: true }); }
      return err("إجراء غير معروف");
    }
    if (action === "track") {
      const ev = String(body.event);
      if (ev === "upgrades_view") void trackFunnel(tg.id, "upgrades_view");
      if (ev === "paywall_stars_offer") void trackFunnel(tg.id, "paywall_stars_offer", String(body.detail || "").slice(0, 20));
      return NextResponse.json({ ok: true });
    }
    if (action === "notifications") {
      // In-app notifications: new likes / mutual matches / new visitors since the client's last check.
      const since = new Date(Math.max(Date.now() - 7 * 86400_000, Number(body.since) || 0));
      const [likes, mine] = await Promise.all([
        prisma.matchLike.findMany({ where: { toUserId: tg.id, created_at: { gt: since } }, select: { fromUserId: true } }),
        prisma.matchLike.findMany({ where: { fromUserId: tg.id }, select: { toUserId: true } }),
      ]);
      const mineSet = new Set(mine.map((l) => l.toUserId));
      const matches = likes.filter((l) => mineSet.has(l.fromUserId)).length;
      const visitors = await prisma.matchProfileVisit.count({ where: { ownerId: tg.id, visitedAt: { gt: since } } }).catch(() => 0);
      return NextResponse.json({ ok: true, likes: likes.length - matches, matches, visitors, now: Date.now() });
    }
    if (action === "notifications_feed") {
      // 🔔 bell: likes, matches, profile decisions, report outcomes (messages are NOT here — Chats badge only).
      return NextResponse.json({ ok: true, items: await notificationFeed(tg.id).catch(() => []), dmUnread: await dmUnreadCount(tg.id).catch(() => 0) });
    }
    if (action === "dm_unread") return NextResponse.json({ ok: true, n: await dmUnreadCount(tg.id).catch(() => 0) });
    if (action === "card_gender") {
      const g = body.gender === "MALE" || body.gender === "FEMALE" ? body.gender : null;
      return (await setCardGender(tg.id, g)) ? NextResponse.json({ ok: true }) : err("🚻 فلتر جنس البطاقات ميزة مدفوعة — فعّلها من الترقيات");
    }
    if (action === "deposit_ton") return err("الشحن داخل تطبيق تيليجرام متاح عبر نجوم تيليجرام فقط");

    if (action === "ai_bio") {
      // «✨ حسّن نبذتي»: works before the profile exists too (the form is where people write it)
      if (!(await pgRateLimit(`aibio:${tg.id}`, 6, 600))) return err("تمهّل قليلاً");
      const text = cleanBio(body.text);
      if (text.length < 10) return err("اكتب نبذة قصيرة أولاً ثم اضغط التحسين.");
      const r = await improveListingText(tg.id, "نبذة تعريفية شخصية لتطبيق تعارف", text, "match");
      return r.ok && r.text ? NextResponse.json({ ok: true, text: cleanBio(r.text) }) : err(r.error || "تعذّر التحسين الآن");
    }
    if (action === "saveProfile") {
      const v = validateProfileInput(body.profile);
      if (!v.ok) return err(v.error);
      if (v.value.statusLine && containsMatchBannedWords(v.value.statusLine)) return err("سطر الحالة يحتوي على محتوى غير مسموح");
      const existing = user.profile;
      // 🤖 automatic review (src/lib/profileAutoReview.ts): a profile that breaks a plain rule is refused right here with the reasons, so the member fixes it at once.
      // 2026-12-17: a clean profile is approved even if it was rejected before (nextProfileStatus no longer sends it to the owner).
      void nextProfileStatus; void notifyAdminNewProfile;
      const auto = classifyProfile(v.value as any);
      if (!auto.ok) {
        await logDecision({ bot: "match", kind: "profile", ref: tg.id, verdict: "reject", reasons: auto.reasons, meta: { via: "app" } });
        return err(`لم يُقبل الملف: ${auto.reasons.join("، ")}`);
      }
      const status = "APPROVED" as const;
      await prisma.matchProfile.upsert({ where: { userId: tg.id }, update: { ...v.value, status }, create: { userId: tg.id, ...v.value, status } });
      await logDecision({ bot: "match", kind: "profile", ref: tg.id, verdict: "approve", meta: { via: "app", edited: !!existing } });
      if (!existing) await grantReferralReward(bot, tg.id).catch(() => null);
      return NextResponse.json({ ok: true, status });
    }
    if (action === "savePref") {
      const v = validatePrefInput(body.preference);
      if (!v.ok) return err(v.error);
      // City / marital status are the bot's paid «🎯 فلاتر متقدمة» fields: saved only when entitled.
      const adv = hasAdvancedFilters(user)
        ? { city: String(body.preference?.city || "").trim().slice(0, 40) || null, maritalStatus: String(body.preference?.maritalStatus || "").trim().slice(0, 30) || null }
        : {};
      await prisma.partnerPreference.upsert({ where: { userId: tg.id }, update: { ...v.value, ...adv }, create: { userId: tg.id, ...v.value, ...adv } });
      return NextResponse.json({ ok: true });
    }
    if (action === "privacy") {
      if (!user.profile) return err("لا يوجد ملف");
      if (typeof body.visible === "boolean") await prisma.matchProfile.update({ where: { userId: tg.id }, data: { isHidden: !body.visible } });
      if (typeof body.countryOnly === "boolean") {
        await prisma.matchProfilePrivacy.upsert({ where: { userId: tg.id }, update: { countryOnly: body.countryOnly }, create: { userId: tg.id, countryOnly: body.countryOnly } }).catch(() => null);
      }
      if (typeof body.incognito === "boolean") await toggleIncognito(tg.id, body.incognito);
      if (typeof body.digest === "boolean") await setDigest(tg.id, botId, body.digest);
      return NextResponse.json({ ok: true });
    }
    if (action === "visibility") { // v1 compatibility
      if (!user.profile) return err("لا يوجد ملف");
      await prisma.matchProfile.update({ where: { userId: tg.id }, data: { isHidden: !body.visible } });
      return NextResponse.json({ ok: true });
    }

    // ---- anonymous chat (profile not required, same as the bot) ----
    if (action.startsWith("anon_")) {
      if (action === "anon_filter") {
        const st = await anonFiltersStatus(tg.id);
        if (!st.owned) return err("🎛 فعّل «فلاتر الدردشة العشوائية» أولاً");
        await setAnonFilterValue(tg.id, sanitizeAnonFilter(body.filter));
        return NextResponse.json({ ok: true, message: "تم حفظ الفلاتر" });
      }
      if (action === "anon_start") {
        await anonStart(bot, botRow, tg.id, body.ignoreFilter === true);
        return NextResponse.json({ ok: true, ...(await anonPoll(tg.id, 0)) });
      }
      if (action === "anon_poll") {
        const p = await anonPoll(tg.id, Math.max(0, Number(body.after) || 0), body.sessionId ? String(body.sessionId) : undefined);
        // Realtime doorbell topic: issued only to a participant of this ACTIVE session.
        const rt = p.state === "chatting" && body.wantTopic ? await anonSessionTopic(p.sessionId) : null;
        return NextResponse.json({ ok: true, ...p, ...(rt ? { rtTopic: rt } : {}) });
      }
      if (action === "anon_send") {
        const r = await anonSend(bot, tg.id, String(body.text || ""));
        return r.ok ? NextResponse.json({ ok: true }) : err(r.error || "تعذّر الإرسال");
      }
      if (action === "anon_voice_send") {
        if (!(await pgRateLimit(`voice:${tg.id}`, 20, 3600))) return err("تمهّل قليلاً");
        const r = await anonVoiceSend(tg.id, String(body.mime || ""), Number(body.dur) || 0, String(body.data || ""));
        return r.ok ? NextResponse.json({ ok: true }) : err(r.error || "تعذّر الإرسال");
      }
      if (action === "anon_voice_get") { const r = await anonVoiceGet(tg.id, Number(body.id) || 0); return r.ok ? NextResponse.json(r) : err(r.error || "غير متاح"); }
      if (action === "anon_typing") { await anonTyping(tg.id).catch(() => null); return NextResponse.json({ ok: true }); }
      if (action === "anon_end") { await anonEnd(bot, tg.id, "end", body.reason ? String(body.reason) : undefined); return NextResponse.json({ ok: true }); }
      if (action === "anon_block") { await anonEnd(bot, tg.id, "block"); return NextResponse.json({ ok: true, message: "⛔ تم الحظر" }); }
      if (action === "anon_report") { await anonReport(bot, tg.id); return NextResponse.json({ ok: true, message: "🚩 تم إرسال بلاغك." }); }
      if (action === "anon_contact") return NextResponse.json({ ok: true, message: await anonContact(bot, tg.id) });
      return err("إجراء غير معروف");
    }

    if (!user.profile || user.profile.status !== "APPROVED") return err("أنشئ ملفك أولاً");
    const myPub = toPublicProfile(user.profile);

    // Public cards for a list of user ids (bot's order kept; block + APPROVED re-checked).
    const cards = async (pick: string[], pref: any, advanced: boolean) => {
      // Exactly the bot's queue order; like the bot's «➡️ الملف التالي» we only
      // re-check block + APPROVED per card (advanceSearch), nothing app-specific.
      const [perms, blocks] = await Promise.all([
        prisma.matchPhotoPermission.findMany({ where: { viewerId: tg.id, ownerId: { in: pick }, status: "DENIED" }, select: { ownerId: true } }),
        prisma.matchBlock.findMany({ where: { OR: [{ blockerId: tg.id, blockedId: { in: pick } }, { blockedId: tg.id, blockerId: { in: pick } }] } }),
      ]);
      // Owner spec (2026-10-14): app cards show the photo by default; only an explicit
      // refusal by the photo's owner (DENIED for this viewer) hides it.
      const denied = new Set(perms.map((p) => p.ownerId));
      const blockedIds = new Set(blocks.flatMap((b) => [b.blockerId, b.blockedId]));
      const profiles = await prisma.matchProfile.findMany({
        where: { userId: { in: pick.filter((id) => !blockedIds.has(id)) }, status: "APPROVED", user: { isBanned: false } },
        include: { user: { select: { lastActiveAt: true, vipUntil: true } } },
      });
      const byId = new Map(profiles.map((p) => [p.userId, p]));
      // 🤝 two-way fit: each side meets the other's stated country/age wishes (needs both preferences).
      const theirPrefs = await prisma.partnerPreference.findMany({ where: { userId: { in: profiles.map((p) => p.userId) } }, select: { userId: true, country: true, ageMin: true, ageMax: true } }).catch(() => []);
      const prefOf = new Map(theirPrefs.map((x) => [x.userId, x]));
      const now = new Date();
      const [quizzes, tgIds] = await Promise.all([quizOf([tg.id, ...pick]).catch(() => new Map<string, number[]>()), identitiesOf(pick).catch(() => new Set<string>())]);
      const myQuiz = quizzes.get(tg.id);
      const items = pick.map((id) => byId.get(id)).filter((p): p is NonNullable<typeof p> => !!p).map((p) => ({
        ...toPublicProfile(p),
        name: cardName(p.name), // the display name typed in the bot profile (app cards only; inline sharing stays nameless)
        flag: countryFlag(p.country),
        compat: compatibilityPercent(p, pref, advanced), // bot's own «💞 توافق X%»
        twoWay: twoWayFit(user.profile!, user.preference, p, prefOf.get(p.userId) ?? null),
        values: myQuiz && quizzes.get(p.userId) ? valuesPercent(myQuiz, quizzes.get(p.userId)!) : null, // 🧠 values quiz, only when both answered
        tgv: tgIds.has(p.userId),
        presence: onlineLabel(p.user.lastActiveAt),
        photo: !!p.photoFileId && !denied.has(p.userId),
        photoLocked: !!p.photoFileId && denied.has(p.userId),
        boosted: (!!p.boostedUntil && p.boostedUntil > now) || (!!p.user.vipUntil && p.user.vipUntil > now),
      }));
      return items;
    };
    if (action === "dm_threads") {
      // 💬 Organised chats: matches vs. requests from strangers (non-matches).
      const threads = await dmThreads(tg.id, botId);
      const pref = user.preference ?? defaultPref(tg.id, user.profile);
      const items = await cards(threads.map((t) => t.peer), pref, hasAdvancedFilters(user));
      const refToUser = new Map((await prisma.matchProfile.findMany({ where: { userId: { in: threads.map((t) => t.peer) } }, select: { id: true, userId: true } })).map((p) => [p.id, p.userId]));
      const byPeer = new Map(threads.map((t) => [t.peer, t]));
      const [mine, theirs] = await Promise.all([
        prisma.matchLike.findMany({ where: { fromUserId: tg.id, toUserId: { in: threads.map((t) => t.peer) } }, select: { toUserId: true } }),
        prisma.matchLike.findMany({ where: { toUserId: tg.id, fromUserId: { in: threads.map((t) => t.peer) } }, select: { fromUserId: true } }),
      ]);
      const a = new Set(mine.map((l) => l.toUserId)); const b = new Set(theirs.map((l) => l.fromUserId));
      return NextResponse.json({ ok: true, items: items.map((c: any) => { const peer = refToUser.get(c.ref) || ""; const t = byPeer.get(peer)!; return { ...c, last: t.last, at: t.at, lastMine: t.mine, unread: t.unread, matched: a.has(peer) && b.has(peer) }; }) });
    }
    if (action === "rewind") {
      // ↩️ paid ($PRICE_REWIND), same function as the bot's «↩️ السابق»; skips are recorded on ✖️.
      // The target is checked BEFORE the charge (skips that can no longer be shown are dropped), so cards() below
      // does not refuse a card that was just paid for.
      const showable = async (id: string) => {
        const [p, b] = await Promise.all([
          prisma.matchProfile.findUnique({ where: { userId: id }, include: { user: { select: { botId: true, isBanned: true } } } }),
          prisma.matchBlock.findFirst({ where: { OR: [{ blockerId: tg.id, blockedId: id }, { blockerId: id, blockedId: tg.id }] } }),
        ]);
        return !!p && !b && id !== tg.id && p.status === "APPROVED" && !p.isHidden && !p.user.isBanned && p.user.botId === botId;
      };
      if (!(await prepareRewind(tg.id, showable))) return err("لا يوجد ملف سابق لاسترجاعه");
      const r = await purchaseRewind(tg.id);
      if (!r.ok) return r.reason === "no_pass" ? err("لا يوجد ملف سابق لاسترجاعه") : err(insufficientMsg(r.needed, r.balance));
      void trackFunnel(tg.id, "rewind");
      const pref = user.preference ?? defaultPref(tg.id, user.profile);
      const [item] = await cards([r.targetId], pref, hasAdvancedFilters(user));
      return item ? NextResponse.json({ ok: true, item, message: `↩️ تم الاسترجاع (-$${PRICE_REWIND})` }) : err("هذا الملف لم يعد متاحاً");
    }
    if (action === "liked_me") {
      // 💌 من أعجب بي — free in the bot (showLikedBy), free here too (parity).
      const likes = await prisma.matchLike.findMany({ where: { toUserId: tg.id }, orderBy: { created_at: "desc" }, take: 20, select: { fromUserId: true, note: true } });
      const pref = user.preference ?? defaultPref(tg.id, user.profile);
      const items = await cards(likes.map((l) => l.fromUserId), pref, hasAdvancedFilters(user));
      const notes = new Map(likes.map((l) => [l.fromUserId, l.note]));
      const refs = new Map((await prisma.matchProfile.findMany({ where: { userId: { in: likes.map((l) => l.fromUserId) } }, select: { id: true, userId: true } })).map((p) => [p.id, p.userId]));
      return NextResponse.json({ ok: true, items: items.map((c: any) => ({ ...c, note: notes.get(refs.get(c.ref) || "") || null })) });
    }

    if (action === "discover" || action === "matches") {
      const myProfile = user.profile;
      const pref = user.preference ?? defaultPref(tg.id, myProfile);
      const advanced = hasAdvancedFilters(user);
      const strict = action === "discover" && !!body.strict && advanced && !!user.preference; // «🎯 بحث دقيق» — same gate as the bot
      let ids: string[];
      let genderFiltered = false;
      const matchedAt = new Map<string, Date>(); // mutual date = the later of the two likes
      if (action === "discover") {
        // Cards are MIXED by default; a specific gender only with the paid 🚻 filter (server-checked).
        const cg = await cardGenderStatus(tg.id).catch(() => null);
        const genderMode = cg?.owned && cg.gender ? cg.gender : "all";
        genderFiltered = genderMode !== "all";
        ids = await buildSearchQueue(botId, tg.id, myProfile, pref, strict, genderMode); // the bot's own ranking engine
      } else {
        const [mine, theirs] = await Promise.all([
          prisma.matchLike.findMany({ where: { fromUserId: tg.id }, select: { toUserId: true } }),
          prisma.matchLike.findMany({ where: { toUserId: tg.id }, select: { fromUserId: true } }),
        ]);
        const back = new Set(theirs.map((l) => l.fromUserId));
        ids = mine.map((l) => l.toUserId).filter((id) => back.has(id));
        const likedAt = await prisma.matchLike.findMany({ where: { OR: [{ fromUserId: tg.id, toUserId: { in: ids } }, { toUserId: tg.id, fromUserId: { in: ids } }] }, select: { fromUserId: true, toUserId: true, created_at: true } });
        for (const l of likedAt) { const other = l.fromUserId === tg.id ? l.toUserId : l.fromUserId; const t = matchedAt.get(other); if (!t || l.created_at > t) matchedAt.set(other, l.created_at); }
      }
      let items: any[] = await cards(ids.slice(0, 30), pref, advanced);
      if (action === "matches" && matchedAt.size) {
        const athar = await atharClientConfig().catch(() => null);
        const refToUser = new Map((await prisma.matchProfile.findMany({ where: { userId: { in: [...matchedAt.keys()] } }, select: { id: true, userId: true } })).map((p) => [p.id, p.userId]));
        items = items.map((c) => {
          const at = matchedAt.get(refToUser.get(c.ref) || "");
          const days = at ? Math.floor((Date.now() - at.getTime()) / 86400_000) : 0;
          return { ...c, since: at ? at.toISOString().slice(0, 10) : null, metDays: days, metLink: athar && at && days >= 30 ? atharDateLink(ymdOf(at)) : null };
        });
      }
      // Empty deck: say why, so the app can offer the right way out (turn off 🎯, change the 🚻 filter, wait).
      const hint = action !== "discover" || items.length ? null : strict ? "strict" : genderFiltered ? "gender" : ids.length ? "seen" : "empty";
      return NextResponse.json({ ok: true, me: myPub, items, strict, advanced, hint });
    }

    if (action === "quiz_get") {
      const mine = (await quizOf([tg.id])).get(tg.id) ?? null;
      return NextResponse.json({ ok: true, questions: QUIZ.map((q) => ({ id: q.id, q: q.q, options: q.options })), answers: mine });
    }
    if (action === "quiz_save") {
      if (!validQuizAnswers(body.answers)) return err("أجب عن كل الأسئلة");
      await saveQuiz(tg.id, body.answers);
      return NextResponse.json({ ok: true, message: "🧠 حُفظت أجوبتك. ستظهر نسبة تطابق القيم مع من أجاب مثلك." });
    }

    // ---- 💍 الخاطبة الشخصية + 🪪 بطاقتي: the bot's own functions, same price/rules (src/lib/match/trust.ts) ----
    if (action === "mm_status") {
      const open = await matchmakerStatus(tg.id).catch(() => null);
      // 💍 progress view: the member's own requests and the suggestions each received (cards re-checked for
      // APPROVED, banned and blocks by cards(); a suggestion that no longer passes simply isn't shown).
      const progress = await matchmakerProgress(tg.id).catch(() => []);
      const pids = [...new Set(progress.flatMap((r) => r.suggestions.map((x) => x.profileId)))];
      const owners = pids.length ? await prisma.matchProfile.findMany({ where: { id: { in: pids } }, select: { id: true, userId: true } }) : [];
      const shown = await cards([...new Set(owners.map((o) => o.userId))], user.preference ?? defaultPref(tg.id, user.profile), hasAdvancedFilters(user));
      const cardOf = new Map(shown.map((c) => [c.ref, c]));
      const requests = progress.map((r) => ({
        ...r,
        suggestions: r.suggestions.flatMap((x) => { const card = cardOf.get(x.profileId); return card ? [{ ...x, card }] : []; }),
      }));
      const profileApproved = user.profile?.status === "APPROVED";
      const inventoryAvailable = profileApproved && !open
        ? await hasEligibleMatchmakerCandidates(tg.id, botId).catch(() => false)
        : false;
      return NextResponse.json({ ok: true, price: PRICE_MATCHMAKER, slaHours: MATCHMAKER_SLA_HOURS, noteMax: MATCHMAKER_NOTE_MAX, open, profileApproved, inventoryAvailable, canBuy: profileApproved && inventoryAvailable, requests, reasons: NOT_SUITABLE_REASONS });
    }
    if (action === "mm_verdict") {
      if (!(await pgRateLimit(`mmv:${tg.id}`, 20, 60))) return err("تمهّل قليلاً");
      const reason = String(body.reason || "");
      if (!isNotSuitableReason(reason)) return err("اختر سبباً");
      const r = await markNotSuitable(bot, tg.id, String(body.reqId || ""), String(body.profileId || ""), reason);
      if (r === "invalid") return err("غير متاح", 404);
      return NextResponse.json({ ok: true, verdict: reason, message: r === "dup" ? "سجّلنا رأيك من قبل" : "✅ شكراً، ستراعي الخاطبة ذلك في اقتراحاتها" });
    }
    if (action === "mm_buy") {
      if (!(await pgRateLimit(`buy:${tg.id}`, 10, 60))) return err("تمهّل قليلاً");
      const r = await buyMatchmakerCore(tg.id, botId);
      if (r.status === "busy") return err(PURCHASE_BUSY_TEXT);
      if (r.status === "no_profile") return err("⚠️ الخاطبة تحتاج ملفاً معتمداً حتى تعرف من تقترح له. أنشئ ملفك أولاً.");
      if (r.status === "no_candidates") return err("🌿 لا توجد حالياً ملفات معتمدة ومتاحة من الجنس الذي تبحث عنه. لم نخصم أي مبلغ. جرّب لاحقاً عندما تنضم ملفات جديدة.");
      if (r.status === "open") return NextResponse.json({ ok: true, open: { reqId: r.reqId, status: r.awaitingNote ? "AWAITING_NOTE" : "OPEN" } });
      if (r.status === "created") { void trackFunnel(tg.id, "purchase_success", "matchmaker"); return NextResponse.json({ ok: true, open: { reqId: r.reqId, status: "AWAITING_NOTE" }, message: `✅ تم الدفع (-$${PRICE_MATCHMAKER}). اكتب الآن ما تبحث عنه.` }); }
      // Shortfall: the bot's own MATCH_MM Stars invoice; the bot's successful_payment handler opens the request.
      const link = await starsInvoiceLink(bot, "💍 خاطبة شخصية", `إنسان من الفريق يقترح لك حتى 3 ملفات مناسبة خلال ${MATCHMAKER_SLA_HOURS} ساعة. يُعاد المبلغ إن لم نجد ملفاً مناسباً.`, starsPayload(MATCHMAKER_STARS_KIND, tg.id), r.stars);
      return link ? NextResponse.json({ ok: true, link, stars: r.stars }) : err("تعذّر إنشاء الفاتورة");
    }
    if (action === "mm_note") {
      const open = await matchmakerStatus(tg.id);
      if (!open || open.status !== "AWAITING_NOTE") return err("لا يوجد طلب خاطبة بانتظار وصفك");
      const r = await submitMatchmakerNote(bot, tg.id, open.reqId, String(body.note || ""));
      if (r.status === "invalid") return err(r.message);
      return NextResponse.json({ ok: true, open: { reqId: open.reqId, status: "OPEN" }, message: `✅ وصل طلبك (#${open.reqId}). ستصلك اقتراحات الخاطبة في محادثة البوت خلال ${MATCHMAKER_SLA_HOURS} ساعة.` });
    }
    if (action === "own_card") {
      if (user.profile?.status !== "APPROVED") return err("🪪 بطاقتك تظهر بعد إنشاء ملفك واعتماده.");
      const username = await botUsername(bot, botId);
      void trackFunnel(tg.id, "card_share", undefined);
      return NextResponse.json({ ok: true, text: cardShareText(publicCardText(toPublicProfile(user.profile))), link: username ? cardLink(username, user.profile.id) : null, inlineQuery: CARD_INLINE_QUERY });
    }

    // ---- actions on a target profile (by public profile ref only) ----
    const ref = String(body.target || "").toLowerCase();
    if (!/^[0-9a-f-]{36}$/.test(ref)) return err("هدف غير صالح");
    const targetProfile = await prisma.matchProfile.findUnique({ where: { id: ref }, include: { user: { select: { botId: true, isBanned: true } } } });
    if (!targetProfile || targetProfile.user.botId !== botId || targetProfile.user.isBanned) return err("غير موجود", 404);
    const target = targetProfile.userId;
    if (target === tg.id) return err("هذا ملفك أنت");
    // Moderation gate: only live (APPROVED) profiles can be seen or contacted from the app. A pending or
    // rejected profile's photo was still served and it could still get likes, requests and compliments.
    if (LIVE_TARGET_ACTIONS.has(action) && targetProfile.status !== "APPROVED") return err("هذا الملف غير متاح", 404);
    // A hidden profile is out of discovery: no photo, swipe, request, compliment or gift unless the two already matched.
    if (targetProfile.isHidden && HIDDEN_GUARDED_ACTIONS.has(action)) {
      const [ab, ba] = await Promise.all([
        prisma.matchLike.findUnique({ where: { fromUserId_toUserId: { fromUserId: tg.id, toUserId: target } } }),
        prisma.matchLike.findUnique({ where: { fromUserId_toUserId: { fromUserId: target, toUserId: tg.id } } }),
      ]);
      if (!(ab && ba)) return err("هذا الملف غير متاح", 404);
    }
    const blocked = await prisma.matchBlock.findFirst({ where: { OR: [{ blockerId: tg.id, blockedId: target }, { blockerId: target, blockedId: tg.id }] } });

    if (action === "photo") {
      const perm = await prisma.matchPhotoPermission.findUnique({ where: { ownerId_viewerId: { ownerId: target, viewerId: tg.id } } });
      if (blocked || perm?.status === "DENIED" || !targetProfile.photoFileId) return err("الصورة غير متاحة", 403);
      if (photoCache.has(targetProfile.photoFileId)) {
        return NextResponse.json({ ok: true, src: `data:image/jpeg;base64,${photoCache.get(targetProfile.photoFileId)}` }, { headers: { "Cache-Control": "private, max-age=600" } });
      }
      // Bounded Telegram calls: a slow getFile/download used to run into the 30 s function limit while holding the request.
      const file = await Promise.race([
        bot.api.getFile(targetProfile.photoFileId).catch(() => null),
        new Promise<null>((r) => setTimeout(() => r(null), 8000)),
      ]);
      if (!file?.file_path || (file.file_size ?? 0) > 2_000_000) return err("الصورة غير متاحة", 404);
      const res = await fetch(`https://api.telegram.org/file/bot${botRow.token}/${file.file_path}`, { signal: AbortSignal.timeout(8000) }).catch(() => null);
      if (!res?.ok) return err("الصورة غير متاحة", 404);
      const rawBuf = await res.arrayBuffer().catch(() => null);
      if (!rawBuf) return err("الصورة غير متاحة", 404);
      const cached = photoCache.get(targetProfile.photoFileId);
      let b64 = cached;
      if (!b64) {
        const raw = Buffer.from(rawBuf);
        // Cards show the photo at phone size: shrink it (a typical Telegram photo is 150-600 KB, this is about 40-90 KB), so the next card appears sooner.
        const small = await sharp(raw).rotate().resize({ width: 720, height: 960, fit: "inside", withoutEnlargement: true }).jpeg({ quality: 74, mozjpeg: true }).toBuffer().catch(() => null);
        b64 = (small ?? raw).toString("base64");
        photoCache.set(targetProfile.photoFileId, b64);
        if (photoCache.size > 120) photoCache.delete(photoCache.keys().next().value as string);
      }
      return NextResponse.json({ ok: true, src: `data:image/jpeg;base64,${b64}` }, { headers: { "Cache-Control": "private, max-age=600" } });
    }

    if (blocked && action !== "report") return err("هذا الملف غير متاح");

    if (action === "gift_send") {
      // Gifts go between people who matched (or when the other person liked you), never to strangers: no unsolicited gifts.
      const g = giftOf(String(body.gift || ""));
      if (!g) return err("هدية غير معروفة");
      if (targetProfile.status !== "APPROVED") return err("هذا الملف غير متاح");
      if (!(await pgRateLimit(`gift:${tg.id}`, 20, 3600))) return err("تمهّل قليلاً");
      const [ab, ba] = await Promise.all([
        prisma.matchLike.findUnique({ where: { fromUserId_toUserId: { fromUserId: tg.id, toUserId: target } } }),
        prisma.matchLike.findUnique({ where: { fromUserId_toUserId: { fromUserId: target, toUserId: tg.id } } }),
      ]);
      if (!(ab && ba) && !ba) return err("الهدايا بين المتطابقين فقط");
      const charge = await chargeMatchUser(tg.id, g.price, "GIFT");
      if (!charge.ok) return NextResponse.json({ ok: false, error: insufficientMsg(g.price, charge.balance), insufficient: true, shortfall: shortfallUsd(g.price, charge.balance), stars: starsForUsd(shortfallUsd(g.price, charge.balance)) }, { status: 400 });
      // charged first, so a failed write must give the money back (it used to answer 500 with the balance already taken and no gift)
      const recorded = await recordGift(tg.id, target, g.key, g.price).then(() => true, () => false);
      if (!recorded) {
        await refundMatchCharge(tg.id, Number(charge.charged ?? g.price), "GIFT");
        return err("تعذّر إرسال الهدية الآن، ولم يُخصم من رصيدك شيء. حاول بعد قليل.");
      }
      await pushNotification(target, "gift", `🎁 وصلتك هدية ${g.emoji} ${g.name} من ${cardName(user.profile?.name) ?? "أحد المتطابقين معك"}`).catch(() => null);
      after(() => bot.api.sendMessage(Number(target), `🎁 وصلتك هدية ${g.emoji} ${g.name}! افتح التطبيق لتراها.`).catch(() => null));
      return NextResponse.json({ ok: true, message: `🎁 أُرسلت ${g.emoji} ${g.name}` });
    }

    if (action === "ai_opener") {
      // «✨ اقترح بداية»: three opening lines from the other person's PUBLIC card facts only (src/lib/matchAi.ts)
      if (!(await pgRateLimit(`aiop:${tg.id}`, 8, 600))) return err("تمهّل قليلاً");
      const r = await aiAssist({
        project: "match", system: OPENER_SYSTEM, maxTokens: 260, userKey: tg.id,
        input: buildOpenerInput(user.profile?.gender, targetProfile.gender, { age: targetProfile.age, country: targetProfile.country, city: targetProfile.city, job: targetProfile.job, education: targetProfile.education, maritalStatus: targetProfile.maritalStatus }),
      });
      if (!r.ok) return err(r.error);
      const options = parseOpeners(r.text);
      return options.length ? NextResponse.json({ ok: true, options }) : err("لم أستطع صياغة اقتراح، حاول مرة أخرى.");
    }

    if (action === "why") {
      const q = await quizOf([tg.id, target]);
      const a = q.get(tg.id), b = q.get(target);
      if (!a || !b) return NextResponse.json({ ok: true, text: null });
      return NextResponse.json({ ok: true, text: await explainWhy(tg.id, target, a, b), values: valuesPercent(a, b) });
    }

    if (action === "share_match") {
      // Privacy-safe public page: only the match date and the app name (no ids, names, photos, countries).
      const [ab, ba] = await Promise.all([
        prisma.matchLike.findUnique({ where: { fromUserId_toUserId: { fromUserId: tg.id, toUserId: target } } }),
        prisma.matchLike.findUnique({ where: { fromUserId_toUserId: { fromUserId: target, toUserId: tg.id } } }),
      ]);
      if (!ab || !ba) return err("المشاركة متاحة للإعجاب المتبادل فقط");
      if (!(await pgRateLimit(`share:${tg.id}`, 10, 3600))) return err("تمهّل قليلاً");
      const at = ab.created_at > ba.created_at ? ab.created_at : ba.created_at;
      // Standalone app: the share points to the bot itself (no website page). Only the match date travels — no ids,
      // names, photos or countries.
      const username = await botUsername(bot, botId);
      if (!username) return err("تعذّرت المشاركة الآن");
      return NextResponse.json({ ok: true, url: `https://t.me/${username}`, text: `💞 تطابق جديد بتاريخ ${at.toISOString().slice(0, 10)} — تعارف بغرض الزواج 💍` });
    }
    if (action === "seen") {
      // The bot records a visit each time it shows a card (sendSearchCard); same here.
      await trackProfileVisit(target, tg.id).catch(() => null);
      return NextResponse.json({ ok: true });
    }

    if (action === "swipe") {
      const kind = String(body.kind);
      if (kind === "pass") { after(() => recordPass(tg.id, target).catch(() => null)); return NextResponse.json({ ok: true }); } // like the bot's «➡️ الملف التالي» (kept for ↩️)
      if (kind === "propose") {
        if (!(await pgRateLimit(`prop:${tg.id}`, 5, 3600))) return err("حد طلبات الزواج: 5 في الساعة");
        const r = await sendChatRequest(bot, botRow, tg.id, target, "proposal");
        return NextResponse.json({ ok: r.ok, message: r.message });
      }
      if (kind !== "like" && kind !== "super") return err("نوع غير معروف");
      if (!rateLimit(`like:${tg.id}`, 60, 3600_000)) return err("أبطئ قليلاً");
      let existed = !!(await prisma.matchLike.findUnique({ where: { fromUserId_toUserId: { fromUserId: tg.id, toUserId: target } } }));
      if (kind === "super") {
        // ⭐ = the bot's paid Super Like ($1 from balance) with a short note, same checks.
        const note = String(body.note || "").trim().slice(0, SUPERLIKE_NOTE_MAX);
        if (!note) return err("اكتب رسالة قصيرة ترافق إعجابك المميز");
        if (containsMatchBannedWords(note)) return err("⚠️ هذه الرسالة تحتوي على محتوى غير مسموح به.");
        if (scrubContacts(note) !== note.replace(/\s+/g, " ").trim()) return err("🔒 لا تضع أرقاماً أو حسابات في الرسالة");
        const r = await chargeSuperLike(tg.id, target, note);
        if (!r.ok) return err(purchaseError(r));
        // announce only a NEW like (an existing like was already announced when it became mutual)
        if (!existed) await notifyMutualLike(bot, tg.id, target).catch(() => null);
      } else {
        // create (not upsert): only the request that really inserted the like may announce the match, so two
        // parallel taps cannot both send «💞 إعجاب متبادل» to both people.
        if (!existed) {
          existed = !(await prisma.matchLike.create({ data: { fromUserId: tg.id, toUserId: target } }).then(() => true).catch((e: any) => {
            if (e?.code === "P2002") return false;
            throw e;
          }));
        }
      }
      const back = await prisma.matchLike.findUnique({ where: { fromUserId_toUserId: { fromUserId: target, toUserId: tg.id } } });
      if (back && !existed && kind === "like") await notifyMutualLike(bot, tg.id, target).catch(() => null); // bot alerts both (existing behaviour)
      return NextResponse.json({ ok: true, match: !!back && !existed, card: back ? { ...toPublicProfile(targetProfile), name: cardName(targetProfile.name), flag: countryFlag(targetProfile.country) } : null, message: kind === "super" ? "⭐ تم إرسال إعجابك المميز مع رسالتك." : undefined });
    }

    if (action === "dm_thread") {
      const after = Math.max(0, Number(body.after) || 0);
      const [messages, state] = await Promise.all([dmThread(tg.id, target, after), dmState(tg.id, target)]);
      return NextResponse.json({ ok: true, messages, state });
    }
    if (action === "dm_send") {
      if (targetProfile.status !== "APPROVED") return err("هذا الملف غير متاح");
      const r = await sendDm(bot, botId, miniAppUrl(botId), tg.id, target, String(body.text || ""), containsMatchBannedWords);
      if (!r.ok) return NextResponse.json({ ok: false, error: r.error, paywall: !!r.paywall, state: await dmState(tg.id, target) }, { status: 400 });
      return NextResponse.json({ ok: true, id: r.id, state: await dmState(tg.id, target) });
    }
    if (action === "dm_unlock") {
      if (!(await pgRateLimit(`buy:${tg.id}`, 10, 60))) return err("تمهّل قليلاً");
      const r = await unlockDm(tg.id, target);
      if (!r.ok) return NextResponse.json({ ok: false, error: insufficientMsg(r.needed, r.balance), insufficient: true, shortfall: shortfallUsd(r.needed, r.balance), stars: starsForUsd(shortfallUsd(r.needed, r.balance)) }, { status: 400 });
      return NextResponse.json({ ok: true, message: r.message, state: await dmState(tg.id, target) });
    }
    if (action === "request") {
      if (!(await pgRateLimit(`req:${tg.id}`, 20, 3600))) return err("حد الطلبات، حاول لاحقاً", 429);
      const r = await sendChatRequest(bot, botRow, tg.id, target);
      return NextResponse.json({ ok: r.ok, message: r.message });
    }
    if (action === "photo_request") {
      if (!(await pgRateLimit(`preq:${tg.id}`, 10, 3600))) return err("حد الطلبات");
      const existing = await prisma.matchPhotoPermission.findUnique({ where: { ownerId_viewerId: { ownerId: target, viewerId: tg.id } } });
      if (existing) return NextResponse.json({ ok: true, message: existing.status === "PENDING" ? "طلبك قيد الانتظار" : existing.status === "GRANTED" ? "مسموح لك" : "رفض صاحب الملف" });
      const createdReq = await prisma.matchPhotoPermission.create({ data: { ownerId: target, viewerId: tg.id } }).then(() => true).catch((e: any) => { if (e?.code === "P2002") return false; throw e; });
      if (!createdReq) return NextResponse.json({ ok: true, message: "طلبك قيد الانتظار" }); // a parallel tap already sent it
      await bot.api.sendMessage(Number(target), `🔒 ملف #${myPub.shortId} يطلب رؤية صورتك.`, {
        reply_markup: { inline_keyboard: [[{ text: "✅ سماح", callback_data: `mphotoyes|${tg.id}` }, { text: "❌ رفض", callback_data: `mphotono|${tg.id}` }]] },
      }).catch(() => null);
      return NextResponse.json({ ok: true, message: "📨 أُرسل طلب رؤية الصورة" });
    }
    if (action === "compliment") {
      const text = complimentText(Number(body.index));
      if (!text) return err("اختر مجاملة من القائمة");
      if (!(await addComplimentOnce(tg.id, target))) return err("أرسلت مجاملة لهذا الملف اليوم");
      if (!(await takeDaily(tg.id, "compliments", COMPLIMENTS_PER_DAY))) return err("انتهت مجاملات اليوم");
      await bot.api.sendMessage(Number(target), `💌 معجب سرّي أرسل لك:\n«${text}»\n\nلن نكشف هويته. ربما تجده في المطابقات 😉`).catch(() => null);
      return NextResponse.json({ ok: true, message: "💌 وصلت مجاملتك بسرية" });
    }
    if (action === "block") {
      await prisma.matchBlock.upsert({ where: { blockerId_blockedId: { blockerId: tg.id, blockedId: target } }, update: {}, create: { blockerId: tg.id, blockedId: target } }).catch(() => null);
      return NextResponse.json({ ok: true, message: "تم الحظر" });
    }
    if (action === "report") {
      if (!(await pgRateLimit(`apprep:${tg.id}`, 5, 3600))) return err("حد البلاغات", 429);
      // Reason from a fixed list + optional note (contacts scrubbed). Same path as the bot's 🚩
      // (admin alert in the bot + «🚩 بلاغات» in the app dashboard + auto-mute after 3 distinct reporters).
      const label = REPORT_REASONS[String(body.code || "")] || String(body.reason || "من التطبيق").slice(0, 60);
      const note = scrubContacts(String(body.note || "")).slice(0, 200);
      const reason = note ? `${label} — ${note}` : label;
      const r = await fileMatchReport(bot, tg.id, target, "SEARCH", `🚩 بلاغ جديد على ملف ${targetProfile.name} (${target}) من المستخدم ${tg.id} (من التطبيق).\nالسبب: ${reason}\nراجعه من «🚩 بلاغات المطابقة» أو لوحة القيادة في التطبيق.`, reason.slice(0, 200));
      if (r === "limited") return err("حد البلاغات", 429);
      return NextResponse.json({ ok: true, message: "شكراً، وصل البلاغ للإدارة" });
    }
    return err("إجراء غير معروف");
  } catch (e) {
    console.error("match-app", action, (e as Error)?.message);
    return err("حدث خطأ، حاول مجدداً", 500);
  }
}

/** Card title = the profile's own name (contacts scrubbed, clipped); null → client falls back to #id. */
function cardName(v: string | null | undefined): string | null {
  const t = scrubContacts(v || "").replace(/\s+/g, " ").trim();
  return t ? (t.length > 24 ? t.slice(0, 23) + "…" : t) : null;
}
