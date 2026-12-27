/**
 * The ads & earn bots' own Mini App (AD_BOT template: the builder's owner bot and every supervisor bot), server side.
 * Every action runs for the Telegram user proven by initData signed with THIS bot's token (checked by the route before
 * anything here). The money rules are the bot's own (src/lib/adBotLogic.ts cores: payoutTask, launchAdCore, cancelAdCore,
 * topupAdCore, requestUserWithdrawalCore): nothing here pays, charges or splits money differently from the chat.
 * Remittances (src/lib/remit/office.ts, ChangeNOW partner fee) and the channels & groups exchange (src/lib/channels/exchange.ts,
 * 15% escrow commission) earn 100% for the platform: no supervisor or user share is created for them here.
 */
import { parseLocalizedNumber } from "@/lib/numberInput";
import { depositInvoiceLink } from "@/lib/starsDeposits";
import { autoProcessWithdrawal } from "@/lib/autoApprove/withdrawAuto";
import { publicSiteUrl } from "@/lib/siteUrl";
import { Bot as TelegramBot, Keyboard } from "grammy";
import type { Bot as BotRow } from "@prisma/client";
import { prisma } from "@/lib/prisma";
import { t, type Lang } from "@/lib/i18n";
import {
  AD_TYPES, MIN_CPC_BY_TYPE, MIN_WITHDRAWAL, MYADS_DELETABLE_STATUSES, MYADS_LIST_STATUSES, REFERRAL_CONTEST_TARGET, TYPE_LABEL, WATCH_TIMER_SECONDS,
  applyChainDeposit, buildAdQueue, cancelAdCore, checkAndMarkContestWinner, countAdClicks, countReferrals, ensureUser, isAdVerifiedByUser, isBotHandle,
  isChannelMember, isOwnPlatformBotChatId, isPrivateBot, launchAdCore, mintAdClick, normalizeChannelHandle, payoutTask, reportAdCore,
  requestUserWithdrawalCore, withdrawNotify, round2, sendCampaignEndedReport, shortId, topupAdCore, userWithdrawalAdminText, type AdTypeStr, type CreateAdCollected,
} from "@/lib/adBotLogic";
import { timedClickStatus } from "@/lib/watchTarget";
import { socialStartUrl, hasSocialLink, type SocialPlatform } from "@/lib/socialProof";
import { hasYoutubeLink, youtubeStartUrl } from "@/lib/youtubeLink";
import { STAR_DEPOSIT_TIERS, starsPayload, usdForStars } from "@/lib/starsPayment";
import { createWalletDepositInvoice } from "@/lib/walletDepositInvoice";
import { isNowPaymentsConfigured } from "@/lib/nowpayments";
import { availableChains, checkUserDeposits, createDepositRequest, CHAIN_LABEL, MIN_USD, MAX_USD, type Chain } from "@/lib/chainDeposits";
import { getMasterHotWalletAddress, getOrCreateTonMemo, isTonDepositConfigured } from "@/services/ton-service";
import { upsertAssetIdentity } from "@/lib/channels/assetMarket";
import { rateLimit, type TgWebAppUser } from "@/lib/match/inline";
import { handlePlatformServiceAction } from "@/lib/botApp/platformServices";
import { advertiseLinks, educationalItems, houseAds } from "@/lib/liveContent/showcase";

const SUPER_ADMIN_ID = process.env.SUPER_ADMIN_TELEGRAM_ID || "";
const site = () => publicSiteUrl();
const SOCIAL: Record<string, SocialPlatform> = { TWITTER: "twitter", TIKTOK: "tiktok", FACEBOOK: "facebook", INSTAGRAM: "instagram", LINK: "link" };

export type AppResult = { ok: true; [k: string]: unknown } | { ok: false; error: string; code?: string; [k: string]: unknown };
const fail = (error: string, code?: string, extra: Record<string, unknown> = {}): AppResult => ({ ok: false, error, ...(code ? { code } : {}), ...extra });
const isType = (v: unknown): v is AdTypeStr => typeof v === "string" && (AD_TYPES as string[]).includes(v);
const num = (v: unknown) => Number(String(v ?? "").replace(/[^0-9.]/g, ""));

// Required-channel gate (the bot asks for it on /start; the app asks too, for every user who is not the platform or the bot's supervisor).
const gateCache = new Map<string, { at: number; ok: boolean }>();
async function passesChannelGate(bot: TelegramBot, botRow: BotRow, tgId: string, fresh = false): Promise<boolean> {
  if (!botRow.requiredChannel || tgId === SUPER_ADMIN_ID || tgId === botRow.ownerId) return true;
  const key = `${botRow.id}:${tgId}`;
  const hit = gateCache.get(key);
  if (!fresh && hit && Date.now() - hit.at < 5 * 60_000) return hit.ok;
  const ok = await isChannelMember(bot, botRow.requiredChannel, tgId);
  gateCache.set(key, { at: Date.now(), ok });
  return ok;
}

/** The ad as the earn list shows it; the link to open is only handed out by earn_open (which starts the anti-cheat clock). */
function earnCard(ad: any, lang: Lang) {
  const type = ad.type as AdTypeStr;
  const handle = type === "TELEGRAM" ? normalizeChannelHandle(String(ad.content)) : null;
  const botTarget = handle !== null && isBotHandle(handle);
  return {
    id: ad.id, short: shortId(ad.id), type, platform: TYPE_LABEL[type][lang],
    description: ad.description ? String(ad.description) : null,
    forced: Number(ad.cpc) === 0, reward: Number(ad.workerCut),
    kind: handle !== null && !botTarget ? "join" : botTarget ? "bot" : "visit",
    timer: type !== "TELEGRAM" || botTarget ? WATCH_TIMER_SECONDS : 0,
  };
}

/** Same pool rule as the chat's carousel (buildAdQueue): this bot's targeted campaigns + the global pool, active, funded, not done. */
async function eligibleAd(tgId: string, botId: string, adId: string) {
  const ad = await prisma.ad.findUnique({ where: { id: adId } });
  if (!ad || ad.status !== "ACTIVE") return null;
  if (!(ad.scope === "GLOBAL" || (ad.scope === "TARGETED" && ad.botId === botId))) return null;
  if (!String(ad.content || "").trim()) return null;
  if (Number(ad.cpc) > 0 && (ad.userId === tgId || Number(ad.remaining) < Number(ad.cpc))) return null;
  return ad;
}

function phoneKeyboard(lang: Lang): Keyboard {
  return new Keyboard().requestContact(t(lang, "btnSharePhone")).row().text(t(lang, "btnBack")).resized();
}

export async function handleAdAppAction(botRow: BotRow, tg: TgWebAppUser, action: string, body: any): Promise<AppResult> {
  const tgId = tg.id;
  if (tgId !== SUPER_ADMIN_ID && (await isPrivateBot(botRow.id))) return fail("🔒 هذا البوت خاص بإدارة المنصة.", "private");
  const bot = new TelegramBot(botRow.token);
  const user = await ensureUser(botRow.id, tgId, botRow);
  await upsertAssetIdentity({ id: tgId, firstName: tg.firstName || "", lastName: tg.lastName || null, username: tg.username || null, phoneNumber: user.phoneNumber || null, phoneVerified: !!user.phoneVerified }).catch(() => null);
  const lang: Lang = user.language === "en" ? "en" : "ar";

  if (action === "init" || action === "gate_check") {
    const joined = await passesChannelGate(bot, botRow, tgId, action === "gate_check");
    const me = await bot.api.getMe().catch(() => null);
    return {
      ok: true,
      gate: joined ? null : { channel: normalizeChannelHandle(botRow.requiredChannel || "") },
      user: { id: tgId, firstName: tg.firstName || "", username: tg.username || "", lang, balance: Number(user.balance || 0), phoneVerified: !!user.phoneVerified },
      bot: { username: me?.username || "" },
      config: {
        types: AD_TYPES.map((k) => ({ type: k, ar: TYPE_LABEL[k].ar, en: TYPE_LABEL[k].en, minCpc: MIN_CPC_BY_TYPE[k] })),
        minWithdrawal: MIN_WITHDRAWAL, timer: WATCH_TIMER_SECONDS, contestTarget: REFERRAL_CONTEST_TARGET,
        stars: STAR_DEPOSIT_TIERS.map((s) => ({ stars: s, usd: round2(usdForStars(s)) })),
        crypto: isNowPaymentsConfigured(), ton: isTonDepositConfigured(),
        chains: availableChains().map((c) => ({ chain: c, label: CHAIN_LABEL[c] })), chainMin: MIN_USD, chainMax: MAX_USD,
      },
    };
  }
  if (action === "lang") {
    const next: Lang = body?.lang === "en" ? "en" : "ar";
    await prisma.user.update({ where: { id: tgId }, data: { language: next } });
    return { ok: true, lang: next };
  }
  if (!(await passesChannelGate(bot, botRow, tgId))) return fail("انضم إلى قناة البوت أولاً.", "gate");
  const platformService = await handlePlatformServiceAction(botRow, tg, action, body, {
    firstName: tg.firstName || "", lastName: tg.lastName || null, username: tg.username || null,
    phoneNumber: user.phoneNumber || null, phoneVerified: !!user.phoneVerified,
  });
  if (platformService) return platformService;

  switch (action) {
    // ------------------------------------------------------------------ 👀 شاهد واربح
    case "earn_list": {
      if (!isType(body?.type)) return fail("اختر المنصة.");
      const ids = await buildAdQueue(tgId, body.type, botRow.id);
      const ads = ids.length ? await prisma.ad.findMany({ where: { id: { in: ids } } }) : [];
      const byId = new Map(ads.map((a) => [a.id, a]));
      const cards = ids.map((id) => byId.get(id)).filter(Boolean).map((a) => earnCard(a, lang));
      // Real house ads for Sham AI's own tools, bots and pages fill the feed honestly: labelled «مميز · من شام AI», no reward, never counted.
      return { ok: true, ads: cards, house: cards.length < 3 ? houseAds(lang, 4) : [], advertise: advertiseLinks(lang) };
    }
    case "earn_open": {
      const ad = await eligibleAd(tgId, botRow.id, String(body?.adId || ""));
      if (!ad) return fail(t(lang, "taskGone"), "gone");
      const type = ad.type as AdTypeStr;
      const handle = type === "TELEGRAM" ? normalizeChannelHandle(String(ad.content)) : null;
      if (handle !== null && !isBotHandle(handle)) {
        return { ok: true, url: `https://t.me/${handle}`, telegram: true, timer: 0 };
      }
      const click = await mintAdClick(ad.id, tgId, botRow.id);
      if (handle !== null) {
        const target = await bot.api.getChat(`@${handle}`).catch(() => null);
        const ownPlatformBot = !!target && await isOwnPlatformBotChatId(target.id);
        if (ownPlatformBot) {
          return { ok: true, url: `https://t.me/${handle}?start=adv_${click.id}`, telegram: true, timer: 0 };
        }
      }
      // Open the watch page first. Only its explicit POST /open click starts
      // the authoritative server timer; the miniapp's own clock is cosmetic.
      return { ok: true, url: `${site()}/watch/${click.id}`, telegram: false, timer: WATCH_TIMER_SECONDS };
    }
    case "earn_status": {
      const ad = await eligibleAd(tgId, botRow.id, String(body?.adId || ""));
      if (!ad) return fail(t(lang, "taskGone"), "gone");
      const click = await prisma.adClick.findUnique({
        where: { adId_userId: { adId: ad.id, userId: tgId } },
        select: { issuedAt: true, verified: true },
      });
      return { ok: true, ...timedClickStatus(click, Date.now(), WATCH_TIMER_SECONDS) };
    }
    case "earn_verify": {
      if (!user.phoneVerified) return fail(t(lang, "phoneRequiredAlert"), "phone");
      if (user.multiAccountFlag) return fail(t(lang, "accountFlaggedAlert"), "flagged");
      const ad = await eligibleAd(tgId, botRow.id, String(body?.adId || ""));
      if (!ad) return fail(t(lang, "taskGone"), "gone");
      if (Number(ad.cpc) === 0) return fail(t(lang, "taskGone"), "gone"); // forced platform ads carry no reward (no verify button in the chat either)
      if (ad.userId === tgId) return fail(t(lang, "taskOwnCampaign"), "own");
      const verified = await isAdVerifiedByUser(bot, ad, tgId);
      if (!verified) {
        return fail(t(lang, "carouselNotDoneAlert"), "not_done");
      }
      const r = await payoutTask(tgId, ad.id, botRow.id);
      if (!r.ok) {
        const msg = r.reason === "already_claimed" ? t(lang, "taskAlreadyClaimed") : r.reason === "own" ? t(lang, "taskOwnCampaign") : r.reason === "flagged" ? t(lang, "accountFlaggedAlert") : t(lang, "taskGone");
        return fail(msg, r.reason);
      }
      if (r.adExpired) {
        const owner = await prisma.user.findUnique({ where: { id: ad.userId }, select: { language: true } });
        await sendCampaignEndedReport(bot, ad, owner?.language === "en" ? "en" : "ar");
      }
      return { ok: true, reward: r.workerCut, balance: r.newBalance };
    }
    case "earn_report": {
      const ad = await prisma.ad.findUnique({ where: { id: String(body?.adId || "") } });
      if (!ad) return fail(t(lang, "taskGone"), "gone");
      const r = await reportAdCore(bot, ad.id, tgId);
      return r === "already" ? fail(t(lang, "reportAlready"), "already") : { ok: true, message: t(lang, "reportReceived") };
    }
    case "phone_prompt": {
      // The chat's own «share phone» keyboard: verification is complete only after
      // the incoming contact message is written to User.phoneVerified.
      try {
        await bot.api.sendMessage(Number(tgId), t(lang, "phoneVerifyPrompt"), { reply_markup: phoneKeyboard(lang) });
        return { ok: true };
      } catch {
        return fail(lang === "en"
          ? "Could not send the phone-sharing button. Open the bot chat and send /start."
          : "تعذّر إرسال زر مشاركة الرقم. افتح محادثة البوت وأرسل /start.", "phone_prompt_failed");
      }
    }
    case "accounts": {
      const plats: SocialPlatform[] = ["twitter", "tiktok", "facebook", "instagram", "link"];
      const linked = Object.fromEntries(await Promise.all(plats.map(async (p) => [p, await hasSocialLink(tgId, p)] as const)));
      return { ok: true, linked: { ...linked, youtube: await hasYoutubeLink(tgId).catch(() => false) } };
    }
    case "link_account": {
      // The account-link page is sent into the chat (same message as «🔗 حساباتي»), so the app itself never opens the site.
      const p = String(body?.platform || "");
      const link = p === "youtube" ? youtubeStartUrl(site(), tgId) : (["twitter", "tiktok", "facebook", "instagram", "link"] as string[]).includes(p) ? socialStartUrl(site(), tgId, p as SocialPlatform) : null;
      if (!link) return fail(p === "youtube" ? t(lang, "youtubeLinkUnconfigured") : "منصة غير معروفة.");
      await bot.api.sendMessage(Number(tgId), t(lang, "youtubeLinkPrompt", { link })).catch(() => null);
      return { ok: true };
    }

    // ------------------------------------------------------------------ ➕ ضع إعلانك
    case "ad_check_target": {
      if (!isType(body?.type)) return fail("اختر المنصة.");
      const target = String(body?.target || "").trim();
      if (!target) return fail(t(lang, "adTargetEmptyError"));
      if (body.type !== "TELEGRAM") return { ok: true };
      const raw = normalizeChannelHandle(target);
      const handle = `@${raw}`;
      const chat = await bot.api.getChat(handle).catch(() => null);
      if (!chat) return fail(t(lang, "adTelegramChannelNotFound", { handle }), "not_found");
      if (isBotHandle(raw)) return { ok: true, note: t(lang, (await isOwnPlatformBotChatId(chat.id)) ? "adTelegramBotTargetOwnPlatform" : "adTelegramBotTargetExternal", { handle }) };
      const me = await bot.api.getMe();
      const m = await bot.api.getChatMember(handle, me.id).catch(() => null);
      return { ok: true, note: !m || !["administrator", "creator"].includes(m.status) ? t(lang, "adTelegramBotNotAdminWarning", { handle }) : null };
    }
    case "ad_create": {
      if (!rateLimit(`adapp-create:${tgId}`, 10, 600_000)) return fail("طلبات كثيرة، تمهّل قليلاً.");
      if (!isType(body?.type)) return fail("اختر المنصة.");
      const type = body.type as AdTypeStr;
      const c: CreateAdCollected = {
        scope: body.scope === "GLOBAL" ? "GLOBAL" : "TARGETED",
        description: String(body.description || "").trim().slice(0, 600),
        target: String(body.target || "").trim().slice(0, 500),
        budget: num(body.budget), cpc: num(body.cpc),
      };
      if (!c.description) return fail(t(lang, "adDescriptionEmptyError"));
      if (!c.target) return fail(t(lang, "adTargetEmptyError"));
      if (type === "TELEGRAM" && !(await bot.api.getChat(`@${normalizeChannelHandle(c.target)}`).catch(() => null))) return fail(t(lang, "adTelegramChannelNotFound", { handle: `@${normalizeChannelHandle(c.target)}` }));
      if (!Number.isFinite(c.budget) || !(c.budget! > 0)) return fail(t(lang, "adBudgetError"));
      const min = MIN_CPC_BY_TYPE[type];
      if (!Number.isFinite(c.cpc) || c.cpc! < min) return fail(t(lang, "adCpcMinError", { platform: TYPE_LABEL[type][lang], min }));
      if (c.cpc! > c.budget!) return fail(t(lang, "adCpcOverBudgetError"));
      const r = await launchAdCore(tgId, type, c, botRow.id);
      if (!r.ok && r.reason === "insufficient") return fail(`رصيدك ${r.balance.toFixed(2)}$ لا يكفي ميزانية ${r.budget.toFixed(2)}$. اشحن محفظتك ثم أكّد.`, "insufficient", { balance: r.balance, budget: r.budget });
      if (!r.ok) return fail(t(lang, "adAutoRejected") + (r.reason === "rejected" && r.reasons?.length ? " — " + r.reasons.join("، ") : ""), "rejected");
      return { ok: true, budget: r.budget };
    }

    // ------------------------------------------------------------------ 📢 إعلاناتي
    case "my_ads": {
      const ads = await prisma.ad.findMany({ where: { userId: tgId, status: { in: MYADS_LIST_STATUSES as any } }, orderBy: { created_at: "desc" }, take: 30 });
      const rows = await Promise.all(ads.map(async (a) => ({
        id: a.id, short: shortId(a.id), type: a.type, platform: TYPE_LABEL[a.type as AdTypeStr][lang], status: a.status, description: a.description, content: a.content,
        cpc: Number(a.cpc), total: Number(a.totalBudget), remaining: Number(a.remaining), spent: round2(Number(a.totalBudget) - Number(a.remaining)), clicks: await countAdClicks(a.id),
        scope: a.scope,
      })));
      return { ok: true, ads: rows, examples: rows.length ? [] : educationalItems("ads", lang), advertise: advertiseLinks(lang) };
    }
    case "ad_op": {
      const ad = await prisma.ad.findUnique({ where: { id: String(body?.adId || "") } });
      if (!ad || ad.userId !== tgId) return fail(t(lang, "myAdNotFound"), "gone");
      const op = String(body?.op || "");
      if (op === "pause" && ad.status === "ACTIVE") { await prisma.ad.update({ where: { id: ad.id }, data: { status: "PAUSED" } }); return { ok: true, message: t(lang, "myAdPaused") }; }
      if (op === "resume" && ad.status === "PAUSED") { await prisma.ad.update({ where: { id: ad.id }, data: { status: "ACTIVE" } }); return { ok: true, message: t(lang, "myAdResumed") }; }
      const open = ad.status === "ACTIVE" || ad.status === "PAUSED" || ad.status === "EXPIRED";
      if (op === "topup" && open) {
        const amount = round2(parseLocalizedNumber(String(body?.amount ?? "")));
        if (!Number.isFinite(amount) || amount <= 0) return fail(t(lang, "myAdTopupInvalid"));
        const fresh = await prisma.user.findUnique({ where: { id: tgId } });
        if (amount > Number(fresh?.balance || 0) || !(await topupAdCore(tgId, ad, amount))) return fail(`رصيدك ${Number(fresh?.balance || 0).toFixed(2)}$ لا يكفي ${amount.toFixed(2)}$.`, "insufficient");
        return { ok: true, message: t(lang, "myAdTopupDone", { amount: `$${amount.toFixed(2)}`, remaining: `$${round2(Number(ad.remaining) + amount).toFixed(2)}` }) };
      }
      if (op === "cancel" && open) {
        if (!(await cancelAdCore(tgId, ad))) return fail(t(lang, "myAdNotFound"), "gone");
        return { ok: true, message: t(lang, "myAdCancelledOk", { amount: `$${Number(ad.remaining).toFixed(2)}` }) };
      }
      if (op === "delete" && MYADS_DELETABLE_STATUSES.includes(ad.status)) { await prisma.ad.delete({ where: { id: ad.id } }); return { ok: true, message: t(lang, "myAdDeletedOk") }; }
      return fail("هذا الإجراء غير متاح لهذه الحملة الآن.");
    }

    // ------------------------------------------------------------------ 📊 / 🙌 / 💰
    case "stats": {
      const [ads, spent, earned, tasks] = await Promise.all([
        prisma.ad.count({ where: { userId: tgId } }),
        prisma.transaction.aggregate({ where: { userId: tgId, type: "AD_PAYMENT" }, _sum: { amount: true } }),
        prisma.transaction.aggregate({ where: { userId: tgId, type: "TASK_REWARD" }, _sum: { amount: true } }),
        prisma.transaction.count({ where: { userId: tgId, type: "TASK_REWARD" } }),
      ]);
      return { ok: true, ads, spent: Number(spent._sum.amount || 0), earned: Number(earned._sum.amount || 0), tasks };
    }
    case "referrals": {
      const me = await bot.api.getMe().catch(() => null);
      const count = await countReferrals(tgId);
      const won = await checkAndMarkContestWinner(bot, botRow, user, count);
      return { ok: true, count, won, full: !won && count >= REFERRAL_CONTEST_TARGET, target: REFERRAL_CONTEST_TARGET, link: me?.username ? `https://t.me/${me.username}?start=${tgId}` : "" };
    }
    case "wallet": {
      const [fresh, txs] = await Promise.all([
        prisma.user.findUnique({ where: { id: tgId } }),
        prisma.transaction.findMany({ where: { userId: tgId }, orderBy: { created_at: "desc" }, take: 15, select: { id: true, amount: true, type: true, status: true, created_at: true, currency: true } }),
      ]);
      return { ok: true, balance: Number(fresh?.balance || 0), txs: txs.map((x) => ({ id: shortId(x.id), amount: Number(x.amount), type: x.type, status: x.status, at: x.created_at.toISOString() })) };
    }
    case "deposit_stars": {
      const stars = Number(body?.stars);
      if (!(STAR_DEPOSIT_TIERS as readonly number[]).includes(stars)) return fail("اختر باقة نجوم.");
      const usd = usdForStars(stars).toFixed(2);
      const title = (lang === "ar" ? "شحن رصيد المحفظة" : "Wallet top-up").slice(0, 32);
      const description = (lang === "ar" ? `شحن ${usd}$ في رصيدك عبر نجوم تيليجرام` : `Add $${usd} to your balance via Telegram Stars`).slice(0, 255);
      try {
        // Same payload as the chat's invoice: the bot's successful_payment handler credits it (idempotent on the charge id).
        const inv = await depositInvoiceLink("ADBOT_DEPOSIT", tgId, stars); // created by the platform bot, credited there
        if (!inv.ok) return fail(inv.error);
        return { ok: true, link: inv.link };
      } catch (e) {
        console.error("bot-app createInvoiceLink failed", (e as Error)?.message);
        return fail("تعذّر إنشاء فاتورة النجوم الآن.");
      }
    }
    case "deposit_crypto": {
      const r = await createWalletDepositInvoice(tgId, body?.amount);
      return r.ok ? { ok: true, url: r.invoiceUrl } : fail(r.error);
    }
    case "deposit_ton": {
      if (!isTonDepositConfigured()) return fail("إيداع TON غير متاح حالياً.");
      return { ok: true, address: getMasterHotWalletAddress(), memo: await getOrCreateTonMemo(tgId) };
    }
    case "deposit_chain": {
      const chain = String(body?.chain || "") as Chain;
      if (!availableChains().includes(chain)) return fail("هذه العملة غير متاحة حالياً.");
      const r = await createDepositRequest(tgId, chain, num(body?.usd));
      if (!r.ok) {
        const why: Record<string, string> = { range: `المبلغ يجب أن يكون بين ${MIN_USD}$ و${MAX_USD}$.`, too_many: "لديك طلبات إيداع مفتوحة كثيرة. أكمل أحدها أو انتظر انتهاءها.", price: "تعذّر الحصول على سعر موثوق الآن، حاول بعد قليل.", busy: "ازدحام مؤقت، أعد المحاولة.", no_address: "هذه العملة غير متاحة حالياً." };
        return fail(why[r.reason] || "تعذّر إنشاء الطلب.");
      }
      return { ok: true, request: { address: r.address, amount: r.amount, asset: r.asset, usd: r.usd, expiresInMin: r.expiresInMin, chain } };
    }
    case "deposit_chain_check": {
      const r = await checkUserDeposits(tgId, applyChainDeposit);
      const fresh = await prisma.user.findUnique({ where: { id: tgId } });
      return { ok: true, credited: r.credited.reduce((a, c) => a + c.usd, 0), pending: r.pending, readFailed: r.readFailed, balance: Number(fresh?.balance || 0) };
    }
    case "withdraw": {
      if (!rateLimit(`adapp-wd:${tgId}`, 5, 600_000)) return fail("طلبات كثيرة، تمهّل قليلاً.");
      const address = String(body?.address || "").trim();
      if (address.length < 10) return fail(t(lang, "withdrawAddressError"));
      const amount = num(body?.amount);
      const r = await requestUserWithdrawalCore(tgId, address, amount);
      if (!r.ok) return fail(r.reason === "min" ? t(lang, "withdrawMinError", { min: MIN_WITHDRAWAL }) : t(lang, "withdrawInsufficient", { balance: `$${r.balance.toFixed(2)}` }));
      await autoProcessWithdrawal(r.id, withdrawNotify(bot)).catch((e) => console.error("[auto withdrawal]", e)); // 2026-12-17: rules decide, not the owner
      return { ok: true, message: t(lang, "withdrawSent", { amount: `$${amount.toFixed(2)}` }) };
    }

  }
  return fail("طلب غير معروف.");
}
