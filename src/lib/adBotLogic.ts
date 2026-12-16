import { youtubeStartUrl, hasYoutubeLink } from "./youtubeLink";
import { isServicesRequest } from "@/lib/servicesInTelegram";
import { APP_BUTTON, APP_INTRO, EXCHANGE_BUTTON, EXCHANGE_INTRO, isExchangeRequest, remitPayPayload } from "@/lib/botApp/buttons";
import { GETBOT_BUTTON, codeMessage, creatorPct, freeCode, splitCreatorCut } from "@/lib/botSales";
import { BOT_SALE_CALLBACK, handleBotSaleCallback, isGetbotRequest, sendPlans, type Tg } from "@/lib/botSalesChat";
import { isRenewRequest, isTemplatesRequest, sendCatalog, sendRenewMenu } from "@/lib/templateSalesChat";
import { botAppUrl, isOwnerBot, ownerBotGetbotLink, setBotAppMenu } from "@/lib/builderOwnerBot";
import { isOwnerUser, ownerGate, ownerId, ownerInUserView } from "@/lib/ownerPanel";
import { gateUrl } from "@/lib/hostingOps";
import { REMIT_BUTTON, REMIT_INTRO, isRemitRequest } from "@/lib/remit/remit";
import { SITE_URL, publicSiteUrl } from "@/lib/siteUrl";
import { socialStartUrl, type SocialPlatform } from "./socialProof";
import { Bot as TelegramBot, Keyboard, InlineKeyboard } from "grammy";
import { isTimedClickReady, UNOPENED_CLICK_AT } from "@/lib/watchTarget";
import crypto from "crypto";
import { prisma } from "@/lib/prisma";
import { recordAssetPhoneContact } from "@/lib/channels/assetMarket";
import type { Bot as BotRow, Prisma } from "@prisma/client";
import { t, type Lang, DEFAULT_LANG } from "@/lib/i18n";
import { askNovaAssist, improveListingText, novaAssistConfigured, AI_ASK_LABEL_OLD } from "@/lib/novaAssist";
import { isAdVerifyPayload, consumeAdVerifyPayload } from "@/lib/adVerifyPayload";
import { recordBotVisit, countBotVisitors } from "@/lib/botVisit";
import { formatBroadcastText, BROADCAST_COMPOSE_HINT } from "@/lib/utils";
import { sendTelegramBroadcast } from "@/lib/telegramBroadcast";
import { availableChains, checkUserDeposits, createDepositRequest, CHAIN_LABEL, MIN_USD, MAX_USD, type Chain } from "@/lib/chainDeposits";
import { ownerWalletSummary, sweepOwnerProfits, setPayoutsPaused } from "@/lib/ownerPayout";
import { debitUserBalance, requestWithdrawal, claimWithdrawal, rejectWithdrawal } from "@/lib/ledgerGuards";
import { logDecision } from "@/lib/autoApprove/audit";
import { moderateAdTarget, moderateFields } from "@/lib/autoApprove/textRules";
import { checkTrc20Transfer, claimChainTx } from "@/lib/usdtVerify";
import { usdtAddress as usdtWalletAddress } from "@/lib/usdtWallet";
import { autoProcessWithdrawal, type Notify as WithdrawNotify } from "@/lib/autoApprove/withdrawAuto";
import { sendStarsInvoice, starsDepositKeyboard, starsPayload, parseStarsPayload, usdForStars, creditStarsPayment } from "@/lib/starsPayment";
import {
  getOrCreateTonMemo,
  getMasterHotWalletAddress,
  isNativeTonConfigured,
  isTonAddress,
  usdToTon,
  sendTonWithdrawal,
} from "@/services/ton-service";

/**
 * AD_BOT template — grammy + Prisma, per the owner's blueprint. Navigation
 * is built entirely from Telegram *reply keyboards* (Keyboard, the pinned
 * bottom button grid) per explicit owner instruction (2026-08-31, with a
 * literal grammy code sample): no InlineKeyboard anywhere, no buttons
 * attached to individual chat messages. Two consequences of that constraint,
 * solved without inline buttons:
 *
 * - A reply-keyboard button can only send text back — it cannot open an
 *   external URL (only an inline button's `url` field can, which is banned
 *   here). So "شاهد واربح" sends each ad's link as plain text (Telegram
 *   auto-linkifies it) and offers a short "✅ <id>" confirm button per ad
 *   instead of a per-message button pair.
 * - Withdrawal approval would normally be an inline button in the admin's
 *   chat; here the admin is asked to type "موافقة <id>" / "رفض <id>"
 *   instead — plain text, matching the same no-inline-anywhere rule.
 *
 * Two things beyond the literal blueprint, both hard technical/financial
 * necessities rather than design choices:
 * 1. `User.pendingAction` (Prisma) tracks a mid-flight multi-step
 *    conversation. Vercel serverless functions don't keep in-memory state
 *    between requests, so grammy's default session middleware can't
 *    reliably drive "ضع إعلانك" without it.
 * 2. Double-claim protection on a completed ad via a synthetic unique
 *    `Transaction.txHash` (`task_<adId>_<userId>`) — without it, repeatedly
 *    tapping confirm would drain an ad's budget infinitely.
 *
 * Revenue split (per completed task, computed once at ad creation and
 * reused every time someone completes it): 50% worker / 20% bot creator /
 * 30% platform.
 *
 * i18n: end-user screens are AR/EN via src/lib/i18n.ts, persisted on
 * User.language. The Super Admin panel stays Arabic-only — a single-
 * operator surface, not worth doubling for.
 *
 * Panel scoping (owner instruction, 2026-08-31): SUPER_ADMIN's panel is
 * fully separate and exclusive — never the regular end-user menu, by their
 * own explicit choice ("أنا لست مستخدماً ولست منشئاً، أنا المالك"). A bot's
 * own creator is different: they're also a real participant in their own
 * bot, so ownerMainMenu() is the regular end-user menu with four extra
 * creator-only rows appended, not a separate exclusive screen.
 */

const SUPER_ADMIN_ID = process.env.SUPER_ADMIN_TELEGRAM_ID || "";
const SUPER_ADMIN_ID_REAL = SUPER_ADMIN_ID;
export const MIN_WITHDRAWAL = 1;
const MIN_OWNER_WITHDRAWAL = 5;
// Above this, a withdrawal still goes through the same SUPER_ADMIN
// موافقة/رفض approval — it's just tagged PENDING_AUDIT instead of PENDING
// so the admin sees it needs closer scrutiny (central-wallet protection).
export const AUDIT_THRESHOLD = 20;
// Multi-account device-fingerprint gate: a fingerprint already tied to this
// many OTHER distinct accounts blocks a new account from verifying through
// it — basic anti-farming, not a hard ban (see User.multiAccountFlag).
const FINGERPRINT_DISTINCT_USER_LIMIT = 2;

export type AdTypeStr = "LINK" | "TELEGRAM" | "YOUTUBE" | "TWITTER" | "TIKTOK" | "FACEBOOK" | "INSTAGRAM";
export const AD_TYPES: AdTypeStr[] = ["LINK", "TELEGRAM", "YOUTUBE", "TWITTER", "TIKTOK", "FACEBOOK", "INSTAGRAM"];
export const TYPE_LABEL: Record<AdTypeStr, { ar: string; en: string }> = {
  LINK: { ar: "🌐 رابط", en: "🌐 Link" },
  TELEGRAM: { ar: "✈️ تلجرام", en: "✈️ Telegram" },
  YOUTUBE: { ar: "▶️ يوتيوب", en: "▶️ YouTube" },
  TWITTER: { ar: "🐦 تويتر/X", en: "🐦 Twitter/X" },
  TIKTOK: { ar: "🎵 تيك توك", en: "🎵 TikTok" },
  FACEBOOK: { ar: "📘 فيسبوك", en: "📘 Facebook" },
  INSTAGRAM: { ar: "📸 انستغرام", en: "📸 Instagram" },
};
// Matches either language's label back to a platform, regardless of which
// language the user is currently viewing (covers the moment right after a
// language switch too).
const LABEL_TO_TYPE: Record<string, AdTypeStr> = Object.fromEntries(
  AD_TYPES.flatMap((t) => [
    [TYPE_LABEL[t].ar, t],
    [TYPE_LABEL[t].en, t],
  ])
) as Record<string, AdTypeStr>;

// A flat $0.02 minimum overprices cheap actions (joining a channel) relative
// to costlier ones (watching a full video) — per-platform floors, from the
// owner's fair-pricing-table spec (2026-08-31). FACEBOOK/TIKTOK weren't in
// that table; given the same default as INSTAGRAM/TWITTER (comparable
// follow/engagement actions) rather than inventing an unrequested number.
export const MIN_CPC_BY_TYPE: Record<AdTypeStr, number> = {
  LINK: 0.005,
  TELEGRAM: 0.003,
  YOUTUBE: 0.01,
  TWITTER: 0.005,
  INSTAGRAM: 0.005,
  FACEBOOK: 0.005,
  TIKTOK: 0.005,
};

export type AdScope = "TARGETED" | "GLOBAL";
export type CreateAdCollected = { scope?: AdScope; description?: string; target?: string; budget?: number; cpc?: number };
type CreateAdStep = "scope" | "description" | "target" | "budget" | "cpc";
type PendingAction =
  | { mode: "platform_pick"; intent: "watch" | "create" }
  | { mode: "create_ad"; type: AdTypeStr; step: CreateAdStep; collected: CreateAdCollected }
  | { mode: "ad_description_review"; type: AdTypeStr; step: CreateAdStep; collected: CreateAdCollected; suggested: string }
  | { mode: "reviewing_ad"; type: AdTypeStr; collected: CreateAdCollected }
  | { mode: "ask_nova" }
  | { mode: "withdraw_address" }
  | { mode: "withdraw_amount"; address: string }
  | { mode: "choosing_language" }
  | { mode: "admin_broadcast" }
  | { mode: "admin_global_ad_platform" }
  | { mode: "admin_global_ad_target"; type: AdTypeStr }
  | { mode: "admin_credit_target" }
  | { mode: "owner_sweep_confirm" }
  | { mode: "chain_dep_pick" }
  | { mode: "chain_dep_amount"; chain: string }
  | { mode: "admin_credit_amount"; targetId: string }
  | { mode: "admin_transfer_owner" }
  | { mode: "owner_broadcast" }
  | { mode: "owner_channel_setup" }
  | { mode: "owner_withdraw_address" }
  | { mode: "owner_withdraw_amount"; address: string }
  | { mode: "watch_carousel"; type: AdTypeStr; queue: string[]; index: number }
  | { mode: "purchase_bot_reference" }
  | { mode: "myads_select" }
  | { mode: "myads_manage"; adId: string }
  | { mode: "myads_cancel_confirm"; adId: string }
  | { mode: "myads_topup_amount"; adId: string }
  | { mode: "myads_delete_confirm"; adId: string }
  | { mode: "contacting_admin" };

// Per-platform inline "action" button label for the شاهد واربح carousel —
// exempted from the reply-keyboard-only rule per explicit owner instruction
// (2026-08-31): the carousel is InlineKeyboard-only, everything else in the
// bot stays reply-keyboard-only as before.
export const WATCH_TIMER_SECONDS = 15;

const CAROUSEL_ACTION_LABEL: Record<AdTypeStr, { ar: string; en: string }> = {
  LINK: { ar: "🔗 زيارة الموقع (15 ثانية)", en: "🔗 Visit site (15s)" },
  TELEGRAM: { ar: "📢 انضمام للقناة / المجموعة", en: "📢 Join channel/group" },
  YOUTUBE: { ar: "▶️ افتح الفيديو (15 ثانية)", en: "▶️ Open video (15s)" },
  TWITTER: { ar: "🐤 افتح الصفحة (15 ثانية)", en: "🐤 Open profile (15s)" },
  TIKTOK: { ar: "🎵 افتح الصفحة (15 ثانية)", en: "🎵 Open profile (15s)" },
  FACEBOOK: { ar: "📘 افتح الصفحة (15 ثانية)", en: "📘 Open page (15s)" },
  INSTAGRAM: { ar: "📸 افتح الصفحة (15 ثانية)", en: "📸 Open profile (15s)" },
};

export function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

// Keep fractional-cent CPC accounting exact enough for the $0.003 floor.
export function round6(n: number): number {
  return Math.round((n + Number.EPSILON) * 1_000_000) / 1_000_000;
}
export function fmt(n: number): string {
  return `$${n.toFixed(2)}`;
}
// CPC values are deliberately sub-cent (as low as $0.003 for TELEGRAM) —
// fmt()'s fixed 2-decimal format rounds every one of them down to
// "$0.00", which is exactly why an advertiser who set a real, valid CPC
// saw "سعر النقرة: $0.00" (or a *different* value than what they typed,
// e.g. 0.005 rendering as "$0.01") on the manage/review screens (owner
// report, 2026-09-06). Shows up to 4 decimals, trimming trailing zeros,
// so the exact price the advertiser set is what they see back.
export function fmtCpc(n: number): string {
  return `$${n.toFixed(4).replace(/0+$/, "").replace(/\.$/, "")}`;
}
export function splitCpc(cpc: number) {
  // Not round2()'d — at these sub-cent CPCs, rounding each cut to the
  // nearest cent zeroes out every single one of them (e.g. cpc=0.003 ->
  // ownerCut/creatorCut/workerCut all round to $0.00), meaning a worker
  // who completes a minimum-CPC task would be paid nothing at all. Kept
  // at full float precision instead — balances accumulate the exact
  // fractional-cent amount internally and are only rounded for display
  // (fmt()), never for storage.
  const ownerCut = cpc * 0.3;
  const creatorCut = cpc * 0.2;
  const workerCut = cpc - ownerCut - creatorCut;
  return { ownerCut, creatorCut, workerCut };
}
export function shortId(id: string): string {
  return id.slice(-6);
}
function asLang(v: unknown): Lang {
  return v === "en" ? "en" : DEFAULT_LANG;
}

// Accepts whatever an owner is likely to paste when setting the mandatory
// channel — "@MyChannel", "MyChannel", "https://t.me/MyChannel",
// "t.me/MyChannel" — and normalizes to a bare username. Without this, a
// pasted full link was stored verbatim, which broke two things at once:
// the join-link message became double-prefixed ("t.me/https://t.me/...")
// and getChatMember was queried with an invalid chat identifier, so
// membership checks always failed even after actually joining.
export function normalizeChannelHandle(input: string): string {
  return input
    .trim()
    .replace(/^@/, "") // a leading @ before a full link (rare copy-paste artifact) must go first,
    // otherwise the protocol-strip below never matches and the link is left
    // completely un-normalized (owner-reported bug, 2026-09-06: a
    // TELEGRAM ad's target link failed with Telegram's own "username not
    // found" even though the exact same channel worked fine as a bare
    // @username).
    .replace(/^https?:\/\//i, "")
    .replace(/^www\./i, "") // some share sheets prepend "www." to t.me links
    .replace(/^(t\.me|telegram\.me)\//i, "")
    .replace(/^@/, "")
    .replace(/\/+$/, "")
    .split(/[?#]/)[0];
}
// Telegram reserves the "bot" username suffix exclusively for bot
// accounts — a channel or group can never register a public username
// ending in "bot" — so this is a deterministic, zero-API-call way to tell
// "this TELEGRAM ad target is another bot" apart from "this is a
// channel/group" (owner report, 2026-09-06: a bot-link target was being
// run through the channel/group admin-membership checks, which don't
// apply to bots at all — you can't make a bot "admin of itself").
export function isBotHandle(handle: string): boolean {
  return /bot$/i.test(handle);
}

// A Telegram bot token's own numeric prefix (before the ":") IS that
// bot's Telegram user id — a standard, documented property of the Bot API
// token format. So checking "is this target bot one of OUR OWN platform's
// bots" needs no extra schema field: just compare the target's chat id
// (from getChat) against every deployed bot's own id, derived straight
// from its stored token.
export async function isOwnPlatformBotChatId(chatId: number): Promise<boolean> {
  // Only templates whose /start handlers consume adv_<clickId> can prove
  // this hand-off. Other platform bots still use the timed visit page.
  const bots = await prisma.bot.findMany({
    where: { isActive: true, template: { in: ["AD_BOT", "JOBS_BOT", "NOVA_BOT", "MARRIAGE_BOT", "MEDICAL_BOT"] } },
    select: { token: true },
  });
  return bots.some((b) => Number(b.token.split(":")[0]) === chatId);
}

export async function isChannelMember(bot: TelegramBot, channelHandle: string, tgUserId: string): Promise<boolean> {
  try {
    const handle = `@${normalizeChannelHandle(channelHandle)}`;
    const member = await bot.api.getChatMember(handle, Number(tgUserId));
    return ["creator", "administrator", "member"].includes(member.status);
  } catch {
    return false;
  }
}

// "Invite 500, first 3 win a free bot" contest (owner spec, 2026-09-14).
export const REFERRAL_CONTEST_TARGET = 500;
const REFERRAL_CONTEST_MAX_WINNERS = 3;

// Real, live count, computed fresh every time — User.referredBy has no
// separate cached counter column (see prisma/schema.prisma), and a live
// query is cheap enough at this scale that caching would only risk drift
// for no real benefit.
export async function countReferrals(userId: string): Promise<number> {
  return prisma.user.count({ where: { referredBy: userId } });
}

// Records the exact moment this user first crosses the contest threshold,
// but only while fewer than REFERRAL_CONTEST_MAX_WINNERS winners exist yet
// for THIS bot instance (each deployed AD_BOT clone has its own owner who
// may be running their own separate contest, so the 3-winner cap is scoped
// per bot, not platform-wide). Deliberately does NOT auto-provision a free
// bot — per owner spec this is reviewed and activated by hand — it only
// marks the win and pings the admin so they know to follow up.
export async function checkAndMarkContestWinner(
  bot: TelegramBot,
  botRow: BotRow,
  user: { id: string; contestWinnerAt: Date | null },
  referralCount: number
): Promise<boolean> {
  if (user.contestWinnerAt) return true;
  if (referralCount < REFERRAL_CONTEST_TARGET) return false;
  const winnersSoFar = await prisma.user.count({ where: { botId: botRow.id, contestWinnerAt: { not: null } } });
  if (winnersSoFar >= REFERRAL_CONTEST_MAX_WINNERS) return false;
  await prisma.user.update({ where: { id: user.id }, data: { contestWinnerAt: new Date() } });
  // Automatic prize (owner, 2026-12-15: nothing waits for a person): the winner gets a free activation code at once (one per person, src/lib/botSales.ts).
  const prize = await freeCode(user.id).catch(() => null);
  if (prize) {
    await bot.api.sendMessage(Number(user.id), `🏆 مبروك! أنت من فائزي المسابقة.\n\n${codeMessage(prize.code, user.id, SITE_URL.replace(/\/$/, ""), true)}`).catch(() => null);
  }
  if (SUPER_ADMIN_ID) {
    await bot.api
      .sendMessage(
        SUPER_ADMIN_ID,
        `🏆 فائز جديد في مسابقة الـ500 دعوة!\n\nمعرف المستخدم: ${user.id}\nعدد إحالاته الحقيقية: ${referralCount}\nترتيبه بين الفائزين: ${winnersSoFar + 1} من ${REFERRAL_CONTEST_MAX_WINNERS}\n\nراجع الأمر، ثم فعّل له بوتاً مجانياً (نفس آلية أكواد التفعيل المستخدمة للشراء المدفوع، بدون طلب دفعة).`
      )
      .catch(() => null);
  }
  return true;
}

// "Message Admin" — forwards a user's message to SUPER_ADMIN with the
// sender's id embedded (via ADMIN_CONTACT_ID_MARKER) in the message TEXT
// itself, not just Telegram metadata — this is what lets the admin's own
// native "reply" to that exact message be matched back to the right user
// with no extra DB table (see the reply-relay check near the top of
// handleAdBotUpdate).
const ADMIN_CONTACT_ID_MARKER = "🆔";
function buildAdminContactMessage(fromUserId: string, fromUsername: string | undefined, body: string): string {
  const usernameNote = fromUsername ? ` (@${fromUsername})` : "";
  return `📩 رسالة جديدة من مستخدم في البوت${usernameNote}:\n\n${body}\n\n${ADMIN_CONTACT_ID_MARKER}:${fromUserId}`;
}
function extractAdminContactTargetId(repliedToText: string | undefined | null): string | null {
  if (!repliedToText) return null;
  const match = repliedToText.match(new RegExp(`${ADMIN_CONTACT_ID_MARKER}:(\\d+)`));
  return match ? match[1] : null;
}

// Basic auto-moderation word filter — not exhaustive, a first-pass net for
// the obvious cases (adult content, drugs, gambling, scams). Anything past
// this is expected to reach the report/FLAGGED path instead.
const BANNED_WORDS = [
  "مخدرات",
  "قمار",
  "كازينو",
  "اباحي",
  "إباحي",
  "دعارة",
  "احتيال",
  "نصب",
  "porn",
  "xxx",
  "nude",
  "escort",
  "casino",
  "gambling",
  "drugs",
  "cocaine",
  "scam",
  "phishing",
];
export function containsBannedWords(text: string): boolean {
  const lower = text.toLowerCase();
  return BANNED_WORDS.some((w) => lower.includes(w.toLowerCase()));
}

// Google Safe Browsing v4 — env-gated (skips silently, ad passes) when no
// key is configured, same pattern as NOWPayments being optional. Fails
// open on any network/API error rather than blocking a legitimate ad over
// an outage.
export async function isLinkUnsafe(url: string): Promise<boolean> {
  const apiKey = process.env.GOOGLE_SAFE_BROWSING_API_KEY;
  if (!apiKey) return false;
  try {
    const res = await fetch(`https://safebrowsing.googleapis.com/v4/threatMatches:find?key=${apiKey}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        client: { clientId: "souqtools-ttbik", clientVersion: "1.0.0" },
        threatInfo: {
          threatTypes: ["MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE", "POTENTIALLY_HARMFUL_APPLICATION"],
          platformTypes: ["ANY_PLATFORM"],
          threatEntryTypes: ["URL"],
          threatEntries: [{ url }],
        },
      }),
    });
    const data = await res.json().catch(() => null);
    return !!(data && Array.isArray(data.matches) && data.matches.length > 0);
  } catch {
    return false;
  }
}

// --- Reply keyboards (pinned bottom button grid) — all language-aware ---
function backLabel(lang: Lang) {
  return t(lang, "btnBack");
}

function mainMenu(lang: Lang): Keyboard {
  const kb = new Keyboard()
    .text(t(lang, "btnCreateAd")).text(t(lang, "btnMyAds")).row()
    .text(t(lang, "btnWatchEarn")).text(t(lang, "btnWallet")).row()
    .text(t(lang, "btnReferrals")).text(t(lang, "btnStats")).row()
    .text(t(lang, "btnLanguage")).text(t(lang, "btnFaq")).row()
    .text(t(lang, "btnAccounts")).text(APP_BUTTON).row(); // exchange and remittances live inside the Mini App (their old buttons still work on keyboards already on screen)
  // No "🔙 Back to main menu" button here on purpose — this IS the main
  // menu, so pressing it would just re-send the exact same screen (owner
  // report, 2026-09-14: confusing to see it while already home). Every
  // real sub-screen (walletMenu, typeMenu, etc.) still has one, since
  // those genuinely need a way back.
  if (novaAssistConfigured("ads")) kb.text(t(lang, "btnAskNova")).row();
  return kb.resized();
}
function accountsMenu(lang: Lang, linked: boolean): Keyboard {
  return new Keyboard()
    .text(t(lang, linked ? "btnYoutubeChange" : "btnYoutubeLink")).row()
    .text(t(lang, "btnXLink")).text(t(lang, "btnTiktokLink")).row()
    .text(t(lang, "btnFacebookLink")).text(t(lang, "btnInstagramLink")).row()
    .text(t(lang, "btnSiteLink")).row()
    .text(backLabel(lang))
    .resized();
}
const CHAIN_DEPOSIT_BTN = "🪙 إيداع USDT / TRX / DOGE";
const CHAIN_CHECK_BTN = "✅ تحققت من تحويلي";
function chainDepositMenu(): Keyboard {
  const kb = new Keyboard();
  for (const c of availableChains()) kb.text(CHAIN_LABEL[c]).row();
  kb.text(CHAIN_CHECK_BTN).row().text(backLabel("ar"));
  return kb.resized();
}
// Credits a confirmed on-chain deposit to the user's balance (same ledger as every other deposit).
export async function applyChainDeposit(tx: any, p: { userId: string; usd: number; chain: Chain; hash: string }) {
  await tx.user.update({ where: { id: p.userId }, data: { balance: { increment: p.usd } } });
  await tx.transaction.create({ data: { userId: p.userId, amount: p.usd, currency: p.chain === "USDT_TRC20" ? "USDT" : p.chain, type: "DEPOSIT", status: "COMPLETED", txHash: p.hash } });
}
function walletMenu(lang: Lang): Keyboard {
  const kb = new Keyboard().text(t(lang, "btnDeposit")).text(t(lang, "btnWithdraw")).row();
  // Native TON deposit — only shown once the platform's shared hot wallet
  // is actually configured (owner spec, 2026-09-02), alongside the
  // existing NOWPayments deposit link shown by btnDeposit, never replacing it.
  if (isNativeTonConfigured()) kb.text(t(lang, "btnTonDeposit")).row();
  // Telegram Stars deposit (owner spec, 2026-09-26) — a third funding
  // option for the same User.balance the other two already credit. No
  // separate revenue-split logic needed here: whatever gets deposited this
  // way is spent later exactly like any other balance, so payoutTask()'s
  // existing 50% worker / 20% creator / 30% platform split already applies
  // automatically once it's spent on an ad campaign.
  kb.text(t(lang, "btnStarsDeposit")).row();
  if (availableChains().length > 0) kb.text(CHAIN_DEPOSIT_BTN).row();
  kb.text(backLabel(lang));
  return kb.resized();
}
function typeMenu(lang: Lang): Keyboard {
  const kb = new Keyboard();
  AD_TYPES.forEach((type, i) => {
    kb.text(TYPE_LABEL[type][lang]);
    if (i % 2 === 1) kb.row();
  });
  if (AD_TYPES.length % 2 === 1) kb.row();
  kb.text(backLabel(lang));
  return kb.resized();
}
function twitterSubtypeMenu(lang: Lang): Keyboard {
  return new Keyboard().text(t(lang, "btnRetweet")).text(t(lang, "btnFollow")).row().text(backLabel(lang)).resized();
}
function reviewMenu(lang: Lang): Keyboard {
  return new Keyboard().text(t(lang, "btnConfirmSend")).text(t(lang, "btnCancel")).resized();
}
function reviewInsufficientMenu(lang: Lang): Keyboard {
  return new Keyboard().text(t(lang, "btnDepositNow")).row().text(t(lang, "btnConfirmSend")).text(t(lang, "btnCancel")).resized();
}
function amountEntryMenu(lang: Lang): Keyboard {
  return new Keyboard().text(backLabel(lang)).resized();
}
function languageMenu(lang: Lang): Keyboard {
  return new Keyboard().text(t(lang, "btnLangAr")).text(t(lang, "btnLangEn")).row().text(backLabel(lang)).resized();
}
function scopeMenu(lang: Lang): Keyboard {
  return new Keyboard().text(t(lang, "btnScopeTargeted")).row().text(t(lang, "btnScopeGlobal")).row().text(backLabel(lang)).resized();
}
// Telegram's native "share contact" reply-keyboard button — the phone
// verification gate. requestContact is a reply-keyboard-only capability
// (no inline equivalent exists), so this stays consistent with the rest of
// the bot's reply-keyboard-only rule.
function phoneRequestMenu(lang: Lang): Keyboard {
  return new Keyboard().requestContact(t(lang, "btnSharePhone")).row().text(backLabel(lang)).resized();
}
// No trailing "🔙 القائمة الرئيسية" here on purpose, same reasoning as
// mainMenu() — this IS the Super Admin's home screen, so a "back to here"
// button on it would just re-send the exact same panel (owner report,
// 2026-09-14).
const ADMIN_MENU = new Keyboard()
  .text("📢 إعلان إجباري شامل").text("📣 إذاعة لكل المستخدمين").row()
  .text("📊 الإحصائيات والأرباح").text("➕ شحن رصيد").row()
  .text("🔌 فحص الويبهوك").text("📢 قناة الاشتراك الإجباري").row()
  .text("🤖 البوتات والمشرفون").text("🔁 نقل ملكية هذا البوت").row()
  .text("🔒 تبديل: بوت خاص بالمالك / عام").text("👁 لوحة المشرفين (قراءة فقط)").row()
  .text("💰 محفظة المالك")
  .resized();
const OWNER_WALLET_MENU = new Keyboard()
  .text("📤 حوّل أرباحي الآن").row()
  .text("⏸ إيقاف التحويلات").text("▶ استئناف التحويلات").row()
  .text("⬅️ رجوع للوحة المالك")
  .resized();
const OWNER_SWEEP_CONFIRM_MENU = new Keyboard().text("✅ تأكيد التحويل").row().text("⬅️ رجوع للوحة المالك").resized();
const SWEEP_REASON_AR: Record<string, string> = {
  no_wallet: "لم يُضبط عنوان المحفظة النهائية (OWNER_PAYOUT_WALLET) في إعدادات الخادم.",
  ton_not_configured: "محفظة TON الساخنة غير مضبوطة.",
  paused: "التحويلات متوقفة (استأنفها من الزر).",
  no_rate: "تعذّر الحصول على سعر TON موثوق الآن، حاول بعد قليل.",
  below_threshold: "الأرباح أقل من الحد الأدنى للتحويل.",
  daily_cap: "بلغت السقف اليومي للتحويل.",
  dust: "المبلغ صغير جداً.",
  balance_changed: "تغيّر الرصيد أثناء التحويل، أعد المحاولة.",
  hot_wallet_short: "رصيد المحفظة الساخنة لا يكفي المبلغ مع رسوم الشبكة الآن (ينتظر وصول دفعات NOWPayments).",
  send_failed: "فشل الإرسال على الشبكة. أُعيد المبلغ لأرباحك وأُوقفت التحويلات تلقائياً حتى تراجع سجل المحفظة ثم تستأنفها.",
};
// A bot's own creator is also a full participant in their own bot — not a
// separate, exclusive role — per owner instruction (2026-08-31): "لوحة
// المستخدم العادي هي ذاتها، أضف أزرار الأدمن المنشئ عليها، ولا تفصل
// وظائف لوحة المستخدم عن لوحة الأدمن." So the owner's keyboard is the
// regular end-user menu, not a standalone admin screen that locks them out
// of ضع إعلانك/شاهد واربح/المحفظة — with one extra "🛠 لوحة المشرف" button
// that opens the 4 bot-management rows as a one-tap-away sub-menu (owner
// feedback, 2026-08-31: keep the everyday keyboard the same size as a
// regular user's). Those 4 rows stay Arabic-only (like the Super Admin
// panel) — can be translated later if a non-Arabic-speaking creator needs
// it. This does NOT apply to SUPER_ADMIN, whose panel stays fully separate
// per their own explicit instruction ("أنا لست مستخدماً ولست منشئاً").
function ownerMainMenu(lang: Lang): Keyboard {
  return new Keyboard()
    .text(t(lang, "btnCreateAd")).text(t(lang, "btnMyAds")).row()
    .text(t(lang, "btnWatchEarn")).text(t(lang, "btnWallet")).row()
    .text(t(lang, "btnReferrals")).text(t(lang, "btnStats")).row()
    .text(t(lang, "btnLanguage")).text(t(lang, "btnFaq")).row()
    .text(t(lang, "btnAccounts")).text(APP_BUTTON).row()
    .text(t(lang, "btnOwnerPanel"))
    .resized();
}
// Sub-menu behind "🛠 لوحة المشرف" — keeps the owner's everyday keyboard the
// same size as a regular user's, with the 4 bot-management rows tucked one
// tap away instead of always taking up screen space (owner feedback,
// 2026-08-31).
function ownerPanelMenu(lang: Lang): Keyboard {
  return new Keyboard()
    .text("💼 أرباحي والسحب").text("📊 إحصائيات البوت").row()
    .text("📣 إذاعة لمستخدمي البوت").text("📢 قناة الاشتراك الإجباري").row()
    .text(backLabel(lang))
    .resized();
}

function topLevelTexts(lang: Lang): string[] {
  return [
    t(lang, "btnCreateAd"),
    t(lang, "btnMyAds"),
    t(lang, "btnWatchEarn"),
    t(lang, "btnWallet"),
    t(lang, "btnReferrals"),
    t(lang, "btnStats"),
    t(lang, "btnLanguage"),
    t(lang, "btnFaq"),
    t(lang, "btnAccounts"),
    t("ar", "btnAccounts"),
    t("en", "btnAccounts"),
    t(lang, "btnWantOwnBot"),
    GETBOT_BUTTON,
    EXCHANGE_BUTTON,
    REMIT_BUTTON,
    APP_BUTTON,
    t(lang, "btnOwnerPanel"),
    t(lang, "btnTonDeposit"),
    CHAIN_DEPOSIT_BTN,
    CHAIN_CHECK_BTN,
    t(lang, "btnContactAdmin"),
  ];
}
function isBack(lang: Lang, text: string): boolean {
  return text === t("ar", "btnBack") || text === t("en", "btnBack");
}

async function setPending(userId: string, action: PendingAction | null) {
  await prisma.user.update({ where: { id: userId }, data: { pendingAction: action as any } });
}

// upsert, not findUnique-then-create: two updates for the same brand-new
// user arriving close together (a frustrated double-tap of /start, or
// Telegram retrying a slow webhook delivery) could both pass the
// existence check before either committed, and the second create() would
// throw a duplicate-key error — crashing the whole webhook silently, with
// NOTHING sent back to the user (not even /start responding). Real
// incident, 2026-09-06.
export async function ensureUser(botId: string, tgUserId: string, botRow: BotRow, referredBy?: string | null) {
  const role = tgUserId === SUPER_ADMIN_ID ? "SUPER_ADMIN" : tgUserId === botRow.ownerId ? "BOT_OWNER" : "USER";
  return prisma.user.upsert({
    where: { id: tgUserId },
    update: {},
    create: { id: tgUserId, botId, role, referredBy: referredBy || null },
  });
}

// Shared by /start and /admin — the platform owner is recognized purely by
// SUPER_ADMIN_TELEGRAM_ID, everywhere, on any bot; they never see the
// regular end-user menu, not even for a moment.
async function sendSuperAdminPanel(bot: TelegramBot, chatId: number) {
  await bot.api.sendMessage(chatId, "🛠 لوحة تحكم المالك الأكبر", { reply_markup: ADMIN_MENU });
}

// Shared by /start and /admin — a bot's own creator (ctx.from.id === bot.ownerId)
// is recognized the same way, regardless of whether they type /admin or
// just /start. Sends the earnings/referral summary with the merged
// user+owner keyboard (ownerMainMenu) so they land back on a fully
// functional menu, not an admin-only dead end.
async function sendOwnerPanel(bot: TelegramBot, chatId: number, botRow: BotRow, lang: Lang) {
  const fresh = await prisma.bot.findUnique({ where: { id: botRow.id } });
  const site = publicSiteUrl();
  await bot.api.sendMessage(
    chatId,
    `🛠 أنت منشئ هذا البوت\n\nرصيد أرباحك الجاهز للسحب: ${fmt(Number(fresh?.ownerBalance || 0))}\nرصيد قيد الحجز (48 ساعة): ${fmt(Number(fresh?.pendingBalance || 0))}\n\n🎁 رابط إحالة منشئي بوتات آخرين (تربح 5% من صافي أرباح المنصة من كل بوت يُفعَّل عبره):\n${site}/bots?ref=${botRow.ownerId}`,
    { reply_markup: ownerMainMenu(lang) }
  );
}


// Owner-only mode: the owner can lock a bot row so only the platform owner (SUPER_ADMIN) can use it -- for a private admin bot.
// Stored in bot_settings under private_bot:<row id>; anything unreadable counts as "public" so a database hiccup never locks everyone out.
// The bot's own Mini App (src/app/bot-app: ads & earn, wallet, remittances, channel exchange; every user) on the menu button of supervisor bots and of the builder's owner bot, once per
// process. A bot owned by the platform owner that is not the configured owner bot (the supervisory bot) is left exactly as it is.
const botAppMenuDone = new Set<string>();
async function ensureBotAppMenu(botRow: BotRow): Promise<void> {
  if (botAppMenuDone.has(botRow.id)) return;
  const eligible = botRow.ownerId !== SUPER_ADMIN_ID || (await isOwnerBot(botRow.id).catch(() => false));
  if (!eligible) {
    botAppMenuDone.add(botRow.id);
    return;
  }
  const updated = await setBotAppMenu(botRow.token, gateUrl(), botRow.id).catch(() => false);
  if (updated) botAppMenuDone.add(botRow.id);
}

function tgFor(token: string): Tg {
  return (method, body) => fetch(`https://api.telegram.org/bot${token}/${method}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
}

// «أريد بوتاً مماثلاً»: the automatic checkout (free or paid plan, code delivered on payment) lives on the builder's owner bot
// (config: src/lib/builderOwnerBot.ts). On the owner bot itself → the plans; on any other builder bot → a button to it; no owner bot
// configured → the info only, without a dead link. The old manual path (bank details + transfer reference) is gone: it showed
// private payment details.
async function sendWantOwnBot(bot: TelegramBot, botRow: BotRow, chatId: number, tgUserId: string, lang?: Lang) {
  const l: Lang = lang ?? asLang((await prisma.user.findUnique({ where: { id: tgUserId }, select: { language: true } }).catch(() => null))?.language);
  if (await isOwnerBot(botRow.id)) {
    await sendPlans(tgFor(botRow.token), chatId);
    return;
  }
  const link = await ownerBotGetbotLink().catch(() => null);
  await bot.api.sendMessage(chatId, link ? t(l, "wantOwnBotInfo") : t(l, "wantOwnBotInfo").split("\n\n").slice(0, -1).join("\n\n"), link ? {
    reply_markup: new InlineKeyboard().url(l === "ar" ? "🤖 احصل على بوتك الآن" : "🤖 Get your bot now", link),
  } : undefined).catch(() => null);
}

export async function isPrivateBot(botId: string): Promise<boolean> {
  try {
    const { supabaseAdmin } = await import("@/lib/supabase");
    const { data } = await supabaseAdmin().from("bot_settings").select("value").eq("key", `private_bot:${botId}`).maybeSingle();
    return (data as { value?: unknown } | null)?.value === true;
  } catch {
    return false;
  }
}
async function setPrivateBot(botId: string, on: boolean): Promise<void> {
  const { supabaseAdmin } = await import("@/lib/supabase");
  await supabaseAdmin().from("bot_settings").upsert({ key: `private_bot:${botId}`, value: on, updated_at: new Date().toISOString() });
}

/**
 * Entry of every update of an ads & earn bot. Owner panel switch (src/lib/ownerPanel.ts), only on a bot the owner himself owns (the owner bot):
 * «👤 لوحة المستخدم» opens what the bot's supervisor and its users see (inside, the owner is treated as the bot's owner, not as the platform
 * owner), «🛠 لوحة الإدارة» goes back to the owner panel. The mode is per bot and stored in bot_settings.
 */
export async function handleAdBotUpdate(bot: TelegramBot, botRow: BotRow, update: any) {
  const from = update?.callback_query?.from?.id ?? update?.message?.from?.id;
  let viewAsUser = false;
  if (from != null && isOwnerUser(from) && botRow.ownerId === ownerId()) {
    if (update?.message && !update.message.successful_payment) {
      const gate = await ownerGate(botRow.id, String(update.message.text || "").trim(), (t) => handleAdBotUpdate(bot, botRow, { ...update, message: { ...update.message, text: t } }));
      if (gate === "handled") return;
      viewAsUser = gate === "user";
    } else {
      viewAsUser = await ownerInUserView(botRow.id);
    }
  }
  return handleAdBotUpdateInner(bot, botRow, update, viewAsUser);
}

async function handleAdBotUpdateInner(bot: TelegramBot, botRow: BotRow, update: any, viewAsUser: boolean) {
  // In the owner's «user view» every platform-owner check below is false (the module constant is shadowed), so the owner sees the bot as its supervisor and users do.
  const SUPER_ADMIN_ID = viewAsUser ? "" : SUPER_ADMIN_ID_REAL;
  const actor = String(update.callback_query?.from?.id ?? update.message?.from?.id ?? "");
  if (actor && actor !== SUPER_ADMIN_ID && (await isPrivateBot(botRow.id))) {
    const chat = update.callback_query?.message?.chat?.id ?? update.message?.chat?.id;
    if (chat && update.message) await bot.api.sendMessage(chat, "🔒 هذا البوت خاص بإدارة المنصة. للخدمات استخدم بوت الإعلان العام.").catch(() => null);
    return;
  }
  if (update.callback_query) {
    // 🤖 «احصل على بوت مشابه» checkout buttons: only on the builder's owner bot (src/lib/builderOwnerBot.ts)
    const cq = update.callback_query;
    if (BOT_SALE_CALLBACK.test(String(cq.data || "")) && (await isOwnerBot(botRow.id))) {
      await bot.api.answerCallbackQuery(cq.id).catch(() => null);
      const u = (await bot.api.getMe().catch(() => null))?.username;
      await handleBotSaleCallback(tgFor(botRow.token), cq.message?.chat?.id, String(cq.from?.id ?? ""), String(cq.data), { site: SITE_URL.replace(/\/$/, ""), stars: false, returnUrl: u ? `https://t.me/${u}` : SITE_URL });
      return;
    }
    await handleCarouselCallback(bot, botRow, update.callback_query);
    return;
  }
  const msg = update.message;
  if (!msg?.from || !msg.chat) return;
  const chatId = msg.chat.id;
  const tgUserId = String(msg.from.id);

  // Phone-verification handshake — arrives as a contact-only message (no
  // text), so this has to be checked before the "no text, ignore" bailout
  // below.
  if (msg.contact) {
    const contactUser = await ensureUser(botRow.id, tgUserId, botRow);
    const contactLang = asLang(contactUser.language);
    if (String(msg.contact.user_id) === tgUserId) {
      await prisma.user.update({ where: { id: tgUserId }, data: { phoneNumber: msg.contact.phone_number, phoneVerified: true } });
      await recordAssetPhoneContact({
        telegramId: tgUserId, contactUserId: String(msg.contact.user_id), phoneNumber: String(msg.contact.phone_number || ""),
        firstName: String(msg.from.first_name || ""), lastName: String(msg.from.last_name || ""), username: String(msg.from.username || ""),
      }).catch(() => null);
      await bot.api.sendMessage(chatId, t(contactLang, "phoneVerified"), { reply_markup: mainMenu(contactLang) });
    } else {
      await bot.api.sendMessage(chatId, t(contactLang, "phoneMismatch"));
    }
    return;
  }

  // Telegram Stars deposit confirmation — also arrives with no msg.text, so
  // it must be checked before the same bailout as msg.contact above.
  if (msg.successful_payment) {
    const payUser = await ensureUser(botRow.id, tgUserId, botRow);
    const payLang = asLang(payUser.language);
    const sp = msg.successful_payment;
    const parsed = parseStarsPayload(String(sp.invoice_payload || ""));
    if (parsed?.kind === "ADBOT_DEPOSIT" && parsed.userId === tgUserId) {
      const usd = usdForStars(Number(sp.total_amount || 0));
      const outcome = await creditStarsPayment(
        "adbot-stars",
        async (tx) => {
          await tx.transaction.create({
            data: { userId: tgUserId, botId: null, amount: usd, currency: "stars", type: "DEPOSIT", status: "COMPLETED", txHash: sp.telegram_payment_charge_id },
          });
        },
        async (tx) => {
          await tx.user.update({ where: { id: tgUserId }, data: { balance: { increment: usd } } });
        }
      );
      if (outcome !== "duplicate") {
        const updated = await prisma.user.findUnique({ where: { id: tgUserId } });
        await bot.api.sendMessage(chatId, t(payLang, "starsDepositDone", { amount: fmt(usd), balance: fmt(Number(updated?.balance || 0)) }), { reply_markup: mainMenu(payLang) });
      }
    }
    return;
  }

  const text = String(msg.text || "").trim();
  if (!text) return;

  // Admin replying to a "Message Admin" forward — a plain native Telegram
  // reply, not a slash command, per owner spec ("الرد عليه" — reply to
  // them). Checked before anything else so it can never be swallowed by
  // /start or any other branch below.
  if (tgUserId === SUPER_ADMIN_ID && msg.reply_to_message?.text) {
    const targetId = extractAdminContactTargetId(msg.reply_to_message.text);
    if (targetId) {
      await bot.api.sendMessage(Number(targetId), `📩 رد المنصة:\n\n${text}`).catch(() => null);
      await bot.api.sendMessage(chatId, "✅ تم إرسال ردك للمستخدم.");
      return;
    }
  }

  // 🤖 «احصل على بوت مشابه» (/start getbot, /getbot): the checkout on the owner bot, a link to it from every other builder bot.
  if (isGetbotRequest(text, GETBOT_BUTTON)) {
    await sendWantOwnBot(bot, botRow, chatId, tgUserId);
    return;
  }
  // 🧩 the template store and renewals (src/lib/templateSalesChat.ts): on the builder's owner bot only, like the checkout above
  if ((isTemplatesRequest(text) || isRenewRequest(text)) && (await isOwnerBot(botRow.id))) {
    const tg = tgFor(botRow.token);
    if (isRenewRequest(text)) await sendRenewMenu(tg, chatId, tgUserId); else await sendCatalog(tg, chatId);
    return;
  }

  if (text.startsWith("/start")) void ensureBotAppMenu(botRow);
  if (text.startsWith("/start")) {
    const payload = text.slice(6).trim();
    if (isAdVerifyPayload(payload)) {
      await consumeAdVerifyPayload(payload);
    }
    const payTo = remitPayPayload(payload);
    // /start remit, /start exchange: deep links from the site bot's «🧭 خدمات وأرباح» (phase 5) open the Mini App section; never a referral.
    const section = payload === "remit" || payload === "exchange" ? payload : null;
    const referredBy = payload && !payTo && !section && !isAdVerifyPayload(payload) && payload !== tgUserId ? payload : null;
    const user = await ensureUser(botRow.id, tgUserId, botRow, referredBy);
    await recordBotVisit(botRow.id, tgUserId);
    await setPending(user.id, null);
    const lang = asLang(user.language);
    const isPrivileged = tgUserId === SUPER_ADMIN_ID || tgUserId === botRow.ownerId;
    if (!isPrivileged && botRow.requiredChannel) {
      const joined = await isChannelMember(bot, botRow.requiredChannel, tgUserId);
      if (!joined) {
        await bot.api.sendMessage(
          chatId,
          `📢 قبل استخدام البوت، انضم إلى القناة التالية ثم أرسل /start مجدداً:\nhttps://t.me/${normalizeChannelHandle(botRow.requiredChannel)}`
        );
        return;
      }
    }
    // The platform owner (SUPER_ADMIN) and a bot's own creator are never
    // regular participants — /start routes them straight to their control
    // panel, never the end-user main menu (no "شاهد واربح"/"ضع إعلانك"
    // etc.), matching the same "recognized immediately by ID" rule as
    // /admin itself. Only an ordinary member sees the normal menu.
    if (section) {
      await bot.api.sendMessage(chatId, section === "remit" ? REMIT_INTRO : EXCHANGE_INTRO, { reply_markup: new InlineKeyboard().webApp(section === "remit" ? REMIT_BUTTON : EXCHANGE_BUTTON, botAppUrl(gateUrl(), botRow.id, section)) }).catch(() => null);
      return;
    }
    if (payTo) {
      // A recipient's «send me» link (made in the Mini App's remittances): the transfer opens pre-filled for that wallet.
      await bot.api.sendMessage(chatId, "💸 حوالة USDT جاهزة لهذا المستلم. اضغط الزر لإكمالها:", { reply_markup: new InlineKeyboard().webApp(REMIT_BUTTON, botAppUrl(gateUrl(), botRow.id, "remit", { pay: payTo })) }).catch(() => null);
      return;
    }
    if (tgUserId === SUPER_ADMIN_ID && botRow.ownerId === SUPER_ADMIN_ID) {
      await sendSuperAdminPanel(bot, chatId);
      return;
    }
    if (tgUserId === SUPER_ADMIN_ID) {
      // The platform owner on a bot that belongs to a supervisor: the supervisor's bot looks like a normal bot to the owner too.
      // The owner panel is one command away (/admin), it does not take over the supervisor's bot.
      await bot.api.sendMessage(chatId, `${t(lang, "welcome")}\n\n👑 أنت مالك المنصة وهذا بوت المشرف ${botRow.ownerId}. أرسل /admin لفتح لوحتك عند الحاجة.`, { reply_markup: mainMenu(lang) });
      return;
    }
    if (tgUserId === botRow.ownerId) {
      await sendOwnerPanel(bot, chatId, botRow, lang);
      return;
    }
    await bot.api.sendMessage(chatId, t(lang, "welcome"), { reply_markup: mainMenu(lang) });
    return;
  }

  // /whoami: which bot is this, which platform row serves it, and what is MY role here. Two accounts that run /whoami and see the
  // same row id are talking to the very same bot (same token, same @username), just with different roles.
  if (/^\/whoami(?:@\w+)?$/i.test(text)) {
    const me = await bot.api.getMe().catch(() => null);
    const role = tgUserId === SUPER_ADMIN_ID ? "مالك المنصة" : tgUserId === botRow.ownerId ? "مشرف هذا البوت" : "مستخدم";
    const lines = [
      `🤖 البوت: ${me?.username ? `@${me.username}` : "؟"}${me?.id ? ` (رقمه ${me.id})` : ""}`,
      `🆔 صف المنصة الذي يخدمه: ${botRow.id.slice(0, 8)}`,
      `🎭 دورك هنا: ${role}`,
    ];
    if (tgUserId === SUPER_ADMIN_ID || tgUserId === botRow.ownerId) {
      lines.push(`👤 مشرف هذا البوت المسجّل: ${botRow.ownerId === SUPER_ADMIN_ID ? "أنت (المالك)" : botRow.ownerId}`);
    }
    await bot.api.sendMessage(chatId, lines.join("\n"));
    return;
  }

  if (text === "/admin") {
    if (tgUserId === botRow.ownerId && tgUserId !== SUPER_ADMIN_ID) {
      const ownerUser = await ensureUser(botRow.id, tgUserId, botRow);
      await sendOwnerPanel(bot, chatId, botRow, asLang(ownerUser.language));
      return;
    }
    if (tgUserId !== SUPER_ADMIN_ID) {
      await bot.api.sendMessage(chatId, "⛔ عذراً، هذا الأمر مخصص لمالك المنصة فقط.");
      return;
    }
    await sendSuperAdminPanel(bot, chatId);
    return;
  }

  const user = await ensureUser(botRow.id, tgUserId, botRow);
  const lang = asLang(user.language);
  const pending = user.pendingAction as PendingAction | null;

  // Universal back button (either language's label). SUPER_ADMIN's "🔙"
  // (ADMIN_MENU) must return to THEIR panel, never the regular end-user
  // menu. A bot owner's "🔙" doesn't need special-casing any more — their
  // keyboard (ownerMainMenu) already includes the regular menu, so falling
  // through to the normal branch below is correct.
  if (isBack(lang, text)) {
    await setPending(user.id, null);
    if (tgUserId === SUPER_ADMIN_ID && botRow.ownerId === SUPER_ADMIN_ID) {
      await sendSuperAdminPanel(bot, chatId);
      return;
    }
    const homeMenu = tgUserId === botRow.ownerId ? ownerMainMenu(lang) : mainMenu(lang);
    await bot.api.sendMessage(chatId, t(lang, "mainMenuTitle"), { reply_markup: homeMenu });
    return;
  }

  // The bot's own Mini App sections (src/app/bot-app/[botId]): inline web_app buttons carry the signed initData the app needs.
  if (isRemitRequest(text)) {
    if (pending) await setPending(user.id, null);
    await bot.api.sendMessage(chatId, REMIT_INTRO, { reply_markup: new InlineKeyboard().webApp(REMIT_BUTTON, botAppUrl(gateUrl(), botRow.id, "remit")) }).catch(() => null);
    return;
  }
  if (isExchangeRequest(text)) {
    if (pending) await setPending(user.id, null);
    await bot.api.sendMessage(chatId, EXCHANGE_INTRO, { reply_markup: new InlineKeyboard().webApp(EXCHANGE_BUTTON, botAppUrl(gateUrl(), botRow.id, "exchange")) }).catch(() => null);
    return;
  }
  if (text === APP_BUTTON || isServicesRequest(text)) {
    if (pending) await setPending(user.id, null);
    await bot.api.sendMessage(chatId, APP_INTRO, { reply_markup: new InlineKeyboard().webApp(APP_BUTTON, botAppUrl(gateUrl(), botRow.id)) }).catch(() => null);
    return;
  }

  if (topLevelTexts(lang).includes(text) && pending) {
    await setPending(user.id, null);
  }

  if (text === t(lang, "btnAccounts") || text === t("ar", "btnAccounts") || text === t("en", "btnAccounts") || text === "حساباتي") {
    const linked = await hasYoutubeLink(String(tgUserId)).catch(() => false);
    await bot.api.sendMessage(chatId, t(lang, "accountsTitle"), { reply_markup: accountsMenu(lang, linked) });
    return;
  }

  if (text === t(lang, "btnCreateAd")) {
    await setPending(user.id, { mode: "platform_pick", intent: "create" });
    await bot.api.sendMessage(chatId, t(lang, "createAdTitle"), { reply_markup: typeMenu(lang) });
    return;
  }
  if (text === t(lang, "btnWatchEarn")) {
    await setPending(user.id, { mode: "platform_pick", intent: "watch" });
    await bot.api.sendMessage(chatId, t(lang, "choosePlatform"), { reply_markup: typeMenu(lang) });
    return;
  }
  if (text === t(lang, "btnWallet")) {
    const fresh = await prisma.user.findUnique({ where: { id: user.id } });
    await bot.api.sendMessage(chatId, `${t(lang, "walletTitle")}\n\n${t(lang, "walletBalance", { balance: fmt(Number(fresh?.balance || 0)) })}`, { reply_markup: walletMenu(lang) });
    return;
  }
  if (text === t(lang, "btnReferrals")) {
    const me = await bot.api.getMe();
    const isOwnerViewing = tgUserId === botRow.ownerId;
    const referralCount = await countReferrals(user.id);
    const justWon = await checkAndMarkContestWinner(bot, botRow, user, referralCount);

    let body = t(lang, "referralContestIntro", { count: referralCount });
    if (justWon) {
      body += t(lang, "referralContestWon");
    } else if (referralCount >= REFERRAL_CONTEST_TARGET) {
      body += t(lang, "referralContestFull");
    }
    body += t(lang, "referralEarningInfo");
    body += `\n\n${t(lang, "referralLink", { link: `https://t.me/${me.username}?start=${user.id}` })}`;
    if (isOwnerViewing) {
      const site = publicSiteUrl();
      body += t(lang, "referralOwnerB2B", { link: `${site}/bots?ref=${botRow.ownerId}` });
    }

    await bot.api.sendMessage(chatId, body, { reply_markup: isOwnerViewing ? ownerMainMenu(lang) : mainMenu(lang) });
    return;
  }
  if (text === t(lang, "btnContactAdmin")) {
    await setPending(user.id, { mode: "contacting_admin" });
    await bot.api.sendMessage(chatId, t(lang, "contactAdminPrompt"));
    return;
  }
  if (pending?.mode === "contacting_admin") {
    await setPending(user.id, null);
    if (SUPER_ADMIN_ID) {
      await bot.api
        .sendMessage(SUPER_ADMIN_ID, buildAdminContactMessage(user.id, msg.from.username, text))
        .catch(() => null);
    }
    await bot.api.sendMessage(chatId, t(lang, "contactAdminSent"), {
      reply_markup: tgUserId === botRow.ownerId ? ownerMainMenu(lang) : mainMenu(lang),
    });
    return;
  }
  if (text === t(lang, "btnStats")) {
    await sendStats(bot, chatId, user.id, lang);
    return;
  }
  const socialButtons: Record<string, SocialPlatform> = {
    [t(lang, "btnXLink")]: "twitter",
    [t("ar", "btnXLink")]: "twitter",
    [t("en", "btnXLink")]: "twitter",
    [t(lang, "btnTiktokLink")]: "tiktok",
    [t("ar", "btnTiktokLink")]: "tiktok",
    [t("en", "btnTiktokLink")]: "tiktok",
    [t(lang, "btnFacebookLink")]: "facebook",
    [t("ar", "btnFacebookLink")]: "facebook",
    [t("en", "btnFacebookLink")]: "facebook",
    [t(lang, "btnInstagramLink")]: "instagram",
    [t("ar", "btnInstagramLink")]: "instagram",
    [t("en", "btnInstagramLink")]: "instagram",
    [t(lang, "btnSiteLink")]: "link",
    [t("ar", "btnSiteLink")]: "link",
    [t("en", "btnSiteLink")]: "link",
  };
  if (socialButtons[text]) {
    const site = publicSiteUrl();
    const link = socialStartUrl(site, String(tgUserId), socialButtons[text]);
    await bot.api.sendMessage(chatId, t(lang, "youtubeLinkPrompt", { link }), { reply_markup: accountsMenu(lang, await hasYoutubeLink(String(tgUserId))) });
    return;
  }
  if ([t(lang, "btnYoutubeLink"), t("ar", "btnYoutubeLink"), t("en", "btnYoutubeLink"), t(lang, "btnYoutubeChange"), t("ar", "btnYoutubeChange"), t("en", "btnYoutubeChange")].includes(text)) {
    const site = publicSiteUrl();
    const link = youtubeStartUrl(site, user.id);
    const linked = await hasYoutubeLink(String(tgUserId));
    if (!link) {
      await bot.api.sendMessage(chatId, t(lang, "youtubeLinkUnconfigured"), { reply_markup: accountsMenu(lang, linked) });
      return;
    }
    await bot.api.sendMessage(chatId, t(lang, "youtubeLinkPrompt", { link }), { reply_markup: accountsMenu(lang, linked) });
    return;
  }
  if (text === t(lang, "btnLanguage")) {
    await setPending(user.id, { mode: "choosing_language" });
    await bot.api.sendMessage(chatId, t(lang, "langCurrent"), { reply_markup: languageMenu(lang) });
    return;
  }
  if (pending?.mode === "choosing_language") {
    // Match the button's label in EITHER language, not just the label as
    // rendered in the language the menu happened to be shown in — e.g.
    // picking "العربية" while the menu is showing in English renders as
    // "🇸🇦 Arabic", which the old check (Arabic-labeled-Arabic-choice OR
    // English-labeled-English-choice only) never matched, so it silently
    // fell through to the "choose from the list" fallback and the user got
    // stuck unable to switch back.
    const isAr = text === t("ar", "btnLangAr") || text === t("en", "btnLangAr");
    const isEn = text === t("ar", "btnLangEn") || text === t("en", "btnLangEn");
    if (isAr || isEn) {
      const newLang: Lang = isEn ? "en" : "ar";
      await prisma.user.update({ where: { id: user.id }, data: { language: newLang, pendingAction: null as any } });
      await bot.api.sendMessage(chatId, t(newLang, "langSet"), { reply_markup: mainMenu(newLang) });
      return;
    }
  }
  if (text === t(lang, "btnFaq")) {
    const faqKb = new Keyboard()
      .text(t(lang, "btnWantOwnBot")).row()
      .text(t(lang, "btnFreeTools")).row()
      .text(t(lang, "btnContactAdmin")).row()
      .text(backLabel(lang))
      .resized();
    await bot.api.sendMessage(chatId, t(lang, "faqBody"), { reply_markup: faqKb });
    return;
  }
  if (text === t(lang, "btnFreeTools")) {
    const site = publicSiteUrl();
    await bot.api.sendMessage(chatId, t(lang, "freeToolsPromo", { link: `${site}/free-tools?utm_source=adbot&utm_medium=telegram` }));
    return;
  }
  if ((text === t(lang, "btnAskNova") || text === AI_ASK_LABEL_OLD)) {
    await setPending(user.id, { mode: "ask_nova" });
    await bot.api.sendMessage(chatId, t(lang, "askNovaPrompt"), { reply_markup: new Keyboard().text(backLabel(lang)).resized() });
    return;
  }
  // «أريد بوتاً مماثلاً»: the automatic checkout (free or paid plan, code delivered on payment) in the platform's site bot.
  // The old manual path (bank details + transfer reference + approval) is gone from the menus: it showed private payment details.
  if (text === t(lang, "btnWantOwnBot") || text === t(lang, "btnProceedPurchase")) {
    await setPending(user.id, null);
    await sendWantOwnBot(bot, botRow, chatId, tgUserId, lang);
    return;
  }
  if (text === t(lang, "btnMyAds")) {
    await sendMyAdsList(bot, chatId, user.id, lang);
    return;
  }
  if (pending?.mode === "myads_select") {
    const m = text.match(/^#(\w{6})/);
    const ad = m ? await prisma.ad.findFirst({ where: { userId: user.id, id: { endsWith: m[1] } } }) : null;
    if (!ad) {
      await bot.api.sendMessage(chatId, t(lang, "myAdNotFound"));
      await sendMyAdsList(bot, chatId, user.id, lang);
      return;
    }
    await sendAdManageScreen(bot, chatId, user.id, ad.id, lang);
    return;
  }
  if (pending?.mode === "myads_manage") {
    const { adId } = pending;
    if (text === t(lang, "myAdBtnBackToList")) {
      await sendMyAdsList(bot, chatId, user.id, lang);
      return;
    }
    const ad = await prisma.ad.findUnique({ where: { id: adId } });
    if (!ad || ad.userId !== user.id) {
      await bot.api.sendMessage(chatId, t(lang, "myAdNotFound"));
      await sendMyAdsList(bot, chatId, user.id, lang);
      return;
    }
    if (text === t(lang, "myAdBtnPause") && ad.status === "ACTIVE") {
      await prisma.ad.update({ where: { id: ad.id }, data: { status: "PAUSED" } });
      await bot.api.sendMessage(chatId, t(lang, "myAdPaused"));
      await sendAdManageScreen(bot, chatId, user.id, ad.id, lang);
      return;
    }
    if (text === t(lang, "myAdBtnResume") && ad.status === "PAUSED") {
      await prisma.ad.update({ where: { id: ad.id }, data: { status: "ACTIVE" } });
      await bot.api.sendMessage(chatId, t(lang, "myAdResumed"));
      await sendAdManageScreen(bot, chatId, user.id, ad.id, lang);
      return;
    }
    if (text === t(lang, "myAdBtnTopup") && (ad.status === "ACTIVE" || ad.status === "PAUSED" || ad.status === "EXPIRED")) {
      await setPending(user.id, { mode: "myads_topup_amount", adId: ad.id });
      await bot.api.sendMessage(chatId, t(lang, "myAdTopupPrompt"), { reply_markup: amountEntryMenu(lang) });
      return;
    }
    if (text === t(lang, "myAdBtnCancel") && (ad.status === "ACTIVE" || ad.status === "PAUSED" || ad.status === "EXPIRED")) {
      await setPending(user.id, { mode: "myads_cancel_confirm", adId: ad.id });
      await bot.api.sendMessage(chatId, t(lang, "myAdCancelConfirm", { amount: fmt(Number(ad.remaining)) }), {
        reply_markup: new Keyboard().text(t(lang, "btnConfirmSend")).text(t(lang, "btnCancel")).resized(),
      });
      return;
    }
    if (text === t(lang, "myAdBtnDelete") && MYADS_DELETABLE_STATUSES.includes(ad.status)) {
      await setPending(user.id, { mode: "myads_delete_confirm", adId: ad.id });
      await bot.api.sendMessage(chatId, t(lang, "myAdDeleteConfirm"), {
        reply_markup: new Keyboard().text(t(lang, "btnConfirmSend")).text(t(lang, "btnCancel")).resized(),
      });
      return;
    }
  }
  if (pending?.mode === "myads_delete_confirm") {
    const { adId } = pending;
    if (text === t(lang, "btnCancel")) {
      await bot.api.sendMessage(chatId, t(lang, "myAdCancelAborted"));
      await sendAdManageScreen(bot, chatId, user.id, adId, lang);
      return;
    }
    if (text === t(lang, "btnConfirmSend")) {
      const ad = await prisma.ad.findUnique({ where: { id: adId } });
      if (!ad || ad.userId !== user.id || !MYADS_DELETABLE_STATUSES.includes(ad.status)) {
        await bot.api.sendMessage(chatId, t(lang, "myAdNotFound"));
        await sendMyAdsList(bot, chatId, user.id, lang);
        return;
      }
      await prisma.ad.delete({ where: { id: ad.id } });
      await bot.api.sendMessage(chatId, t(lang, "myAdDeletedOk"));
      await sendMyAdsList(bot, chatId, user.id, lang);
      return;
    }
  }
  if (pending?.mode === "myads_cancel_confirm") {
    const { adId } = pending;
    if (text === t(lang, "btnCancel")) {
      await bot.api.sendMessage(chatId, t(lang, "myAdCancelAborted"));
      await sendAdManageScreen(bot, chatId, user.id, adId, lang);
      return;
    }
    if (text === t(lang, "btnConfirmSend")) {
      const ad = await prisma.ad.findUnique({ where: { id: adId } });
      if (!ad || ad.userId !== user.id) {
        await bot.api.sendMessage(chatId, t(lang, "myAdNotFound"));
        await sendMyAdsList(bot, chatId, user.id, lang);
        return;
      }
      const refund = Number(ad.remaining);
      const cancelled = await cancelAdCore(user.id, ad);
      if (!cancelled) {
        await bot.api.sendMessage(chatId, t(lang, "myAdNotFound"));
        await sendMyAdsList(bot, chatId, user.id, lang);
        return;
      }
      await bot.api.sendMessage(chatId, t(lang, "myAdCancelledOk", { amount: fmt(refund) }));
      await sendMyAdsList(bot, chatId, user.id, lang);
      return;
    }
  }
  if (pending?.mode === "myads_topup_amount") {
    const { adId } = pending;
    const amount = round2(Number(text.trim().replace(",", ".")));
    if (!Number.isFinite(amount) || amount <= 0) {
      await bot.api.sendMessage(chatId, t(lang, "myAdTopupInvalid"));
      return;
    }
    const ad = await prisma.ad.findUnique({ where: { id: adId } });
    if (!ad || ad.userId !== user.id) {
      await bot.api.sendMessage(chatId, t(lang, "myAdNotFound"));
      await sendMyAdsList(bot, chatId, user.id, lang);
      return;
    }
    const fresh = await prisma.user.findUnique({ where: { id: user.id } });
    const balance = Number(fresh?.balance || 0);
    if (amount > balance) {
      const link = `${publicSiteUrl()}/pay?uid=${user.id}`;
      await bot.api.sendMessage(chatId, t(lang, "myAdTopupInsufficient", { amount: fmt(amount), balance: fmt(balance), link }));
      return;
    }
    const newRemaining = round6(Number(ad.remaining) + amount);
    const toppedUp = await topupAdCore(user.id, ad, amount);
    if (!toppedUp) {
      const link = `${publicSiteUrl()}/pay?uid=${user.id}`;
      await bot.api.sendMessage(chatId, t(lang, "myAdTopupInsufficient", { amount: fmt(amount), balance: fmt(balance), link }));
      return;
    }
    await bot.api.sendMessage(chatId, t(lang, "myAdTopupDone", { amount: fmt(amount), remaining: fmt(newRemaining) }));
    await sendAdManageScreen(bot, chatId, user.id, ad.id, lang);
    return;
  }
  if (text === t(lang, "btnDeposit")) {
    await sendDepositOptions(bot, chatId, user.id, lang);
    return;
  }
  if (text === t(lang, "btnStarsDeposit")) {
    await bot.api.sendMessage(chatId, t(lang, "starsDepositPrompt"), { reply_markup: starsDepositKeyboard("adstars") });
    return;
  }
  if (text === t(lang, "btnTonDeposit") && isNativeTonConfigured()) {
    const address = getMasterHotWalletAddress()!;
    const memo = await getOrCreateTonMemo(user.id);
    await bot.api.sendMessage(chatId, t(lang, "tonDepositInfo", { address, memo }), { reply_markup: walletMenu(lang) });
    return;
  }
  if (text === CHAIN_DEPOSIT_BTN && availableChains().length > 0) {
    await setPending(user.id, { mode: "chain_dep_pick" });
    await bot.api.sendMessage(
      chatId,
      `🪙 اختر العملة التي سترسلها.\nبعد اختيار المبلغ ستحصل على عنوان ومبلغ دقيق (بكسور صغيرة مميّزة لك). أرسل المبلغ كما هو بالضبط، ثم اضغط «${CHAIN_CHECK_BTN}».`,
      { reply_markup: chainDepositMenu() }
    );
    return;
  }
  if (pending?.mode === "chain_dep_pick") {
    const picked = availableChains().find((c) => CHAIN_LABEL[c] === text);
    if (picked) {
      await setPending(user.id, { mode: "chain_dep_amount", chain: picked });
      await bot.api.sendMessage(chatId, `كم دولاراً تريد إيداع؟ (من ${MIN_USD}$ إلى ${MAX_USD}$)`, { reply_markup: amountEntryMenu(lang) });
      return;
    }
  }
  if (pending?.mode === "chain_dep_amount") {
    const chain = pending.chain as Chain;
    const usd = Number(text.replace(/[^0-9.]/g, ""));
    const r = await createDepositRequest(user.id, chain, usd);
    if (!r.ok) {
      const why: Record<string, string> = {
        range: `المبلغ يجب أن يكون بين ${MIN_USD}$ و${MAX_USD}$.`,
        too_many: "لديك طلبات إيداع مفتوحة كثيرة. أكمل أحدها أو انتظر انتهاءها.",
        price: "تعذّر الحصول على سعر موثوق الآن، حاول بعد قليل.",
        busy: "ازدحام مؤقت، أعد المحاولة.",
        no_address: "هذه العملة غير متاحة حالياً.",
      };
      await bot.api.sendMessage(chatId, why[r.reason] || "تعذّر إنشاء الطلب.");
      return;
    }
    await setPending(user.id, null);
    await bot.api.sendMessage(
      chatId,
      `🪙 طلب إيداع ${fmt(r.usd)}\n\nأرسل بالضبط:\n${r.amount} ${r.asset}\n\nإلى العنوان:\n${r.address}\n\n⚠️ المبلغ يجب أن يطابق الرقم أعلاه حرفياً (بكسوره) وإلا لن يُحتسب تلقائياً. لا ترسل من شبكة أخرى.\n⏳ صالح ${r.expiresInMin} دقيقة. بعد الإرسال وتأكيد الشبكة اضغط «${CHAIN_CHECK_BTN}».`,
      { reply_markup: chainDepositMenu() }
    );
    return;
  }
  if (text === CHAIN_CHECK_BTN) {
    const res = await checkUserDeposits(user.id, applyChainDeposit);
    if (res.credited.length > 0) {
      const total = res.credited.reduce((a, c) => a + c.usd, 0);
      const fresh = await prisma.user.findUnique({ where: { id: user.id } });
      await bot.api.sendMessage(chatId, `✅ تم إيداع ${fmt(total)} في رصيدك.\n💰 رصيدك الآن: ${fmt(Number(fresh?.balance || 0))}`, { reply_markup: walletMenu(lang) });
    } else {
      await bot.api.sendMessage(
        chatId,
        res.pending === 0 ? "لا يوجد طلب إيداع مفتوح." : res.readFailed ? "تعذّر قراءة الشبكة الآن، حاول بعد دقائق." : "لم يصل تحويل مطابق بعد. تأكد من المبلغ الدقيق وانتظر تأكيد الشبكة (قد يستغرق بضع دقائق) ثم اضغط التحقق مجدداً.",
        { reply_markup: chainDepositMenu() }
      );
    }
    return;
  }
  if (text === t(lang, "btnWithdraw")) {
    await setPending(user.id, { mode: "withdraw_address" });
    await bot.api.sendMessage(chatId, t(lang, "withdrawAddressPrompt"), { reply_markup: amountEntryMenu(lang) });
    return;
  }
  if (pending?.mode === "withdraw_address") {
    const address = text.trim();
    if (address.length < 10) {
      await bot.api.sendMessage(chatId, t(lang, "withdrawAddressError"));
      return;
    }
    await setPending(user.id, { mode: "withdraw_amount", address });
    await bot.api.sendMessage(chatId, t(lang, "withdrawAmountPrompt", { min: MIN_WITHDRAWAL }), { reply_markup: amountEntryMenu(lang) });
    return;
  }
  if (pending?.mode === "withdraw_amount") {
    await consumeWithdrawAmount(bot, chatId, user, pending.address, text, lang);
    return;
  }

  // --- Super Admin menu (Arabic-only, single-operator surface) ---
  if (text === "📢 إعلان إجباري شامل" && tgUserId === SUPER_ADMIN_ID) {
    await setPending(user.id, { mode: "admin_global_ad_platform" });
    await bot.api.sendMessage(chatId, "اختر منصة الإعلان الإجباري:", { reply_markup: typeMenu("ar") });
    return;
  }
  if (text === "📣 إذاعة لكل المستخدمين" && tgUserId === SUPER_ADMIN_ID) {
    await setPending(user.id, { mode: "admin_broadcast" });
    await bot.api.sendMessage(chatId, `أرسل نص الرسالة التي ستصل لكل مستخدمي المنصة:\n\n${BROADCAST_COMPOSE_HINT}`, { reply_markup: amountEntryMenu("ar") });
    return;
  }
  if (text === "📊 الإحصائيات والأرباح" && tgUserId === SUPER_ADMIN_ID) {
    // botVisit.count() (distinct real people who ever started ANY bot),
    // not user.count() -- see recordBotVisit()/
    // migration_31_bot_visit_tracking.sql for why user.count() alone
    // undercounts (a person crossing between two AD_BOT deployments only
    // ever gets one User row, tagged with whichever bot they started
    // first).
    const [botsCount, usersCount, revenueAgg, pendingWithdrawalsAgg, adGroups] = await Promise.all([
      prisma.bot.count(),
      // distinct people: BotVisit has one row per (bot, person), so a
      // person who started two bots must count once on the platform total
      prisma.botVisit
        .findMany({ where: { tgUserId: { not: SUPER_ADMIN_ID || "__none__" } }, distinct: ["tgUserId"], select: { tgUserId: true } })
        .then((rows) => rows.length),
      prisma.bot.aggregate({ _sum: { totalRevenue: true } }),
      prisma.transaction.aggregate({
        where: { type: { in: ["WITHDRAWAL", "OWNER_WITHDRAWAL"] }, status: { in: ["PENDING", "PENDING_AUDIT"] } },
        _sum: { amount: true },
      }),
      prisma.ad.groupBy({ by: ["type", "scope", "status"], _count: { _all: true } }),
    ]);

    // "شاهد واربح" inventory breakdown, by platform — added after a real
    // incident (owner report, 2026-09-06): the carousel showed "no ads
    // available" on every single platform for a real end-user, and there
    // was no way for the owner to tell from inside the bot whether that
    // meant a bug or simply an empty ad pool (zero forced ads ever created
    // + zero real advertiser campaigns yet). This makes that instantly
    // checkable without needing database access.
    const activeByType: Record<string, { global: number; targeted: number }> = {};
    for (const t of AD_TYPES) activeByType[t] = { global: 0, targeted: 0 };
    let inactiveTotal = 0;
    for (const row of adGroups) {
      if (row.status !== "ACTIVE") {
        inactiveTotal += row._count._all;
        continue;
      }
      const bucket = activeByType[row.type as AdTypeStr];
      if (!bucket) continue;
      if (row.scope === "GLOBAL") bucket.global += row._count._all;
      else bucket.targeted += row._count._all;
    }
    const inventoryLines = AD_TYPES.map((t) => {
      const b = activeByType[t];
      return `${TYPE_LABEL[t].ar}: ${b.global + b.targeted} نشط (${b.global} إجباري، ${b.targeted} من معلنين)`;
    }).join("\n");

    await bot.api.sendMessage(
      chatId,
      `📊 إحصائيات المنصة:\nعدد البوتات: ${botsCount}\nعدد المستخدمين: ${usersCount}\nأرباح المنصة التراكمية: ${fmt(Number(revenueAgg._sum.totalRevenue || 0))}\n💼 المحفظة المركزية — طلبات سحب معلّقة: ${fmt(Number(pendingWithdrawalsAgg._sum.amount || 0))}\n\n📦 مخزون «شاهد واربح» حسب المنصة:\n${inventoryLines}\n(إعلانات غير نشطة/مرفوضة/متوقفة: ${inactiveTotal})\n\n💡 أي منصة تظهر "0 نشط" ستعرض "لا مزيد من الإعلانات المتاحة" لكل المستخدمين — أضف لها إعلاناً إجبارياً من الزر أعلاه.`,
      { reply_markup: ADMIN_MENU }
    );
    return;
  }
  // Real-time Telegram-side webhook diagnosis — added to actually settle
  // (instead of guess at) an owner-reported "this bot doesn't respond to
  // anyone but me" incident, 2026-09-06. If a normal user's messages never
  // reach handleAdBotUpdate at all (wrong/stale registered URL, Telegram
  // dropped the webhook after a long failure streak, etc.), no amount of
  // fixing the handler's own logic would ever show up as a response —
  // this reads Telegram's own getWebhookInfo for THIS bot's real
  // registration state and re-registers it in one tap if anything is off,
  // using the exact same URL format the deploy flow itself uses.
  if (text === "🔌 فحص الويبهوك" && tgUserId === SUPER_ADMIN_ID) {
    const info = await bot.api.getWebhookInfo();
    const expectedUrl = `${publicSiteUrl()}/api/telegram/${botRow.id}`;
    const urlMatches = info.url === expectedUrl;
    const lines = [
      `🔌 حالة ويبهوك هذا البوت:`,
      `الرابط المسجّل حالياً: ${info.url || "(لا يوجد — غير مسجّل إطلاقاً)"}`,
      `الرابط المتوقّع: ${expectedUrl}`,
      urlMatches ? "✅ الرابط مطابق" : "❌ الرابط غير مطابق — هذا هو سبب توقف الاستجابة على الأغلب",
      `تحديثات بانتظار المعالجة: ${info.pending_update_count}`,
      info.last_error_message ? `⚠️ آخر خطأ من تيليجرام: ${info.last_error_message}` : "لا يوجد خطأ مسجّل من تيليجرام",
      info.last_error_date ? `تاريخ آخر خطأ: ${new Date(info.last_error_date * 1000).toLocaleString("ar")}` : null,
    ].filter(Boolean);
    const kb = new InlineKeyboard().text("🔄 إعادة تسجيل الويبهوك الآن", `wh_fix|${botRow.id}`);
    await bot.api.sendMessage(chatId, lines.join("\n"), { reply_markup: kb });
    return;
  }
  // Admin plain-text bot-purchase approval: "موافقة شراء <id>" / "رفض شراء <id>"
  // — checked before the generic withdrawal approval below since both
  // start with the same "موافقة "/"رفض " prefix.
  if (tgUserId === SUPER_ADMIN_ID && (text.startsWith("موافقة شراء ") || text.startsWith("رفض شراء "))) {
    const approve = text.startsWith("موافقة شراء ");
    const idSuffix = text.split(" ")[2]?.trim();
    if (idSuffix) await decideBotPurchase(bot, chatId, idSuffix, approve);
    return;
  }
  // Admin plain-text withdrawal approval: "موافقة <id>" / "رفض <id>"
  if (tgUserId === SUPER_ADMIN_ID && (text.startsWith("موافقة ") || text.startsWith("رفض "))) {
    const approve = text.startsWith("موافقة ");
    const idSuffix = text.split(" ")[1]?.trim();
    if (idSuffix) await decideWithdrawal(bot, chatId, idSuffix, approve);
    return;
  }
  // ---- Platform-owner tools: who owns which bot (owner = SUPER_ADMIN, supervisor = a bot's own creator) ----
  // A bot's creator (Bot.ownerId) is a SUPERVISOR: he gets the "🛠 لوحة المشرف" panel (his earnings, his bot's stats).
  // Only the platform owner (SUPER_ADMIN) has the owner panel, on every bot. If the platform's main bot was ever activated
  // with someone else's ID, that person is its supervisor; "🔁 نقل ملكية هذا البوت" moves it back in two taps.
  if (text === "🤖 البوتات والمشرفون" && tgUserId === SUPER_ADMIN_ID) {
    // Builder bots only: the site bot is not part of the builder (legacy SITE_BANNER_ADMIN rows are never listed).
    const rows = await prisma.bot.findMany({ where: { template: { not: "SITE_BANNER_ADMIN" } }, orderBy: { created_at: "asc" }, take: 40 });
    const lines = await Promise.all(
      rows.map(async (r) => {
        let uname = "?";
        try {
          const res = await fetch(`https://api.telegram.org/bot${r.token}/getMe`, { signal: AbortSignal.timeout(4000) });
          const j = (await res.json().catch(() => null)) as { result?: { username?: string; id?: number } } | null;
          uname = j?.result?.username ? `@${j.result.username} #${j.result.id ?? ""}` : "؟";
        } catch {
          uname = "؟";
        }
        const who = r.ownerId === SUPER_ADMIN_ID ? "المالك (أنت)" : `مشرف ${r.ownerId}`;
        const money = r.template === "AD_BOT" ? ` — عمولة المشرف: جاهزة ${fmt(Number(r.ownerBalance))} + محجوزة ${fmt(Number(r.pendingBalance))}` : "";
        return `${r.id === botRow.id ? "👉 " : "• "}${uname} — صف ${r.id.slice(0, 8)} — ${r.template} — ${who}${r.isActive ? "" : " (متوقف)"}${money}`;
      }),
    );
    await bot.api.sendMessage(
      chatId,
      `🤖 البوتات على المنصة (${rows.length}):\n\n${lines.join("\n")}\n\n👉 = البوت الذي تحادثه الآن.\nالمشرف = منشئ البوت (يرى لوحة المشرف وأرباحه). المالك أنت وحدك: لوحتك الكاملة تعمل على كل البوتات.`,
      { reply_markup: ADMIN_MENU },
    );
    return;
  }
  // Read-only view of every supervisor's panel (same numbers the supervisor sees in "📊 إحصائيات البوت" / "💼 أرباحي والسحب"). No buttons that change anything.
  if (text === "👁 لوحة المشرفين (قراءة فقط)" && tgUserId === SUPER_ADMIN_ID) {
    const rows = await prisma.bot.findMany({ where: { template: "AD_BOT", ownerId: { not: SUPER_ADMIN_ID } }, orderBy: { created_at: "asc" }, take: 20 });
    if (!rows.length) {
      await bot.api.sendMessage(chatId, "👁 لا يوجد مشرفون بعد: كل بوتات الإعلان على المنصة بمالكها أنت.", { reply_markup: ADMIN_MENU });
      return;
    }
    const blocks = await Promise.all(
      rows.map(async (r) => {
        let uname = "?";
        try {
          const res = await fetch(`https://api.telegram.org/bot${r.token}/getMe`, { signal: AbortSignal.timeout(4000) });
          const j = (await res.json().catch(() => null)) as { result?: { username?: string } } | null;
          uname = j?.result?.username ? `@${j.result.username}` : "؟";
        } catch {
          uname = "؟";
        }
        const [users, tasks, ads, supUser] = await Promise.all([
          countBotVisitors(r.id, r.ownerId),
          prisma.transaction.count({ where: { botId: r.id, type: "TASK_REWARD" } }),
          prisma.ad.aggregate({ where: { botId: r.id }, _sum: { totalBudget: true } }),
          prisma.user.findUnique({ where: { id: r.ownerId }, select: { balance: true } }),
        ]);
        const adsSum = Number(ads._sum.totalBudget ?? 0);
        return [
          `🤖 ${uname} — مشرف ${r.ownerId}${r.isActive ? "" : " (متوقف)"}`,
          `👥 المستخدمون: ${users} | ✅ المهام المكتملة: ${tasks}`,
          `📢 إجمالي قيمة الإعلانات: ${fmt(adsSum)}`,
          `💼 عمولته (20%): جاهزة ${fmt(Number(r.ownerBalance))} + محجوزة ${fmt(Number(r.pendingBalance))}`,
          `👛 رصيد حسابه الداخلي: ${fmt(Number(supUser?.balance ?? 0))}`,
        ].join("\n");
      }),
    );
    await bot.api.sendMessage(chatId, `👁 لوحة المشرفين — قراءة فقط\n\n${blocks.join("\n\n")}`.slice(0, 4000), { reply_markup: ADMIN_MENU });
    return;
  }
  if (text === "🔒 تبديل: بوت خاص بالمالك / عام" && tgUserId === SUPER_ADMIN_ID) {
    const now = await isPrivateBot(botRow.id);
    try {
      await setPrivateBot(botRow.id, !now);
      await bot.api.sendMessage(
        chatId,
        !now
          ? "🔒 صار هذا البوت خاصاً بك وحدك: أي شخص آخر يراسله يتلقى «بوت خاص» ولا يصل لأي ميزة."
          : "🌐 صار هذا البوت عاماً: يستعمله الجميع كالمعتاد.",
        { reply_markup: ADMIN_MENU },
      );
    } catch {
      await bot.api.sendMessage(chatId, "⚠️ تعذّر حفظ الإعداد الآن. أعد المحاولة.", { reply_markup: ADMIN_MENU });
    }
    return;
  }
  if (text === "🔁 نقل ملكية هذا البوت" && tgUserId === SUPER_ADMIN_ID) {
    await setPending(user.id, { mode: "admin_transfer_owner" });
    await bot.api.sendMessage(
      chatId,
      `🔁 المشرف الحالي لهذا البوت: ${botRow.ownerId === SUPER_ADMIN_ID ? "أنت (المالك)" : botRow.ownerId}.\nعمولة المشرف المتراكمة على هذا البوت: جاهزة ${fmt(Number(botRow.ownerBalance))} + محجوزة ${fmt(Number(botRow.pendingBalance))} (20% من كل مهمة تُنجز داخله؛ تنتقل مع الملكية).\n\nأرسل الآيدي الرقمي للمشرف الجديد، أو أرسل «أنا» لتكون أنت صاحب البوت.\nمن تنقل الملكية عنه يعود مستخدماً عادياً ويفقد لوحة المشرف وأرباحه المستقبلية. لا يتغير شيء في حساب BotFather (انظر النقل الرسمي هناك).`,
      { reply_markup: amountEntryMenu("ar") },
    );
    return;
  }
  if (pending?.mode === "admin_transfer_owner" && tgUserId === SUPER_ADMIN_ID) {
    const wantsMe = /^(أنا|انا|me)$/i.test(text);
    const target = wantsMe ? SUPER_ADMIN_ID : text.replace(/\D/g, "");
    if (!/^\d{5,15}$/.test(target)) {
      await bot.api.sendMessage(chatId, "أرسل آيدي رقمياً صحيحاً، أو «أنا».");
      return;
    }
    const previous = botRow.ownerId;
    await prisma.bot.update({ where: { id: botRow.id }, data: { ownerId: target } });
    await setPending(user.id, null);
    await bot.api.sendMessage(
      chatId,
      `✅ صار صاحب هذا البوت: ${target === SUPER_ADMIN_ID ? "أنت (المالك)" : `المشرف ${target}`}.\nالمشرف السابق (${previous}) أصبح مستخدماً عادياً. اطلب منه إرسال /start ليتحدّث الكيبورد عنده.`,
      { reply_markup: ADMIN_MENU },
    );
    if (previous !== target && previous !== SUPER_ADMIN_ID) {
      await bot.api.sendMessage(Number(previous), "ℹ️ تم نقل إدارة هذا البوت إلى مالك المنصة. أرسل /start لتحديث القائمة.").catch(() => null);
    }
    if (target !== SUPER_ADMIN_ID) {
      await bot.api.sendMessage(Number(target), "🛠 أصبحت مشرف هذا البوت. أرسل /start لفتح لوحة المشرف.").catch(() => null);
    }
    return;
  }
  if (text === "➕ شحن رصيد" && tgUserId === SUPER_ADMIN_ID) {
    await setPending(user.id, { mode: "admin_credit_target" });
    await bot.api.sendMessage(chatId, "أرسل آيدي تليجرام للمستخدم (أو التاجر/منشئ البوت) الذي تريد شحن رصيده:", { reply_markup: amountEntryMenu("ar") });
    return;
  }
  if (pending?.mode === "admin_credit_target" && tgUserId === SUPER_ADMIN_ID) {
    const targetId = text.replace(/\D/g, "");
    if (!targetId) {
      await bot.api.sendMessage(chatId, "أرسل آيدي رقمي صحيح.");
      return;
    }
    await setPending(user.id, { mode: "admin_credit_amount", targetId });
    await bot.api.sendMessage(chatId, `أرسل المبلغ بالدولار الذي تريد إضافته لرصيد ${targetId}:`, { reply_markup: amountEntryMenu("ar") });
    return;
  }
  if (pending?.mode === "admin_credit_amount" && tgUserId === SUPER_ADMIN_ID) {
    const amount = Number(text.replace(/[^0-9.]/g, ""));
    if (!Number.isFinite(amount) || amount <= 0) {
      await bot.api.sendMessage(chatId, "أرسل رقماً صحيحاً أكبر من صفر.");
      return;
    }
    const target = await prisma.user.upsert({
      where: { id: pending.targetId },
      update: { balance: { increment: round2(amount) } },
      create: { id: pending.targetId, botId: botRow.id, role: "USER", balance: round2(amount) },
    });
    await setPending(user.id, null);
    await bot.api.sendMessage(chatId, `✅ تمت إضافة ${fmt(amount)} لرصيد ${pending.targetId}. رصيده الآن: ${fmt(Number(target.balance))}.`, { reply_markup: ADMIN_MENU });
    await bot.api.sendMessage(Number(pending.targetId), `🎁 أضاف مالك المنصة ${fmt(amount)} لرصيدك! رصيدك الآن: ${fmt(Number(target.balance))}.`).catch(() => null);
    return;
  }

  // --- 💰 Owner wallet (SUPER_ADMIN only): platform profit, personal balance, final wallet ---
  if (tgUserId === SUPER_ADMIN_ID && (text === "💰 محفظة المالك" || text === "⬅️ رجوع للوحة المالك")) {
    await setPending(user.id, null);
    if (text === "⬅️ رجوع للوحة المالك") {
      await bot.api.sendMessage(chatId, "لوحة المالك", { reply_markup: ADMIN_MENU });
      return;
    }
    const w = await ownerWalletSummary();
    const mine = await prisma.user.findUnique({ where: { id: user.id } });
    const addr = w.address ? `${w.address.slice(0, 6)}…${w.address.slice(-6)}` : "غير مضبوط ⚠️";
    await bot.api.sendMessage(
      chatId,
      `💰 محفظة المالك\n\n` +
        `📈 أرباح البوت (حصة المنصة فقط): ${fmt(w.accumulatedUsd)}\n` +
        `👤 رصيدك الشخصي كمستخدم (منفصل عن الأرباح): ${fmt(Number(mine?.balance || 0))}\n` +
        `🏦 المحفظة النهائية (TON): ${addr}\n` +
        `🔥 رصيد المحفظة الساخنة (تستقبل الإيداعات): ${w.hotWalletTon === null ? "غير متاح" : `${w.hotWalletTon.toFixed(3)} TON`}\n\n` +
        `✅ حُوّل اليوم: ${fmt(w.sentTodayUsd)} · الإجمالي: ${fmt(w.sentTotalUsd)}\n` +
        `الحد الأدنى للتحويل التلقائي اليومي: ${fmt(w.thresholdUsd)}\n` +
        `الحالة: ${w.paused ? "⏸ متوقفة" : "▶ تعمل"}` +
        (w.lastFailure ? `\n⚠️ آخر فشل: ${w.lastFailure}` : "") +
        `\n\nلا يُحوَّل إلا ربح المنصة؛ أرصدة المستخدمين والمشرفين لا تُلمس.`,
      { reply_markup: OWNER_WALLET_MENU }
    );
    return;
  }
  if (tgUserId === SUPER_ADMIN_ID && (text === "⏸ إيقاف التحويلات" || text === "▶ استئناف التحويلات")) {
    await setPayoutsPaused(text.startsWith("⏸"));
    await bot.api.sendMessage(chatId, text.startsWith("⏸") ? "⏸ تم إيقاف كل تحويلات الأرباح." : "▶ استُؤنفت التحويلات.", { reply_markup: OWNER_WALLET_MENU });
    return;
  }
  if (tgUserId === SUPER_ADMIN_ID && text === "📤 حوّل أرباحي الآن") {
    const w = await ownerWalletSummary();
    if (!w.address) {
      await bot.api.sendMessage(chatId, SWEEP_REASON_AR.no_wallet, { reply_markup: OWNER_WALLET_MENU });
      return;
    }
    await setPending(user.id, { mode: "owner_sweep_confirm" });
    await bot.api.sendMessage(
      chatId,
      `سيُحوَّل من أرباح المنصة (${fmt(w.accumulatedUsd)}) ما تسمح به الحدود إلى:\n${w.address}\n\nأرسل «✅ تأكيد التحويل» للمتابعة.`,
      { reply_markup: OWNER_SWEEP_CONFIRM_MENU }
    );
    return;
  }
  if (pending?.mode === "owner_sweep_confirm" && tgUserId === SUPER_ADMIN_ID && text === "✅ تأكيد التحويل") {
    await setPending(user.id, null);
    const r = await sweepOwnerProfits({ manual: true });
    await bot.api.sendMessage(
      chatId,
      r.swept ? `✅ أُرسل ${r.amountTon} TON (≈ ${fmt(r.amountUsd || 0)}) إلى محفظتك النهائية.` : `⚠️ لم يتم التحويل: ${SWEEP_REASON_AR[r.reason || ""] || r.reason || "سبب غير معروف"}`,
      { reply_markup: OWNER_WALLET_MENU }
    );
    return;
  }

  // --- Bot Owner panel (Arabic-only, gated to this bot's registered ownerId) ---
  if (text === t(lang, "btnOwnerPanel") && tgUserId === botRow.ownerId) {
    await bot.api.sendMessage(chatId, t(lang, "ownerPanelTitle"), { reply_markup: ownerPanelMenu(lang) });
    return;
  }
  if (text === "💼 أرباحي والسحب" && tgUserId === botRow.ownerId) {
    const fresh = await prisma.bot.findUnique({ where: { id: botRow.id } });
    await setPending(user.id, { mode: "owner_withdraw_address" });
    await bot.api.sendMessage(
      chatId,
      `💼 رصيدك الجاهز للسحب: ${fmt(Number(fresh?.ownerBalance || 0))}\n⏳ رصيد قيد الحجز (48 ساعة): ${fmt(Number(fresh?.pendingBalance || 0))}\n\nأرسل عنوان محفظتك (USDT-TRC20 أو TON) لطلب السحب (الحد الأدنى $${MIN_OWNER_WITHDRAWAL}):`,
      { reply_markup: amountEntryMenu("ar") }
    );
    return;
  }
  if (pending?.mode === "owner_withdraw_address" && tgUserId === botRow.ownerId) {
    const address = text.trim();
    if (address.length < 10) {
      await bot.api.sendMessage(chatId, "أرسل عنوان محفظة صالح (TRC20 أو TON).");
      return;
    }
    await setPending(user.id, { mode: "owner_withdraw_amount", address });
    await bot.api.sendMessage(chatId, "أرسل المبلغ بالدولار الذي تريد سحبه:", { reply_markup: amountEntryMenu("ar") });
    return;
  }
  if (pending?.mode === "owner_withdraw_amount" && tgUserId === botRow.ownerId) {
    const amount = Number(text.replace(/[^0-9.]/g, ""));
    if (!Number.isFinite(amount) || amount < MIN_OWNER_WITHDRAWAL) {
      await bot.api.sendMessage(chatId, `الحد الأدنى للسحب $${MIN_OWNER_WITHDRAWAL}. أرسل رقماً صحيحاً.`);
      return;
    }
    const fresh = await prisma.bot.findUnique({ where: { id: botRow.id } });
    const ownerBalance = Number(fresh?.ownerBalance || 0);
    if (amount > ownerBalance) {
      await bot.api.sendMessage(chatId, `رصيدك الحالي القابل للسحب ${fmt(ownerBalance)} فقط.`);
      return;
    }
    const isAudit = amount > AUDIT_THRESHOLD;
    const created = await requestWithdrawal({ userId: user.id, botId: botRow.id, amount: round2(amount), destination: pending.address, audit: isAudit });
    if (!created.ok) {
      const now = await prisma.bot.findUnique({ where: { id: botRow.id } });
      await bot.api.sendMessage(chatId, `رصيدك الحالي القابل للسحب ${fmt(Number(now?.ownerBalance || 0))} فقط.`);
      return;
    }
    await setPending(user.id, null);
    await bot.api.sendMessage(
      chatId,
      `✅ تم استلام طلب سحب ${fmt(amount)} إلى العنوان: ${pending.address}\nيُعالَج تلقائياً وتصلك النتيجة هنا.`,
      { reply_markup: ownerMainMenu(lang) }
    );
    // 2026-12-17: decided by the withdrawal rules (src/lib/autoApprove/withdrawAuto.ts), not by the owner.
    await autoProcessWithdrawal(created.id, withdrawNotify(bot)).catch((e) => console.error("[auto withdrawal]", e));
    return;
  }
  if (text === "📊 إحصائيات البوت" && tgUserId === botRow.ownerId) {
    // botVisit.count(), not user.count() -- see recordBotVisit()/
    // migration_31_bot_visit_tracking.sql: User.upsert keys on the
    // GLOBAL Telegram id, so a person who already has a row from
    // ANOTHER bot deployment never gets counted here otherwise, even
    // though they genuinely started THIS bot (real owner-reported
    // symptom, 2026-09-22: "the bots' user counts never grow").
    const [usersCount, tasksCompleted, adsAgg] = await Promise.all([
      countBotVisitors(botRow.id, botRow.ownerId),
      prisma.transaction.count({ where: { botId: botRow.id, type: "TASK_REWARD" } }),
      prisma.ad.aggregate({ where: { botId: botRow.id }, _sum: { totalBudget: true } }),
    ]);
    await bot.api.sendMessage(
      chatId,
      `📊 إحصائيات بوتك:\nعدد المستخدمين: ${usersCount}\nعدد المهام المكتملة: ${tasksCompleted}\nإجمالي قيمة الإعلانات: ${fmt(Number(adsAgg._sum.totalBudget || 0))}`,
      { reply_markup: ownerMainMenu(lang) }
    );
    return;
  }
  if (text === "📣 إذاعة لمستخدمي البوت" && tgUserId === botRow.ownerId) {
    await setPending(user.id, { mode: "owner_broadcast" });
    await bot.api.sendMessage(chatId, `أرسل نص الرسالة التي ستصل لمستخدمي بوتك فقط:\n\n${BROADCAST_COMPOSE_HINT}`, { reply_markup: amountEntryMenu("ar") });
    return;
  }
  if (pending?.mode === "owner_broadcast" && tgUserId === botRow.ownerId) {
    // BotVisit, not User.findMany({ where: { botId } }) -- the latter
    // undercounts a real user of THIS bot whose botId got stuck on a
    // different bot they visited first (see migration_31_bot_visit_tracking.sql).
    // BotVisit is the accurate "who has actually started this bot" list.
    const visits = await prisma.botVisit.findMany({ where: { botId: botRow.id }, select: { tgUserId: true } });
    const messageText = formatBroadcastText(text);
    const { sent, failed } = await sendTelegramBroadcast(
      visits.map((visit) => visit.tgUserId),
      messageText,
      (recipientId, payload) => bot.api.sendMessage(recipientId, payload),
    );
    await setPending(user.id, null);
    await bot.api.sendMessage(chatId, `تم الإرسال: ${sent} نجح، ${failed} فشل.`, { reply_markup: ownerMainMenu(lang) });
    return;
  }
  if (text === "📢 قناة الاشتراك الإجباري" && (tgUserId === botRow.ownerId || tgUserId === SUPER_ADMIN_ID)) {
    await setPending(user.id, { mode: "owner_channel_setup" });
    await bot.api.sendMessage(
      chatId,
      `القناة الحالية: ${botRow.requiredChannel || "غير مفعّلة"}\n\nأرسل معرف القناة أو رابطها (مثال: @MyChannel أو https://t.me/MyChannel) لتفعيل الاشتراك الإجباري، أو أرسل "إلغاء" لإلغاء الاشتراك الإجباري.\n\n⚠️ تذكير: يجب إضافة البوت كمشرف (Admin) في تلك القناة، وإلا لن يتمكن من التحقق من انضمام الأعضاء.`,
      { reply_markup: amountEntryMenu("ar") }
    );
    return;
  }
  if (pending?.mode === "owner_channel_setup" && (tgUserId === botRow.ownerId || tgUserId === SUPER_ADMIN_ID)) {
    const homeMenu = tgUserId === SUPER_ADMIN_ID ? ADMIN_MENU : ownerMainMenu(lang);
    const cancel = text.trim() === "إلغاء";
    const channel = cancel ? null : normalizeChannelHandle(text);
    await prisma.bot.update({ where: { id: botRow.id }, data: { requiredChannel: channel } });
    await setPending(user.id, null);
    if (cancel) {
      await bot.api.sendMessage(chatId, "✅ تم إلغاء الاشتراك الإجباري.", { reply_markup: homeMenu });
      return;
    }
    // Two real checks, not just "does the channel exist": (1) getChat
    // confirms the handle itself resolves; (2) getChatMember on the owner's
    // own ID confirms the bot can actually READ membership — which Telegram
    // only allows for channels when the bot itself is an ADMIN there. A
    // channel can pass check 1 and still make every gate check silently
    // fail forever if the bot was only added as a regular member (or not
    // added at all), which is the single most common setup mistake here.
    const foundChat = await bot.api.getChat(`@${channel}`).catch(() => null);
    let warning = "";
    if (!foundChat) {
      warning = "\n⚠️ تعذّر العثور على هذه القناة — تأكد من صحة المعرف.";
    } else {
      const canReadMembers = await bot.api.getChatMember(`@${channel}`, Number(tgUserId)).catch(() => null);
      if (!canReadMembers) {
        warning =
          "\n⚠️ القناة صحيحة لكن البوت لا يستطيع التحقق من أعضائها. أضف البوت إلى القناة **كمشرف (Admin)** — هذا شرط إلزامي من تلجرام نفسه للتحقق من انضمام الأعضاء، وإلا سيستمر البوت برفض الجميع حتى بعد انضمامهم فعلاً.";
      }
    }
    await bot.api.sendMessage(chatId, `✅ تم تفعيل الاشتراك الإجباري في القناة @${channel}.${warning}`, { reply_markup: homeMenu });
    return;
  }

  // --- Platform-picker (disambiguated by pendingAction.intent) ---
  if (pending?.mode === "platform_pick" && LABEL_TO_TYPE[text]) {
    const type = LABEL_TO_TYPE[text];
    if (pending.intent === "watch") {
      await startWatchCarousel(bot, chatId, tgUserId, type, lang, botRow.id, user.id);
      return;
    }
    const steps = createAdSteps(type);
    await setPending(user.id, { mode: "create_ad", type, step: steps[0], collected: {} });
    await askCreateAdStep(bot, chatId, type, steps[0], lang);
    return;
  }

  if (pending?.mode === "create_ad" && pending.step === "scope" && (text === t(lang, "btnScopeTargeted") || text === t(lang, "btnScopeGlobal"))) {
    const scope: AdScope = text === t(lang, "btnScopeTargeted") ? "TARGETED" : "GLOBAL";
    const collected = { ...pending.collected, scope };
    const next = nextCreateAdStep(pending.type, "scope")!;
    await setPending(user.id, { mode: "create_ad", type: pending.type, step: next, collected });
    await askCreateAdStep(bot, chatId, pending.type, next, lang);
    return;
  }

  if (pending?.mode === "admin_global_ad_platform" && LABEL_TO_TYPE[text] && tgUserId === SUPER_ADMIN_ID) {
    const type = LABEL_TO_TYPE[text];
    await setPending(user.id, { mode: "admin_global_ad_target", type });
    await bot.api.sendMessage(chatId, "أرسل الرابط/الحساب الذي تريد الترويج له:", { reply_markup: amountEntryMenu("ar") });
    return;
  }
  if (pending?.mode === "admin_global_ad_target" && tgUserId === SUPER_ADMIN_ID) {
    if (!text.trim()) {
      await bot.api.sendMessage(chatId, "أرسل رابطاً أو حساباً فعلياً — لا يمكن ترك هذا الحقل فارغاً.");
      return;
    }
    await createGlobalAd(bot, chatId, user, pending.type, text.trim());
    return;
  }

  // Complete conversations that were already waiting on the removed
  // follow/retweet selector before this update. The subtype was never stored
  // on the Ad row, so safely skip the obsolete choice and continue to details.
  if (pending?.mode === "create_ad" && String(pending.step) === "subtype" &&
      [t("ar", "btnRetweet"), t("en", "btnRetweet"), t("ar", "btnFollow"), t("en", "btnFollow")].includes(text)) {
    const next: CreateAdStep = "description";
    await setPending(user.id, { mode: "create_ad", type: pending.type, step: next, collected: pending.collected });
    await askCreateAdStep(bot, chatId, pending.type, next, lang);
    return;
  }

  if (pending?.mode === "reviewing_ad" && text === t(lang, "btnDepositNow")) {
    await sendDepositOptions(bot, chatId, user.id, lang);
    await bot.api.sendMessage(chatId, t(lang, "adDepositThenConfirm"), { reply_markup: reviewInsufficientMenu(lang) });
    return;
  }
  if (pending?.mode === "reviewing_ad" && (text === t(lang, "btnConfirmSend") || text === t(lang, "btnCancel"))) {
    if (text === t(lang, "btnCancel")) {
      await setPending(user.id, null);
      await bot.api.sendMessage(chatId, t(lang, "adCancelled"), { reply_markup: mainMenu(lang) });
      return;
    }
    await confirmAd(bot, chatId, user, pending, lang, botRow.id);
    return;
  }

  if (pending?.mode === "create_ad") {
    await consumeCreateAdStep(bot, chatId, user, pending, text, lang);
    return;
  }
  if (pending?.mode === "ad_description_review") {
    await bot.api.sendMessage(chatId, lang === "ar" ? "اختر إحدى النسختين بالضغط على أحد الزرين أعلاه." : "Pick one of the two versions using the buttons above.");
    return;
  }
  if (pending?.mode === "ask_nova") {
    if (!text) return;
    await bot.api.sendChatAction(chatId, "typing").catch(() => null);
    const result = await askNovaAssist(user.id, text, "ads");
    const fallbackError = lang === "ar" ? "حدث خطأ — حاول مرة أخرى." : "Something went wrong — try again.";
    await bot.api.sendMessage(chatId, result.ok ? result.text! : (result.error || fallbackError), { reply_markup: mainMenu(lang) });
    await setPending(user.id, null);
    return;
  }
  if (pending?.mode === "admin_broadcast" && tgUserId === SUPER_ADMIN_ID) {
    await runBroadcast(bot, chatId, text);
    await setPending(user.id, null);
    return;
  }
  if (pending?.mode === "purchase_bot_reference") {
    if (!text.trim()) {
      await bot.api.sendMessage(chatId, t(lang, "purchaseRefEmptyError"));
      return;
    }
    const purchase = await prisma.botPurchase.create({
      data: { buyerId: user.id, amount: 100, status: "PENDING", transferReference: text.trim() },
    });
    await setPending(user.id, null);
    const homeMenu = tgUserId === botRow.ownerId ? ownerMainMenu(lang) : mainMenu(lang);
    await bot.api.sendMessage(chatId, "🔎 جارٍ التحقق من التحويل على الشبكة تلقائياً…", { reply_markup: homeMenu });
    const v = await autoDecideBotPurchase(purchase.id, (buyer, msg) => bot.api.sendMessage(Number(buyer), msg)).catch(() => "pending" as const);
    if (v === "pending") await bot.api.sendMessage(chatId, "⏳ التحويل لم يكتمل تأكيده على الشبكة بعد. سيُعاد فحصه تلقائياً ويصلك كود التفعيل فور التأكيد.").catch(() => null);
    return;
  }

  // Unrecognized input falls back to whichever menu belongs to this
  // sender — SUPER_ADMIN never sees the regular end-user menu; a bot
  // owner's menu already includes it, so it's the same fallback message
  // with their merged keyboard.
  if (tgUserId === SUPER_ADMIN_ID && botRow.ownerId === SUPER_ADMIN_ID) {
    await sendSuperAdminPanel(bot, chatId);
    return;
  }
  const fallbackMenu = tgUserId === botRow.ownerId ? ownerMainMenu(lang) : mainMenu(lang);
  await bot.api.sendMessage(chatId, t(lang, "chooseUnknown"), { reply_markup: fallbackMenu });
}

async function consumeCreateAdStep(bot: TelegramBot, chatId: number, user: any, pending: Extract<PendingAction, { mode: "create_ad" }>, text: string, lang: Lang) {
  const { type, step, collected } = pending;
  const updated = { ...collected };

  if (step === "description") {
    if (!text) {
      await bot.api.sendMessage(chatId, t(lang, "adDescriptionEmptyError"));
      return;
    }
    updated.description = text;
    if (novaAssistConfigured("ads")) {
      await bot.api.sendChatAction(chatId, "typing").catch(() => null);
      const kindLabel = lang === "ar" ? "إعلان" : "ad";
      const suggestion = await improveListingText(String(user.id), kindLabel, text, "ads");
      if (suggestion.ok && suggestion.text && suggestion.text !== text) {
        await setPending(user.id, { mode: "ad_description_review", type, step, collected: updated, suggested: suggestion.text });
        const label = lang === "ar" ? "أي نسخة تريد استخدامها؟" : "Which version do you want to use?";
        const origLabel = lang === "ar" ? "📝 نصي الأصلي" : "📝 My original";
        const aiLabel = lang === "ar" ? "✨ النسخة المحسّنة بالذكاء" : "✨ AI-improved version";
        await bot.api.sendMessage(
          chatId,
          `📝 ${text}\n\n✨ ${suggestion.text}\n\n${label}`,
          { reply_markup: new InlineKeyboard().text(origLabel, "adai_use|orig").row().text(aiLabel, "adai_use|ai") }
        );
        return;
      }
    }
  } else if (step === "target") {
    if (!text.trim()) {
      await bot.api.sendMessage(chatId, t(lang, "adTargetEmptyError"));
      return;
    }
    // Real-time validation for TELEGRAM targets (owner report, 2026-09-06):
    // a channel/username that doesn't actually exist (typo, wrong link
    // format) used to be accepted silently and only fail once a real
    // viewer tried to join — with Telegram's own "لم يعثر على اسم
    // المستخدم" error and no reward. Catching it here, at creation time,
    // with a clear message, instead of shipping a broken ad to real users.
    if (type === "TELEGRAM") {
      const rawHandle = normalizeChannelHandle(text.trim());
      const handle = `@${rawHandle}`;
      const foundChat = await bot.api.getChat(handle).catch(() => null);
      if (!foundChat) {
        await bot.api.sendMessage(chatId, t(lang, "adTelegramChannelNotFound", { handle }));
        return;
      }
      if (isBotHandle(rawHandle)) {
        // A bot has no "members" to check via getChatMember — that only
        // applies to channels/groups (owner report, 2026-09-06: this used
        // to run the admin-membership check below against a bot target,
        // nonsensically asking to make one bot "admin" of another bot).
        // Verification for a bot target works completely differently —
        // see buildCarouselCard() / isAdVerifiedByUser().
        const ownPlatform = await isOwnPlatformBotChatId(foundChat.id);
        await bot.api.sendMessage(
          chatId,
          t(lang, ownPlatform ? "adTelegramBotTargetOwnPlatform" : "adTelegramBotTargetExternal", { handle })
        );
      } else {
        // A bot can only see WHO is a member of a channel/group (needed for
        // the "✅ تحقق من الإنجاز" step every viewer relies on) if it's an
        // ADMIN there itself — a genuine Telegram platform rule, not
        // something this code can work around. Warn, don't hard-block: the
        // advertiser may still add the bot as admin right after.
        const me = await bot.api.getMe();
        const botMembership = await bot.api.getChatMember(handle, me.id).catch(() => null);
        if (!botMembership || !["administrator", "creator"].includes(botMembership.status)) {
          await bot.api.sendMessage(chatId, t(lang, "adTelegramBotNotAdminWarning", { handle }));
        }
      }
    }
    updated.target = text.trim();
  } else if (step === "budget") {
    const budget = Number(text.replace(/[^0-9.]/g, ""));
    if (!Number.isFinite(budget) || budget <= 0) {
      await bot.api.sendMessage(chatId, t(lang, "adBudgetError"));
      return;
    }
    updated.budget = budget;
  } else if (step === "cpc") {
    const cpc = Number(text.replace(/[^0-9.]/g, ""));
    const minCpc = MIN_CPC_BY_TYPE[type];
    if (!Number.isFinite(cpc) || cpc < minCpc) {
      await bot.api.sendMessage(chatId, t(lang, "adCpcMinError", { platform: TYPE_LABEL[type][lang], min: minCpc }));
      return;
    }
    if (updated.budget && cpc > updated.budget) {
      await bot.api.sendMessage(chatId, t(lang, "adCpcOverBudgetError"));
      return;
    }
    updated.cpc = cpc;
  }

  await advanceCreateAdStep(bot, chatId, user, type, step, updated, lang);
}

async function advanceCreateAdStep(bot: TelegramBot, chatId: number, user: any, type: AdTypeStr, step: CreateAdStep, collected: CreateAdCollected, lang: Lang) {
  const next = nextCreateAdStep(type, step);
  if (!next) {
    await setPending(user.id, { mode: "reviewing_ad", type, collected });
    await sendAdReview(bot, chatId, type, collected, lang);
    return;
  }
  await setPending(user.id, { mode: "create_ad", type, step: next, collected });
  await askCreateAdStep(bot, chatId, type, next, lang);
}

function createAdSteps(type: AdTypeStr): CreateAdStep[] {
  const s: CreateAdStep[] = ["scope"];
  // Description is asked for every ad type, always before the target/link
  // (owner request, 2026-09-06) — previously only YOUTUBE/TIKTOK/FACEBOOK/
  // INSTAGRAM asked for one at all, so TELEGRAM/TWITTER/LINK campaigns
  // (like the one in the owner's own screenshots) skipped straight to the
  // link with no description step.
  s.push("description", "target", "budget", "cpc");
  return s;
}
function nextCreateAdStep(type: AdTypeStr, current: string) {
  const seq = createAdSteps(type);
  const idx = seq.indexOf(current as any);
  return seq[idx + 1] || null;
}

async function askCreateAdStep(bot: TelegramBot, chatId: number, type: AdTypeStr, step: string, lang: Lang) {
  if (step === "scope") {
    await bot.api.sendMessage(chatId, t(lang, "adScopePrompt"), { reply_markup: scopeMenu(lang) });
    return;
  }
  const prompts: Record<string, string> = {
    description: t(lang, "adDescriptionPrompt"),
    target: t(lang, "adTargetPrompt"),
    budget: t(lang, "adBudgetPrompt"),
    cpc: t(lang, "adCpcPrompt", { min: MIN_CPC_BY_TYPE[type] }),
  };
  await bot.api.sendMessage(chatId, prompts[step], { reply_markup: amountEntryMenu(lang) });
}

async function sendAdReview(bot: TelegramBot, chatId: number, type: AdTypeStr, c: CreateAdCollected, lang: Lang) {
  const clicks = Math.floor((c.budget || 0) / (c.cpc || MIN_CPC_BY_TYPE[type]));
  const lines = [
    t(lang, "adReviewTitle", { platform: TYPE_LABEL[type][lang] }),
    t(lang, "adReviewScope", { scope: c.scope === "GLOBAL" ? t(lang, "btnScopeGlobal") : t(lang, "btnScopeTargeted") }),
    c.description ? t(lang, "adReviewDesc", { desc: c.description }) : null,
    t(lang, "adReviewTarget", { target: c.target || "" }),
    t(lang, "adReviewBudget", { budget: fmt(c.budget || 0) }),
    t(lang, "adReviewCpc", { cpc: fmtCpc(c.cpc || 0) }),
    t(lang, "adReviewClicks", { clicks }),
  ].filter(Boolean);
  await bot.api.sendMessage(chatId, lines.join("\n"), { reply_markup: reviewMenu(lang) });
}

export type WithdrawResult = { ok: true; id: string; amount: number; isAudit: boolean } | { ok: false; reason: "min" } | { ok: false; reason: "insufficient"; balance: number };
/** The user's withdrawal request (bot and Mini App): minimum, balance, then balance check + debit + request row in one atomic step. */
export async function requestUserWithdrawalCore(userId: string, address: string, amount: number): Promise<WithdrawResult> {
  if (!Number.isFinite(amount) || amount < MIN_WITHDRAWAL) return { ok: false, reason: "min" };
  const fresh = await prisma.user.findUnique({ where: { id: userId } });
  const balance = Number(fresh?.balance || 0);
  if (amount > balance) return { ok: false, reason: "insufficient", balance };
  const isAudit = amount > AUDIT_THRESHOLD;
  // Balance check + debit + request row in one atomic step (see requestWithdrawal).
  const created = await requestWithdrawal({ userId, amount: round2(amount), destination: address, audit: isAudit });
  if (!created.ok) {
    const now = await prisma.user.findUnique({ where: { id: userId } });
    return { ok: false, reason: "insufficient", balance: Number(now?.balance || 0) };
  }
  return { ok: true, id: created.id, amount, isAudit };
}
/** The platform's approval message for a user's withdrawal request (the reply «موافقة <id>» / «رفض <id>» decides it). */
export function userWithdrawalAdminText(userId: string, amount: number, address: string, isAudit: boolean, txId: string): string {
  const auditNote = isAudit ? "\n🔺 يتجاوز 20$ — يتطلب تدقيقاً." : "";
  return `طلب سحب جديد\nمستخدم: ${userId}\nالمبلغ: ${fmt(amount)}\nالعنوان: ${address}${auditNote}\n\nللموافقة أرسل: موافقة ${shortId(txId)}\nللرفض أرسل: رفض ${shortId(txId)}`;
}

async function consumeWithdrawAmount(bot: TelegramBot, chatId: number, user: any, address: string, text: string, lang: Lang) {
  const amount = Number(text.replace(/[^0-9.]/g, ""));
  const r = await requestUserWithdrawalCore(user.id, address, amount);
  if (!r.ok) {
    await bot.api.sendMessage(chatId, r.reason === "min" ? t(lang, "withdrawMinError", { min: MIN_WITHDRAWAL }) : t(lang, "withdrawInsufficient", { balance: fmt(r.balance) }));
    return;
  }
  await setPending(user.id, null);
  await bot.api.sendMessage(chatId, t(lang, "withdrawSent", { amount: fmt(amount) }), { reply_markup: mainMenu(lang) });
  // 2026-12-17: decided by the withdrawal rules (src/lib/autoApprove/withdrawAuto.ts), not by the owner.
  await autoProcessWithdrawal(r.id, withdrawNotify(bot)).catch((e) => console.error("[auto withdrawal]", e));
}

/** How the automatic withdrawal decision talks: the member in this bot, the owner only for a TRC20 transfer he must send. */
export function withdrawNotify(bot: TelegramBot): WithdrawNotify {
  return {
    user: (userId, text) => bot.api.sendMessage(Number(userId), text),
    owner: (text) => (SUPER_ADMIN_ID ? bot.api.sendMessage(Number(SUPER_ADMIN_ID), text) : Promise.resolve(null)),
  };
}

async function runBroadcast(bot: TelegramBot, chatId: number, text: string) {
  const users = await prisma.user.findMany({ select: { id: true } });
  const messageText = formatBroadcastText(text);
  let sent = 0;
  let failed = 0;
  for (const u of users) {
    try {
      await bot.api.sendMessage(Number(u.id), messageText);
      sent++;
    } catch {
      failed++;
    }
  }
  await bot.api.sendMessage(chatId, `تم الإرسال: ${sent} نجح، ${failed} فشل.`, { reply_markup: ADMIN_MENU });
}

async function createGlobalAd(bot: TelegramBot, chatId: number, user: any, type: AdTypeStr, target: string) {
  await prisma.ad.create({
    data: {
      userId: SUPER_ADMIN_ID,
      botId: user.botId,
      type: type as any,
      content: target,
      totalBudget: 0,
      cpc: 0,
      ownerCut: 0,
      creatorCut: 0,
      workerCut: 0,
      remaining: Number.MAX_SAFE_INTEGER,
      status: "ACTIVE",
      scope: "GLOBAL",
      targetBotId: null,
    },
  });
  await setPending(user.id, null);
  await bot.api.sendMessage(chatId, "✅ تم إضافة الإعلان الإجباري. سيظهر ضمن «شاهد واربح» لكل البوتات (بلا مكافأة، ترويج مجاني للمنصة).", { reply_markup: ADMIN_MENU });
}

// Pool = this bot's own TARGETED campaigns + the platform-wide GLOBAL pool
// (forced platform ads are created with scope "GLOBAL" too, see
// createGlobalAd, so they fall into the same OR branch automatically).
// This bot's own campaigns rank first, then the global pool, highest-paying
// first within each group; already-completed-by-this-user ads are excluded
// via the same synthetic txHash used for double-claim protection
// (`task_<adId>_<userId>`) — there's no separate "completed" relation in
// this schema, so it's derived from Transaction directly.
export async function buildAdQueue(tgUserId: string, type: AdTypeStr, currentBotId: string): Promise<string[]> {
  const ads = await prisma.ad.findMany({
    where: {
      type: type as any,
      status: "ACTIVE",
      OR: [
        { scope: "TARGETED", botId: currentBotId },
        { scope: "GLOBAL" },
      ],
      // Excludes only the viewer's own PAID ads (self-farming protection) —
      // never their own forced/free platform ads (cpc=0). Forced ads are
      // always created under SUPER_ADMIN_ID (see createGlobalAd), so
      // without this carve-out the owner's own account would see "no ads
      // available" on every single platform the moment they browse شاهد
      // واربح themselves, since that filter would strip out every forced
      // ad in the system — exactly what's cost-free to watch and was
      // never a farming risk in the first place.
      NOT: { AND: [{ userId: tgUserId }, { cpc: { gt: 0 } }] },
    },
    orderBy: { created_at: "desc" },
    take: 50,
  });

  const doneTx = await prisma.transaction.findMany({
    where: { userId: tgUserId, type: "TASK_REWARD", txHash: { not: null } },
    select: { txHash: true },
  });
  const doneAdIds = new Set(
    doneTx
      .map((tx) => tx.txHash?.match(/^task_(.+)_[^_]+$/)?.[1])
      .filter((id): id is string => !!id)
  );

  return ads
    .filter((a) => !doneAdIds.has(a.id))
    .filter((a) => a.cpc === 0 || Number(a.remaining) >= Number(a.cpc))
    // Defends against ads already saved with an empty/whitespace content
    // before the target-step validation fix above existed — without this,
    // those ads would still be served with a broken "https://" link forever.
    .filter((a) => !!String(a.content || "").trim())
    .sort((a, b) => {
      const aOwn = a.botId === currentBotId ? 0 : 1;
      const bOwn = b.botId === currentBotId ? 0 : 1;
      if (aOwn !== bOwn) return aOwn - bOwn;
      return Number(b.cpc) - Number(a.cpc);
    })
    .slice(0, 10)
    .map((a) => a.id);
}

// Single-ad InlineKeyboard card for the carousel. Non-Telegram ad types get
// their action button wrapped in a per-user /watch/<token> countdown page
// (AdClick row, minted/reset every time this card is shown) instead of a
// direct link — the anti-cheat time-tracking gate from the owner's spec.
// Telegram ads open t.me directly since getChatMember is a hard, instant,
// unspoofable check that doesn't need a timer.
export async function mintAdClick(adId: string, tgUserId: string, currentBotId: string) {
  // Future sentinel: the card exists, but the viewer has not clicked through.
  // The watch/open POST replaces it with the actual outbound-click timestamp.
  return prisma.adClick.upsert({
    where: { adId_userId: { adId, userId: tgUserId } },
    update: { issuedAt: UNOPENED_CLICK_AT, verified: false, botId: currentBotId },
    create: { adId, userId: tgUserId, botId: currentBotId, issuedAt: UNOPENED_CLICK_AT },
  });
}

async function buildCarouselCard(bot: TelegramBot, ad: any, lang: Lang, tgUserId: string, currentBotId: string): Promise<{ text: string; keyboard: InlineKeyboard }> {
  const type = ad.type as AdTypeStr;
  const isForced = Number(ad.cpc) === 0;
  const kb = new InlineKeyboard();

  const telegramHandle = type === "TELEGRAM" ? normalizeChannelHandle(String(ad.content)) : null;
  const isBotTarget = telegramHandle !== null && isBotHandle(telegramHandle);

  let actionUrl: string;
  let ownPlatformBotTarget = false;
  if (telegramHandle !== null && !isBotTarget) {
    // Telegram channels/groups have direct membership verification.
    actionUrl = `https://t.me/${telegramHandle}`;
  } else {
    const click = await mintAdClick(ad.id, tgUserId, currentBotId);
    if (isBotTarget) {
      const target = await bot.api.getChat(`@${telegramHandle}`).catch(() => null);
      ownPlatformBotTarget = !!target && await isOwnPlatformBotChatId(target.id);
      actionUrl = ownPlatformBotTarget
        ? `https://t.me/${telegramHandle}?start=adv_${click.id}`
        : `${publicSiteUrl()}/watch/${click.id}`;
    } else {
      actionUrl = `${publicSiteUrl()}/watch/${click.id}`;
    }
  }
  kb.url(CAROUSEL_ACTION_LABEL[type][lang], actionUrl).row();
  if (!isForced) kb.text(t(lang, "carouselVerify"), `wcv|${shortId(ad.id)}`).row();
  kb.text(t(lang, "carouselNext"), `wcn|${shortId(ad.id)}`).text(t(lang, "carouselReport"), `wcr|${shortId(ad.id)}`).row();
  kb.text(t(lang, "carouselExit"), "wcx");

  // #<shortId> is included so every card's text is guaranteed to differ from
  // the previous one shown in this chat (two forced/GLOBAL ads otherwise
  // render byte-identical text — same generic label, no ad-specific
  // content) — otherwise Telegram rejects the editMessageText call with
  // "message is not modified" and the "next" button appears to do nothing.
  const lines = [
    `${isForced ? t(lang, "watchForcedLabel") : t(lang, "carouselAdTitle", { platform: TYPE_LABEL[type][lang] })} #${shortId(ad.id)}`,
    ad.description ? String(ad.description) : null,
    !isForced ? t(lang, "carouselReward", { reward: fmtCpc(Number(ad.workerCut)) }) : null,
    type !== "TELEGRAM" || (isBotTarget && !ownPlatformBotTarget) ? t(lang, "carouselTimerNotice", { seconds: String(WATCH_TIMER_SECONDS) }) : null,
  ].filter((l): l is string => !!l);
  return { text: lines.join("\n"), keyboard: kb };
}

async function startWatchCarousel(bot: TelegramBot, chatId: number, tgUserId: string, type: AdTypeStr, lang: Lang, currentBotId: string, userId: string) {
  const queue = await buildAdQueue(tgUserId, type, currentBotId);
  if (queue.length === 0) {
    await setPending(userId, null);
    await bot.api.sendMessage(chatId, t(lang, "watchNoAds"), { reply_markup: mainMenu(lang) });
    return;
  }
  const ad = await prisma.ad.findUnique({ where: { id: queue[0] } });
  if (!ad) {
    await setPending(userId, null);
    await bot.api.sendMessage(chatId, t(lang, "watchNoAds"), { reply_markup: mainMenu(lang) });
    return;
  }
  const { text, keyboard } = await buildCarouselCard(bot, ad, lang, tgUserId, currentBotId);
  await bot.api.sendMessage(chatId, text, { reply_markup: keyboard });
  await setPending(userId, { mode: "watch_carousel", type, queue, index: 0 });
}

export type PayoutResult =
  | { ok: true; workerCut: number; newBalance: number; adExpired: boolean }
  | { ok: false; reason: "gone" | "own" | "not_done" | "already_claimed" | "flagged" };

// Atomic payout core shared by the carousel's verify handler. Verification
// (Telegram membership / link-timer token) must already have passed before
// this is called — it only re-checks the ad is still claimable and pays out.
//
// Split of ad.cpc, in order: 50% workerCut to the completing user (full,
// unaffected by referrals) — 20% creatorCut into the completing bot's 48h
// pendingBalance hold (CREATOR_EARNING_PENDING, matured by the
// release-pending-earnings cron) — 30% ownerCut to the platform, out of
// which: a 5%-of-workerCut referral commission goes to whoever referred
// the completing user (if any), then a further 5%-of-what's-left B2B
// commission goes to whoever referred the completing bot's own activation
// (if any); whatever remains is the platform's actual PLATFORM_PROFIT.
class AdBudgetMoved extends Error {}
export async function payoutTask(tgUserId: string, adId: string, currentBotId: string, attempt = 0): Promise<PayoutResult> {
  const ad = await prisma.ad.findUnique({ where: { id: adId } });
  if (!ad || ad.status !== "ACTIVE" || Number(ad.remaining) < Number(ad.cpc)) return { ok: false, reason: "gone" };
  if (ad.userId === tgUserId) return { ok: false, reason: "own" };

  // Ensure the FK targets of the atomic batch below exist first — upserting
  // inside prisma.$transaction([...]) isn't necessary for these two (they're
  // idempotent no-ops when the row already exists), only the actual balance
  // mutations need to be atomic together.
  const completingUser = await prisma.user.upsert({ where: { id: tgUserId }, update: {}, create: { id: tgUserId, botId: ad.botId, role: "USER" } });
  if (completingUser.multiAccountFlag) return { ok: false, reason: "flagged" };
  if (SUPER_ADMIN_ID) {
    await prisma.user.upsert({ where: { id: SUPER_ADMIN_ID }, update: {}, create: { id: SUPER_ADMIN_ID, botId: ad.botId, role: "SUPER_ADMIN" } });
  }

  const currentBot = await prisma.bot.findUnique({ where: { id: currentBotId } });
  if (!currentBot) return { ok: false, reason: "gone" };

  const newRemaining = round6(Number(ad.remaining) - Number(ad.cpc));
  const adExpired = newRemaining < Number(ad.cpc);
  const workerCut = Number(ad.workerCut);
  // A bot activated with a FREE code keeps 10% instead of 20% (src/lib/botSales.ts); the difference is the platform's.
  const share = splitCreatorCut(Number(ad.creatorCut), await creatorPct(currentBotId).catch(() => 20));
  const creatorCut = share.creator;
  const ownerCut = Number(ad.ownerCut) + share.toPlatform;

  let referrerId: string | null = null;
  if (completingUser.referredBy && completingUser.referredBy !== tgUserId) {
    const referrer = await prisma.user.findUnique({ where: { id: completingUser.referredBy } });
    if (referrer) referrerId = referrer.id;
  }
  const referralCut = referrerId ? round6(workerCut * 0.05) : 0;
  const platformAfterUserReferral = round6(ownerCut - referralCut);

  const b2bOwnerId = currentBot.referredByOwnerId && currentBot.referredByOwnerId !== currentBot.ownerId ? currentBot.referredByOwnerId : null;
  const b2bCut = b2bOwnerId ? round6(platformAfterUserReferral * 0.05) : 0;
  const platformFinal = round6(platformAfterUserReferral - b2bCut);

  // Atomic — the dedup guard (unique txHash) is the first operation, so a
  // double-claim rolls back every other write in this batch too, not just
  // the log row. Without $transaction here, a crash between steps could
  // leave the ad's budget decremented with no one actually paid, or the
  // reverse — a real risk once real money is on the line.
  // One interactive transaction. The ad's budget is claimed first with a
  // compare-and-swap on (status, remaining) as just read: two workers finishing
  // the same ad at the same moment can no longer both be paid from the last
  // bit of budget (the loser re-reads and retries, or finds the ad exhausted).
  // The dedup guard (unique txHash) still rolls the whole thing back on a
  // double claim.
  let results: any[];
  try {
    results = await prisma.$transaction(async (tx) => {
      const out: any[] = [];
      const budget = await tx.ad.updateMany({
        where: { id: ad.id, status: "ACTIVE", remaining: ad.remaining },
        data: { remaining: newRemaining, status: adExpired ? "EXPIRED" : ad.status },
      });
      if (budget.count !== 1) throw new AdBudgetMoved();
      out.push(
        await tx.transaction.create({
          data: { userId: tgUserId, botId: currentBotId, amount: workerCut, currency: "internal", type: "TASK_REWARD", status: "COMPLETED", txHash: `task_${adId}_${tgUserId}` },
        })
      );
      out.push(budget);
      out.push(await tx.user.update({ where: { id: tgUserId }, data: { balance: { increment: workerCut } } }));
      // 20% creator cut goes into the completing bot's 48h hold
      // (pendingBalance), not the withdrawable ownerBalance directly —
      // matured later by the release-pending-earnings cron.
      await tx.bot.update({ where: { id: currentBotId }, data: { pendingBalance: { increment: creatorCut }, totalRevenue: { increment: ownerCut } } });
      await tx.transaction.create({
        data: { userId: currentBot.ownerId, botId: currentBotId, amount: creatorCut, currency: "internal", type: "CREATOR_EARNING_PENDING", status: "PENDING" },
      });
      if (referrerId) {
        await tx.user.update({ where: { id: referrerId }, data: { balance: { increment: referralCut } } });
        await tx.transaction.create({ data: { userId: referrerId, botId: currentBotId, amount: referralCut, currency: "internal", type: "REFERRAL_COMMISSION", status: "COMPLETED" } });
      }
      if (b2bOwnerId) {
        await tx.user.upsert({
          where: { id: b2bOwnerId },
          update: { balance: { increment: b2bCut } },
          create: { id: b2bOwnerId, botId: currentBotId, role: "BOT_OWNER", balance: b2bCut },
        });
        await tx.transaction.create({ data: { userId: b2bOwnerId, botId: currentBotId, amount: b2bCut, currency: "internal", type: "REFERRAL_B2B_COMMISSION", status: "COMPLETED" } });
      }
      if (SUPER_ADMIN_ID) {
        await tx.transaction.create({ data: { userId: SUPER_ADMIN_ID, botId: currentBotId, amount: platformFinal, currency: "internal", type: "PLATFORM_PROFIT", status: "COMPLETED" } });
        // Real (not just logged) accumulator behind the periodic TON sweep to
        // the owner's personal external wallet (owner spec, 2026-09-02).
        await tx.platformSettings.upsert({
          where: { id: 1 },
          update: { accumulatedOwnerProfit: { increment: platformFinal } },
          create: { id: 1, accumulatedOwnerProfit: platformFinal },
        });
      }
      return out;
    });
  } catch (e) {
    if (e instanceof AdBudgetMoved) return attempt < 3 ? payoutTask(tgUserId, adId, currentBotId, attempt + 1) : { ok: false, reason: "gone" };
    return { ok: false, reason: "already_claimed" };
  }

  const updatedWorker = results[2] as { balance: number };
  return { ok: true, workerCut, newBalance: Number(updatedWorker.balance), adExpired };
}

// Sent once, exactly when a campaign's budget runs out mid-payout (owner
// request, 2026-09-06) — the advertiser previously had no way to know
// their campaign ended short of manually re-checking "إعلاناتي" over and
// over. A final tally right when it happens is the honest, useful moment.
export async function sendCampaignEndedReport(bot: TelegramBot, ad: { id: string; userId: string; type: string; totalBudget: any; cpc: any }, lang: Lang) {
  const clicks = await countAdClicks(ad.id);
  await bot.api
    .sendMessage(
      Number(ad.userId),
      t(lang, "campaignEndedReport", {
        id: shortId(ad.id),
        platform: TYPE_LABEL[ad.type as AdTypeStr][lang],
        total: fmt(Number(ad.totalBudget)),
        clicks: String(clicks),
      })
    )
    .catch(() => null);
}

// Timer eligibility is server-authoritative and does not depend on /watch page JS
// reporting completion (mobile Telegram browsers may block redirects/popups).
// Own-platform bot targets are verified by their /start handler. Other external
// targets start their timer only when the viewer explicitly presses Open on
// the watch page; mintAdClick leaves an unopened sentinel until that server POST.
// Older in-flight clicks retain their original issuedAt timestamps for compatibility.
async function isAdClickTimeVerified(adId: string, tgUserId: string): Promise<boolean> {
  const click = await prisma.adClick.findUnique({ where: { adId_userId: { adId, userId: tgUserId } } });
  return isTimedClickReady(click, Date.now(), WATCH_TIMER_SECONDS);
}

export async function isAdVerifiedByUser(bot: TelegramBot, ad: any, tgUserId: string): Promise<boolean> {
  if (ad.type === "TELEGRAM") {
    const handle = normalizeChannelHandle(String(ad.content));
    if (!isBotHandle(handle)) return isChannelMember(bot, ad.content, tgUserId);
  }
  // Outbound visits are measurable; public profile/video HTML does not prove
  // a follow or subscription. Pay these tasks only after the tracked visit
  // timer, and describe them honestly in the UI.
  return isAdClickTimeVerified(ad.id, tgUserId);
}

// A stale/mismatched carousel button (pressed on an old on-screen message
// after the user already left, restarted, or exhausted that carousel
// session) used to answer with ONLY a small Telegram alert popup — no
// persistent chat message, no menu restored, pendingAction left untouched.
// That popup is trivially easy to miss on a phone, especially mid-tapping,
// and looks exactly like "the bot stopped responding" (real incident,
// 2026-09-06). This guarantees a real, visible message and a working menu
// every time, on top of the (still-shown) alert.
async function escapeToMainMenu(bot: TelegramBot, chatId: number, tgUserId: string, botRow: BotRow, lang: Lang) {
  await setPending(tgUserId, null);
  if (tgUserId === SUPER_ADMIN_ID) {
    await sendSuperAdminPanel(bot, chatId);
    return;
  }
  const menu = tgUserId === botRow.ownerId ? ownerMainMenu(lang) : mainMenu(lang);
  await bot.api.sendMessage(chatId, t(lang, "mainMenuTitle"), { reply_markup: menu }).catch(() => null);
}

async function handleCarouselCallback(bot: TelegramBot, botRow: BotRow, cq: any) {
  const chatId = cq.message?.chat?.id;
  const messageId = cq.message?.message_id;
  const tgUserId = String(cq.from.id);
  const data = String(cq.data || "");
  if (!chatId || !messageId) {
    await bot.api.answerCallbackQuery(cq.id).catch(() => null);
    return;
  }

  if (data.startsWith("wh_fix|") && tgUserId === SUPER_ADMIN_ID) {
    const siteUrl = publicSiteUrl();
    await bot.api.setWebhook(`${siteUrl}/api/telegram/${botRow.id}`, { secret_token: botRow.webhookSecret });
    await bot.api.answerCallbackQuery(cq.id, { text: "✅ أُعيد تسجيل الويبهوك" }).catch(() => null);
    await bot.api.sendMessage(chatId, "✅ تم إعادة تسجيل ويبهوك هذا البوت بالرابط والمفتاح الصحيحين.").catch(() => null);
    return;
  }

  const user = await ensureUser(botRow.id, tgUserId, botRow);
  const lang = asLang(user.language);
  const pending = user.pendingAction as PendingAction | null;

  if (data === "wcx") {
    await setPending(user.id, null);
    await bot.api.answerCallbackQuery(cq.id).catch(() => null);
    await bot.api.editMessageText(chatId, messageId, t(lang, "carouselCancelled")).catch(() => null);
    await bot.api.sendMessage(chatId, t(lang, "mainMenuTitle"), { reply_markup: mainMenu(lang) });
    return;
  }

  if (data.startsWith("adstars|")) {
    const stars = Number(data.split("|")[1] || 0);
    if (stars > 0) {
      await sendStarsInvoice(bot, chatId, {
        title: lang === "ar" ? "شحن رصيد المحفظة" : "Wallet top-up",
        description:
          lang === "ar"
            ? `شحن ${usdForStars(stars).toFixed(2)}$ في رصيدك عبر نجوم تيليجرام`
            : `Add $${usdForStars(stars).toFixed(2)} to your balance via Telegram Stars`,
        payload: starsPayload("ADBOT_DEPOSIT", tgUserId),
        stars,
      });
    }
    await bot.api.answerCallbackQuery(cq.id).catch(() => null);
    return;
  }

  if (data.startsWith("adai_use|")) {
    if (pending?.mode !== "ad_description_review") {
      await bot.api.answerCallbackQuery(cq.id).catch(() => null);
      return;
    }
    const choice = data.split("|")[1];
    const collected = { ...pending.collected };
    if (choice === "ai") collected.description = pending.suggested;
    await bot.api.answerCallbackQuery(cq.id).catch(() => null);
    await advanceCreateAdStep(bot, chatId, user, pending.type, pending.step, collected, lang);
    return;
  }

  if (pending?.mode !== "watch_carousel") {
    await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "taskGone"), show_alert: true }).catch(() => null);
    await escapeToMainMenu(bot, chatId, tgUserId, botRow, lang);
    return;
  }

  const [action, shortAdId] = data.split("|");
  const currentAdId = pending.queue[pending.index];
  if (!currentAdId || shortId(currentAdId) !== shortAdId) {
    await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "taskGone"), show_alert: true }).catch(() => null);
    await escapeToMainMenu(bot, chatId, tgUserId, botRow, lang);
    return;
  }

  if (action === "wcv") {
    if (!user.phoneVerified) {
      await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "phoneRequiredAlert"), show_alert: true }).catch(() => null);
      await bot.api.sendMessage(chatId, t(lang, "phoneVerifyPrompt"), { reply_markup: phoneRequestMenu(lang) });
      return;
    }
    if (user.multiAccountFlag) {
      await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "accountFlaggedAlert"), show_alert: true }).catch(() => null);
      return;
    }
    const ad = await prisma.ad.findUnique({ where: { id: currentAdId } });
    if (!ad || ad.status !== "ACTIVE") {
      await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "taskGone"), show_alert: true }).catch(() => null);
      return;
    }
    if (ad.userId === tgUserId) {
      await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "taskOwnCampaign"), show_alert: true }).catch(() => null);
      return;
    }
    const verified = await isAdVerifiedByUser(bot, ad, tgUserId);
    if (!verified) {
      const proofType: Record<string, SocialPlatform> = { TWITTER: "twitter", TIKTOK: "tiktok", FACEBOOK: "facebook", INSTAGRAM: "instagram", LINK: "link" };
      if (proofType[ad.type]) {
        const site = publicSiteUrl();
        const link = socialStartUrl(site, tgUserId, proofType[ad.type]);
        await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "socialNeedCode"), show_alert: true }).catch(() => null);
        await bot.api.sendMessage(chatId, t(lang, "youtubeLinkPrompt", { link })).catch(() => null);
        return;
      }
      if (ad.type === "YOUTUBE") {
        const site = publicSiteUrl();
        const link = youtubeStartUrl(site, tgUserId);
        const linked = await hasYoutubeLink(tgUserId);
        const alert = !linked ? t(lang, "youtubeNeedLinkAlert") : t(lang, "youtubeNotSubscribedAlert");
        await bot.api.answerCallbackQuery(cq.id, { text: alert, show_alert: true }).catch(() => null);
        if (!linked && link) {
          await bot.api.sendMessage(chatId, t(lang, "youtubeLinkPrompt", { link })).catch(() => null);
        }
        return;
      }
      await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "carouselNotDoneAlert"), show_alert: true }).catch(() => null);
      return;
    }
    const result = await payoutTask(tgUserId, currentAdId, botRow.id);
    if (!result.ok) {
      const alertText =
        result.reason === "already_claimed"
          ? t(lang, "taskAlreadyClaimed")
          : result.reason === "own"
            ? t(lang, "taskOwnCampaign")
            : result.reason === "flagged"
              ? t(lang, "accountFlaggedAlert")
              : t(lang, "taskGone");
      await bot.api.answerCallbackQuery(cq.id, { text: alertText, show_alert: true }).catch(() => null);
      return;
    }
    await bot.api.answerCallbackQuery(cq.id).catch(() => null);
    // A light, occasional referral nudge appended right at the moment a
    // user just earned real money — the best psychological moment to ask,
    // not buried behind a menu button they have to go find themselves.
    // Random (~1-in-7) rather than every single completion, since a user
    // can watch dozens of ads per session and a nudge on every one would
    // just be noise they tune out.
    let successText = t(lang, "carouselSuccess", { amount: fmtCpc(result.workerCut), balance: fmt(result.newBalance) });
    if (Math.random() < 0.15) {
      const me = await bot.api.getMe();
      successText += t(lang, "carouselSuccessReferralNudge", { link: `https://t.me/${me.username}?start=${tgUserId}` });
    }
    await bot.api.editMessageText(chatId, messageId, successText).catch(() => null);
    if (result.adExpired) {
      const ownerUser = await prisma.user.findUnique({ where: { id: ad.userId }, select: { language: true } });
      await sendCampaignEndedReport(bot, ad, asLang(ownerUser?.language));
    }
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await advanceCarousel(bot, chatId, messageId, user.id, pending, lang, botRow.id, tgUserId);
    return;
  }

  if (action === "wcn") {
    await bot.api.answerCallbackQuery(cq.id).catch(() => null);
    await advanceCarousel(bot, chatId, messageId, user.id, pending, lang, botRow.id, tgUserId);
    return;
  }

  if (action === "wcr") {
    const r = await reportAdCore(bot, currentAdId, tgUserId);
    if (r === "already") {
      await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "reportAlready"), show_alert: true }).catch(() => null);
      return;
    }
    await bot.api.answerCallbackQuery(cq.id, { text: t(lang, "reportReceived") }).catch(() => null);
    return;
  }

  await bot.api.answerCallbackQuery(cq.id).catch(() => null);
}

/** A user's report of an ad (bot carousel and Mini App): one per user; 5 reports freeze an active ad and tell the platform. */
export async function reportAdCore(bot: TelegramBot, adId: string, tgUserId: string): Promise<"already" | "received"> {
  const already = await prisma.adReport.findUnique({ where: { adId_userId: { adId, userId: tgUserId } } });
  if (already) return "already";
  await prisma.adReport.create({ data: { adId, userId: tgUserId } });
  const updatedAd = await prisma.ad.update({ where: { id: adId }, data: { reportCount: { increment: 1 } } });
  if (updatedAd.reportCount >= 5 && updatedAd.status === "ACTIVE") {
    await prisma.ad.update({ where: { id: adId }, data: { status: "FLAGGED" } });
    if (SUPER_ADMIN_ID) {
      await bot.api.sendMessage(Number(SUPER_ADMIN_ID), `🚩 تم تجميد إعلان (${shortId(adId)}) تلقائياً بعد 5 بلاغات مستخدمين.`).catch(() => null);
    }
  }
  return "received";
}

/** «إلغاء الحملة» with a refund of what is left (bot and Mini App). */
export async function cancelAdCore(userId: string, ad: { id: string; status: string; remaining: any }): Promise<boolean> {
  const refund = Number(ad.remaining);
  // Compare-and-swap on (status, remaining) inside one transaction: a
  // repeated confirm, or a task paid out between the read above and this
  // write, must not refund twice or refund a stale amount.
  return prisma.$transaction(async (tx) => {
    const r = await tx.ad.updateMany({ where: { id: ad.id, status: ad.status as any, remaining: ad.remaining }, data: { status: "CANCELLED", remaining: 0 } });
    if (r.count !== 1) return false;
    await tx.user.update({ where: { id: userId }, data: { balance: { increment: refund } } });
    await tx.transaction.create({ data: { userId, amount: refund, currency: "internal", type: "AD_REFUND", status: "COMPLETED" } });
    return true;
  });
}

/** «تمويل إضافي» of a campaign from the balance (bot and Mini App); an expired campaign becomes active again. */
export async function topupAdCore(userId: string, ad: { id: string; status: string }, amount: number): Promise<boolean> {
  return prisma.$transaction(async (tx) => {
    if (!(await debitUserBalance(tx, userId, amount))) return false;
    await tx.ad.update({
      where: { id: ad.id },
      data: { remaining: { increment: amount }, totalBudget: { increment: amount }, status: (ad.status === "EXPIRED" ? "ACTIVE" : ad.status) as any },
    });
    await tx.transaction.create({ data: { userId, amount, currency: "internal", type: "AD_PAYMENT", status: "COMPLETED" } });
    return true;
  });
}

async function advanceCarousel(
  bot: TelegramBot,
  chatId: number,
  messageId: number,
  userId: string,
  pending: Extract<PendingAction, { mode: "watch_carousel" }>,
  lang: Lang,
  currentBotId: string,
  tgUserId: string
) {
  const nextIndex = pending.index + 1;
  if (nextIndex >= pending.queue.length) {
    await setPending(userId, null);
    await bot.api.editMessageText(chatId, messageId, t(lang, "carouselDone")).catch(() => null);
    await bot.api.sendMessage(chatId, t(lang, "mainMenuTitle"), { reply_markup: mainMenu(lang) });
    return;
  }
  const nextAdId = pending.queue[nextIndex];
  const ad = await prisma.ad.findUnique({ where: { id: nextAdId } });
  if (!ad || ad.status !== "ACTIVE" || (Number(ad.cpc) > 0 && Number(ad.remaining) < Number(ad.cpc))) {
    await advanceCarousel(bot, chatId, messageId, userId, { ...pending, index: nextIndex }, lang, currentBotId, tgUserId);
    return;
  }
  const { text, keyboard } = await buildCarouselCard(bot, ad, lang, tgUserId, currentBotId);
  await setPending(userId, { ...pending, index: nextIndex });
  // Never silently swallow a failed edit here — if Telegram rejects it for
  // any reason (including "message is not modified"), the user must still
  // see the next ad, so fall back to sending it as a fresh message instead
  // of leaving the old card on screen with no visible change.
  const edited = await bot.api
    .editMessageText(chatId, messageId, text, { reply_markup: keyboard })
    .then(() => true)
    .catch(() => false);
  if (!edited) {
    await bot.api.sendMessage(chatId, text, { reply_markup: keyboard }).catch(() => null);
  }
}

export type LaunchAdResult = { ok: true; budget: number } | { ok: false; reason: "insufficient"; budget: number; balance: number } | { ok: false; reason: "rejected"; reasons?: string[] };
/**
 * The money core of «ضع إعلانك» → confirm, shared by the bot (confirmAd) and the Mini App: balance check, auto-moderation (a
 * rejected ad is saved REJECTED and never charged), then the charge and the ad row as one atomic step.
 */
export async function launchAdCore(userId: string, type: AdTypeStr, collected: CreateAdCollected, currentBotId?: string): Promise<LaunchAdResult> {
  const budget = Number(collected.budget || 0);
  const cpc = Number(collected.cpc || 0);
  const fresh = await prisma.user.findUnique({ where: { id: userId } });
  const balance = Number(fresh?.balance || 0);
  if (budget > balance) return { ok: false, reason: "insufficient", budget, balance };
  const { ownerCut, creatorCut, workerCut } = splitCpc(cpc);
  const scope: AdScope = collected.scope === "GLOBAL" ? "GLOBAL" : "TARGETED";
  const campaignBotId = currentBotId || fresh?.botId;
  if (!campaignBotId) return { ok: false, reason: "insufficient", budget, balance };

  // Auto-moderation: scanned once at creation, no manual review step when
  // clean (stays ACTIVE, the schema default). A violation gets REJECTED
  // and never charges the advertiser.
  const scanText = [collected.target, collected.description].filter(Boolean).join(" ");
  const reasons: string[] = [];
  if (containsBannedWords(scanText)) reasons.push("كلمات محظورة في الإعلان");
  // 2026-12-17: the shared deterministic rules too (src/lib/autoApprove/textRules.ts): target format, scam/illegal patterns, link spam.
  const targetRule = moderateAdTarget(type === "LINK" || type === "TELEGRAM" ? type : "LINK", type === "LINK" && collected.target && !/^https?:\/\//i.test(collected.target) ? `https://${collected.target}` : String(collected.target || ""));
  if (type === "LINK" || type === "TELEGRAM") reasons.push(...targetRule.reasons);
  const descRule = moderateFields([{ label: "الوصف", value: collected.description, max: 1000, allowContact: true }], { adult: false });
  reasons.push(...descRule.reasons);
  if (!reasons.length && type === "LINK" && collected.target) {
    const url = /^https?:\/\//i.test(collected.target) ? collected.target : `https://${collected.target}`;
    if (await isLinkUnsafe(url)) reasons.push("الرابط مصنّف غير آمن (تصيد أو برمجيات خبيثة)");
  }
  const rejected = reasons.length > 0;
  await logDecision({ bot: "ads", kind: "ad_campaign", ref: userId, verdict: rejected ? "reject" : "approve", reasons, meta: { type, target: String(collected.target || "").slice(0, 120) } });

  // The charge and the ad row are one atomic step: the balance check is part
  // of the UPDATE itself, so two quick confirms can't both launch an ad on the
  // same money, and a failed charge never leaves a free ad behind. A rejected
  // ad is never charged.
  const adData = {
    userId,
    botId: campaignBotId,
    type: type as any,
    content: collected.target || "",
    description: collected.description || null,
    totalBudget: budget,
    cpc,
    ownerCut,
    creatorCut,
    workerCut,
    remaining: budget,
    status: rejected ? "REJECTED" : "ACTIVE",
    scope,
    targetBotId: scope === "TARGETED" ? campaignBotId : null,
  };
  if (rejected) {
    await prisma.ad.create({ data: adData });
    return { ok: false, reason: "rejected", reasons };
  }
  const launched = await prisma.$transaction(async (tx) => {
    if (!(await debitUserBalance(tx, userId, budget))) return false;
    await tx.ad.create({ data: adData });
    await tx.transaction.create({ data: { userId, amount: budget, currency: "internal", type: "AD_PAYMENT", status: "COMPLETED" } });
    return true;
  });
  if (!launched) return { ok: false, reason: "insufficient", budget, balance };
  return { ok: true, budget };
}

async function confirmAd(bot: TelegramBot, chatId: number, user: any, pending: Extract<PendingAction, { mode: "reviewing_ad" }>, lang: Lang, currentBotId: string) {
  const { type, collected } = pending;
  const r = await launchAdCore(user.id, type, collected, currentBotId);
  if (!r.ok && r.reason === "insufficient") {
    const link = `${publicSiteUrl()}/pay?uid=${user.id}`;
    await bot.api.sendMessage(chatId, t(lang, "adInsufficientBalance", { budget: fmt(r.budget), balance: fmt(r.balance), link }), { reply_markup: reviewInsufficientMenu(lang) });
    return;
  }
  await setPending(user.id, null);
  if (!r.ok) {
    const why = r.reason === "rejected" && r.reasons?.length ? "\n• " + r.reasons.join("\n• ") : "";
    await bot.api.sendMessage(chatId, t(lang, "adAutoRejected") + why, { reply_markup: mainMenu(lang) });
    return;
  }
  await bot.api.sendMessage(chatId, t(lang, "adLaunched", { budget: fmt(r.budget) }), { reply_markup: mainMenu(lang) });
}

async function sendStats(bot: TelegramBot, chatId: number, userId: string, lang: Lang) {
  const [adsCreated, spent, earned, tasksCompleted] = await Promise.all([
    prisma.ad.count({ where: { userId } }),
    prisma.transaction.aggregate({ where: { userId, type: "AD_PAYMENT" }, _sum: { amount: true } }),
    prisma.transaction.aggregate({ where: { userId, type: "TASK_REWARD" }, _sum: { amount: true } }),
    prisma.transaction.count({ where: { userId, type: "TASK_REWARD" } }),
  ]);
  await bot.api.sendMessage(
    chatId,
    t(lang, "statsTitle", { ads: adsCreated, spent: fmt(Number(spent._sum.amount || 0)), tasks: tasksCompleted, earned: fmt(Number(earned._sum.amount || 0)) }),
    { reply_markup: mainMenu(lang) }
  );
}

// "📢 إعلاناتي" — post-launch ad management (owner spec, 2026-08-31): track
// clicks/remaining budget per ad, pause/resume, cancel with refund, top up.
const AD_STATUS_LABEL_KEY: Record<string, string> = {
  ACTIVE: "adStatusActive",
  PAUSED: "adStatusPaused",
  EXPIRED: "adStatusExpired",
  CANCELLED: "adStatusCancelled",
  REJECTED: "adStatusRejected",
  FLAGGED: "adStatusFlagged",
};
function adStatusLabel(status: string, lang: Lang): string {
  const key = AD_STATUS_LABEL_KEY[status];
  return key ? t(lang, key) : status;
}
// Exact click/completion count for one ad — derived from the same
// `task_<adId>_<userId>` txHash convention used for double-claim protection
// elsewhere (there's no separate "completed" relation in this schema).
export async function countAdClicks(adId: string): Promise<number> {
  return prisma.transaction.count({ where: { type: "TASK_REWARD", txHash: { startsWith: `task_${adId}_` } } });
}
function myAdsMenu(ads: { id: string; type: string; status: string }[], lang: Lang): Keyboard {
  const kb = new Keyboard();
  for (const ad of ads) {
    kb.text(`#${shortId(ad.id)} · ${TYPE_LABEL[ad.type as AdTypeStr][lang]} · ${adStatusLabel(ad.status, lang)}`).row();
  }
  kb.text(backLabel(lang));
  return kb.resized();
}
function myAdManageMenu(ad: { status: string }, lang: Lang): Keyboard {
  const kb = new Keyboard();
  if (ad.status === "ACTIVE") {
    kb.text(t(lang, "myAdBtnPause")).text(t(lang, "myAdBtnTopup")).row();
    kb.text(t(lang, "myAdBtnCancel")).row();
  } else if (ad.status === "PAUSED") {
    kb.text(t(lang, "myAdBtnResume")).text(t(lang, "myAdBtnTopup")).row();
    kb.text(t(lang, "myAdBtnCancel")).row();
  } else if (ad.status === "EXPIRED") {
    kb.text(t(lang, "myAdBtnTopup")).text(t(lang, "myAdBtnCancel")).row();
  } else if (MYADS_DELETABLE_STATUSES.includes(ad.status)) {
    kb.text(t(lang, "myAdBtnDelete")).row();
  }
  kb.text(t(lang, "myAdBtnBackToList")).row().text(backLabel(lang));
  return kb.resized();
}
// CANCELLED/REJECTED campaigns are fully resolved (refunded on cancel,
// never charged on rejection) and have no further action available on
// them — left in the default list forever, they just pile up with no way
// to clear them out (owner report, 2026-09-06: a screen full of "ملغى"
// entries with no delete button). They stay reachable via
// "🗑 حذف نهائياً" on the manage screen for anyone who wants to review one
// before it's gone, they just don't clutter this list by default.
export const MYADS_LIST_STATUSES = ["ACTIVE", "PAUSED", "EXPIRED", "FLAGGED"];
export const MYADS_DELETABLE_STATUSES = ["CANCELLED", "REJECTED"];
async function sendMyAdsList(bot: TelegramBot, chatId: number, userId: string, lang: Lang) {
  const ads = await prisma.ad.findMany({
    where: { userId, status: { in: MYADS_LIST_STATUSES } },
    orderBy: { created_at: "desc" },
    take: 30,
  });
  if (ads.length === 0) {
    await setPending(userId, null);
    await bot.api.sendMessage(chatId, t(lang, "myAdsEmpty"), { reply_markup: mainMenu(lang) });
    return;
  }
  await setPending(userId, { mode: "myads_select" });
  await bot.api.sendMessage(chatId, t(lang, "myAdsListTitle"), { reply_markup: myAdsMenu(ads, lang) });
}
async function sendAdManageScreen(bot: TelegramBot, chatId: number, userId: string, adId: string, lang: Lang) {
  const ad = await prisma.ad.findUnique({ where: { id: adId } });
  if (!ad || ad.userId !== userId) {
    await sendMyAdsList(bot, chatId, userId, lang);
    return;
  }
  const clicks = await countAdClicks(ad.id);
  await setPending(userId, { mode: "myads_manage", adId: ad.id });
  await bot.api.sendMessage(
    chatId,
    t(lang, "myAdDetail", {
      id: shortId(ad.id),
      platform: TYPE_LABEL[ad.type as AdTypeStr][lang],
      status: adStatusLabel(ad.status, lang),
      cpc: fmtCpc(Number(ad.cpc)),
      total: fmt(Number(ad.totalBudget)),
      remaining: fmt(Number(ad.remaining)),
      spent: fmt(round2(Number(ad.totalBudget) - Number(ad.remaining))),
      clicks,
    }),
    { reply_markup: myAdManageMenu(ad, lang) }
  );
}


async function decideWithdrawal(bot: TelegramBot, chatId: number, txIdSuffix: string, approve: boolean) {
  const candidates = await prisma.transaction.findMany({ where: { status: { in: ["PENDING", "PENDING_AUDIT"] }, type: { in: ["WITHDRAWAL", "OWNER_WITHDRAWAL"] } }, take: 200 });
  const tx = candidates.find((c) => shortId(c.id) === txIdSuffix);
  if (!tx) {
    await bot.api.sendMessage(chatId, "الطلب غير موجود أو عولج مسبقاً.");
    return;
  }
  if (approve) {
    // Native TON payout: if the payout address is a valid TON address and
    // the master hot wallet is configured, sign and broadcast the transfer
    // right here instead of asking the admin to send it manually. This is
    // ONLY reached after the existing manual-approval + $20 audit-threshold
    // gate above — it automates the actual sending step, not the approval
    // decision itself.
    if (tx.destination && isTonAddress(tx.destination) && isNativeTonConfigured()) {
      // Take exclusive ownership BEFORE touching the chain: a repeated "موافقة"
      // (or two admins at once) finds the request already claimed and can never
      // broadcast a second transfer for the same request.
      if (!(await claimWithdrawal(tx.id, tx.status, "PROCESSING"))) {
        await bot.api.sendMessage(chatId, "الطلب غير موجود أو عولج مسبقاً (أو قيد التنفيذ الآن).");
        return;
      }
      let amountTon: number;
      try {
        amountTon = await usdToTon(Number(tx.amount));
        await sendTonWithdrawal(tx.destination, amountTon);
      } catch (error: any) {
        // Back to its open status so re-sending "موافقة <id>" retries. If the
        // failure is ambiguous (e.g. a timeout after broadcast) check the hot
        // wallet's history first.
        await prisma.transaction.updateMany({ where: { id: tx.id, status: "PROCESSING" }, data: { status: tx.status } });
        await bot.api.sendMessage(chatId, `⚠️ فشل الإرسال الآلي على شبكة TON: ${error.message || error}\nتحقق من سجل المحفظة أولاً، ثم أرسل "موافقة ${shortId(tx.id)}" مجدداً للمحاولة، أو حوّل المبلغ يدوياً.`);
        return;
      }
      try {
        await prisma.$transaction([
          prisma.transaction.update({ where: { id: tx.id }, data: { status: "COMPLETED" } }),
          prisma.tonTransaction.create({
            data: {
              userId: tx.userId,
              type: "WITHDRAWAL",
              amountTon,
              usdValue: Number(tx.amount),
              txHash: `withdraw_${tx.id}`,
              toAddress: tx.destination,
              status: "COMPLETED",
            },
          }),
        ]);
      } catch (error: any) {
        // The money HAS been sent: leave the request locked in PROCESSING (never
        // reopen it) so nobody can approve it again, and tell the admin.
        console.error("[withdrawal] sent but not recorded", tx.id, error);
        await bot.api.sendMessage(chatId, `⚠️ أُرسل ${amountTon.toFixed(4)} TON إلى ${tx.destination} لكن تعذّر تسجيل العملية (${shortId(tx.id)}). لا تعيد الموافقة: الطلب مقفل بحالة PROCESSING، سجّله يدوياً.`);
        return;
      }
      await bot.api.sendMessage(chatId, `✅ تمت الموافقة وأُرسل ${amountTon.toFixed(4)} TON فعلياً إلى ${tx.destination}.`);
      return;
    }
    if (!(await claimWithdrawal(tx.id, tx.status, "COMPLETED"))) {
      await bot.api.sendMessage(chatId, "الطلب غير موجود أو عولج مسبقاً.");
      return;
    }
    await bot.api.sendMessage(chatId, "✅ تمت الموافقة — حوّل المبلغ يدوياً للمستفيد.");
  } else {
    // Refund exactly once: the status change and the balance increment are one
    // transaction and only the call that wins the status change refunds.
    if (!(await rejectWithdrawal({ id: tx.id, userId: tx.userId, botId: tx.botId, type: tx.type, amount: Number(tx.amount) }))) {
      await bot.api.sendMessage(chatId, "الطلب غير موجود أو عولج مسبقاً.");
      return;
    }
    await bot.api.sendMessage(chatId, tx.type === "OWNER_WITHDRAWAL" && tx.botId ? "❌ رُفض الطلب وأُعيد المبلغ لرصيد منشئ البوت." : "❌ رُفض الطلب وأُعيد المبلغ للمستخدم.");
  }
}

/**
 * 2026-12-17: the $100 «أريد بوتاً مماثلاً» purchase is decided by the chain, not by «موافقة شراء». The reference must be the
 * USDT-TRC20 transaction hash: TronGrid confirms recipient, amount, success and confirmations; the hash can pay for one purchase only
 * (used_chain_tx). Unconfirmed = checked again by the cron; never found within 72 h or not matching = refused with the reason.
 */
export async function autoDecideBotPurchase(purchaseId: string, send: (buyerId: string, text: string) => Promise<unknown>): Promise<"approved" | "rejected" | "pending" | "skipped"> {
  const purchase = await prisma.botPurchase.findUnique({ where: { id: purchaseId } });
  if (!purchase || purchase.status !== "PENDING") return "skipped";
  const ref = String(purchase.transferReference || "").trim().toLowerCase().replace(/^0x/, "");
  const reject = async (reasons: string[]) => {
    const n = await prisma.botPurchase.updateMany({ where: { id: purchase.id, status: "PENDING" }, data: { status: "REJECTED" } });
    if (n.count !== 1) return "skipped" as const;
    await logDecision({ bot: "ads", kind: "bot_purchase", ref: purchase.id, verdict: "reject", reasons, meta: { amount: purchase.amount } });
    await send(purchase.buyerId, "❌ لم يُقبل طلب شراء البوت تلقائياً: " + reasons.join("، ") + "\nيمكنك إعادة الطلب برقم عملية USDT-TRC20 الصحيح.").catch(() => null);
    return "rejected" as const;
  };
  if (!/^[0-9a-f]{64}$/.test(ref)) return reject(["المرجع ليس رقم عملية USDT-TRC20 (hash من 64 خانة)؛ التحويل البنكي لا يمكن التحقق منه آلياً"]);
  const to = usdtWalletAddress();
  let check: Awaited<ReturnType<typeof checkTrc20Transfer>>;
  try { check = await checkTrc20Transfer(ref, to, Number(purchase.amount)); } catch { return "pending"; }   // TronGrid hiccup: the cron retries
  const ageMs = Date.now() - new Date(purchase.created_at).getTime();
  if (check.status === "pending") {
    if (!check.found && ageMs > 72 * 3600_000) return reject(["لم يُعثر على التحويل على الشبكة خلال 72 ساعة"]);
    return "pending";
  }
  if (check.status === "invalid") return reject([check.reason]);
  if (!(await claimChainTx(ref, "bot_purchase", purchase.id))) return reject(["رقم العملية هذا استُخدم لدفعة أخرى"]);
  const code = generatePurchaseCode();
  const n = await prisma.botPurchase.updateMany({ where: { id: purchase.id, status: "PENDING" }, data: { status: "APPROVED", code } });
  if (n.count !== 1) return "skipped";
  await logDecision({ bot: "ads", kind: "bot_purchase", ref: purchase.id, verdict: "approve", reasons: ["تحقق على الشبكة"], meta: { amount: check.amount, confirmations: check.confirmations } });
  const site = publicSiteUrl();
  await send(purchase.buyerId, `✅ تأكد دفعك على الشبكة وتمت الموافقة تلقائياً!\n\nكود التفعيل الخاص بك:\n${code}\n\nخطوات تفعيل بوتك:\n1. أنشئ بوتاً جديداً عبر @BotFather واحصل على التوكن.\n2. افتح: ${site}/bots\n3. ضع توكن بوتك، آيديك (${purchase.buyerId})، وكود التفعيل أعلاه.\n4. اضغط "تفعيل البوت" — سيعمل بوتك فوراً.`).catch(() => null);
  return "approved";
}

/** Cron: every purchase still PENDING is decided (or re-checked while its transfer gathers confirmations). */
export async function sweepBotPurchases(send: (buyerId: string, text: string) => Promise<unknown>): Promise<{ approved: number; rejected: number; pending: number }> {
  const out = { approved: 0, rejected: 0, pending: 0 };
  const rows = await prisma.botPurchase.findMany({ where: { status: "PENDING" }, orderBy: { created_at: "asc" }, take: 20, select: { id: true } });
  for (const r of rows) {
    const v = await autoDecideBotPurchase(r.id, send).catch(() => "pending" as const);
    if (v === "approved") out.approved++; else if (v === "rejected") out.rejected++; else if (v === "pending") out.pending++;
  }
  return out;
}

function generatePurchaseCode(): string {
  return crypto.randomBytes(6).toString("hex").toUpperCase();
}

// SUPER_ADMIN's "موافقة شراء <id>" / "رفض شراء <id>" — the manual gate on
// the $100 "أريد بوتاً مماثلاً" flow (owner spec, 2026-08-31). Approval
// mints the one-time code that /api/bots/deploy requires, tied to this
// buyer's Telegram ID specifically, and DMs it with the activation steps.
async function decideBotPurchase(bot: TelegramBot, chatId: number, idSuffix: string, approve: boolean) {
  const candidates = await prisma.botPurchase.findMany({ where: { status: "PENDING" }, take: 200 });
  const purchase = candidates.find((p) => shortId(p.id) === idSuffix);
  if (!purchase) {
    await bot.api.sendMessage(chatId, "الطلب غير موجود أو عولج مسبقاً.");
    return;
  }
  if (approve) {
    const code = generatePurchaseCode();
    await prisma.botPurchase.update({ where: { id: purchase.id }, data: { status: "APPROVED", code } });
    const site = publicSiteUrl();
    await bot.api
      .sendMessage(
        Number(purchase.buyerId),
        `✅ تمت الموافقة على عملية الشراء!\n\nكود التفعيل الخاص بك:\n${code}\n\nخطوات تفعيل بوتك:\n1. أنشئ بوتاً جديداً عبر @BotFather واحصل على التوكن.\n2. افتح: ${site}/bots\n3. ضع توكن بوتك، آيديك (${purchase.buyerId})، وكود التفعيل أعلاه.\n4. اضغط "تفعيل البوت" — سيعمل بوتك فوراً.`
      )
      .catch(() => null);
    await bot.api.sendMessage(chatId, `✅ تمت الموافقة وأُرسل كود التفعيل للمشتري ${purchase.buyerId}.`);
  } else {
    await prisma.botPurchase.update({ where: { id: purchase.id }, data: { status: "REJECTED" } });
    await bot.api
      .sendMessage(Number(purchase.buyerId), "❌ عذراً، لم يتم التحقق من عملية التحويل. تواصل مع الدعم لإعادة المحاولة.")
      .catch(() => null);
    await bot.api.sendMessage(chatId, "❌ تم رفض الطلب وإشعار المشتري.");
  }
}

async function sendDepositOptions(bot: TelegramBot, chatId: number, userId: string, lang: Lang) {
  const link = `${publicSiteUrl()}/pay?uid=${userId}`;
  await bot.api.sendMessage(chatId, t(lang, "depositChoose", { link }), { reply_markup: walletMenu(lang) });
}
