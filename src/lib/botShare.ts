import { Bot as TelegramBot, InlineKeyboard } from "grammy";

/** The same «share the bot» button on every small bot's main menu. */
export const SHARE_BOT_BUTTON = "🔗 شارك البوت";

/** One tap opens Telegram's share sheet with the bot's link and a short line about it. */
export async function sendBotShare(bot: TelegramBot, chatId: number, pitch: string): Promise<void> {
  const me = await bot.api.getMe();
  const link = `https://t.me/${me.username}`;
  await bot.api.sendMessage(chatId, `${pitch}\n${link}`, {
    reply_markup: new InlineKeyboard().url("📤 أرسله لصديق", `https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(pitch)}`),
    link_preview_options: { is_disabled: true },
  });
}
