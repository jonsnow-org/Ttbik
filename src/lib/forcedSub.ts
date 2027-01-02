// 📡 «قناة الاشتراك الإجباري» for the bots that had no such button of their own (owner, 2026-12-30: every bot gets it).
// The other templates keep their own menus. One place, stateless: the owner answers a force-reply prompt, the channel is Bot.requiredChannel.
import type { Bot as TelegramBot } from "grammy";
import { prisma } from "@/lib/prisma";
import { passesChannelGate } from "@/lib/tgMember";
import { detectCrisis } from "@/lib/hub/safety";

const TEMPLATES = new Set(["MARRIAGE_BOT", "NOVA_BOT", "MEDICAL_BOT", "FADAA_BOT", "FAQ_BOT", "ZNBT_PLATFORM_BOT", "SITE_BOT"]);
export const needsSharedForcedSub = (template: string) => TEMPLATES.has(template) || template.startsWith("HUB_");

export const FSUB_BUTTON = "📡 قناة الاشتراك الإجباري";
const MARK = "📡 أرسل معرّف القناة";
const ASK = `${MARK} أو رابطها (مثل @MyChannel) ردّاً على هذه الرسالة.\nأضف البوت مشرفاً فيها أولاً. لإيقاف الاشتراك الإجباري اكتب: إلغاء`;
const JOIN = "📢 للمتابعة اشترك أولاً في قناتنا، ثم اضغط «✅ تحققت».\nPlease join our channel, then press ✅.";

export const normChannel = (x: string) =>
  x.trim().replace(/^@/, "").replace(/^https?:\/\//i, "").replace(/^www\./i, "").replace(/^(t\.me|telegram\.me)\//i, "").replace(/^@/, "").split(/[/?#]/)[0];

export const isMemberOf = (bot: TelegramBot, channel: string, tgId: string) =>
  passesChannelGate(() => bot.api.getChatMember(`@${normChannel(channel)}`, Number(tgId)));

/** `save` is for a bot that has no Bot row of its own (the platform bot); the others write Bot.requiredChannel. */
type Row = { id: string; template: string; ownerId: string | null; requiredChannel: string | null; save?: (channel: string | null) => Promise<void> };
const isOwner = (row: Row, id: string) => id === row.ownerId || (!!process.env.SUPER_ADMIN_TELEGRAM_ID && id === process.env.SUPER_ADMIN_TELEGRAM_ID);

/** true = the update is fully handled here and must not reach the bot's own handler. Private chats only; payments are never held back. */
export async function handleForcedSub(bot: TelegramBot, row: Row, update: any): Promise<boolean> {
  if (!needsSharedForcedSub(row.template)) return false;
  const cq = update?.callback_query;
  const msg = update?.message;
  const chat = cq?.message?.chat ?? msg?.chat;
  const from = cq?.from ?? msg?.from;
  if (!chat || chat.type !== "private" || !from) return false;
  const uid = String(from.id);
  const store = async (requiredChannel: string | null) => { if (row.save) await row.save(requiredChannel); else await prisma.bot.update({ where: { id: row.id }, data: { requiredChannel } }); };
  const say = (text: string, extra: Record<string, unknown> = {}) => bot.api.sendMessage(chat.id, text, extra).then(() => undefined).catch(() => undefined);

  if (isOwner(row, uid)) {
    if (cq?.data === "fsub:set") {
      await bot.api.answerCallbackQuery(cq.id).catch(() => null);
      await say(`القناة الحالية: ${row.requiredChannel ? "@" + normChannel(row.requiredChannel) : "غير مفعّلة"}`);
      await say(ASK, { reply_markup: { force_reply: true } });
      return true;
    }
    const text = String(msg?.text || "").trim();
    if (text && String(msg?.reply_to_message?.text || "").startsWith(MARK)) {
      if (/^(إلغاء|الغاء|تخطي|skip|off)$/i.test(text)) {
        await store(null);
        await say("✅ تم إيقاف الاشتراك الإجباري.");
        return true;
      }
      const channel = normChannel(text);
      if (!/^[A-Za-z][A-Za-z0-9_]{3,31}$/.test(channel)) { await say("معرّف غير صالح. أعد المحاولة من الزر، مثال: @MyChannel"); return true; }
      await store(channel);
      const readable = await bot.api.getChatMember(`@${channel}`, Number(uid)).then(() => true).catch(() => false);
      await say(`✅ فُعّل الاشتراك الإجباري في @${channel}.${readable ? "" : "\n⚠️ أضف البوت مشرفاً في القناة، وإلا لن يستطيع التحقق."}`);
      return true;
    }
    // the button follows the owner's /start and /admin; the bot's own reply still comes from its handler
    if (/^\/(start|admin)(@\w+)?$/i.test(text)) await say("إعدادات القناة:", { reply_markup: { inline_keyboard: [[{ text: FSUB_BUTTON, callback_data: "fsub:set" }]] } });
    return false;
  }

  if (!row.requiredChannel) return false;
  if (msg && (msg.successful_payment || msg.refunded_payment)) return false;
  // a person in danger is never asked to join a channel first
  if (row.template === "HUB_MIND_BOT" && msg?.text && detectCrisis(String(msg.text))) return false;
  const member = await isMemberOf(bot, row.requiredChannel, uid);
  if (cq?.data === "fsub:check") {
    await bot.api.answerCallbackQuery(cq.id, { text: member ? "✅" : "لم تشترك بعد", show_alert: !member }).catch(() => null);
    if (member) await say("✅ شكراً لاشتراكك. أرسل /start للمتابعة.");
    return true;
  }
  if (member) return false;
  if (cq) await bot.api.answerCallbackQuery(cq.id).catch(() => null);
  await say(JOIN, { reply_markup: { inline_keyboard: [[{ text: "📢 القناة", url: `https://t.me/${normChannel(row.requiredChannel)}` }], [{ text: "✅ تحققت", callback_data: "fsub:check" }]] } });
  return true;
}
