import { prisma } from "@/lib/prisma";
import { sendTelegramBroadcast, type TelegramBroadcastResult } from "@/lib/telegramBroadcast";

// Shared by the small bot templates: an owner broadcast and the daily reminder crons. Both go through sendTelegramBroadcast,
// so they pause between batches and retry after Telegram's 429 instead of silently dropping the rest of the list.

/** This bot's own people: everyone who pressed /start in it, plus its own user rows that predate BotVisit tracking. Never the owner. */
export async function botRecipients(botId: string, ownIds: string[], excludeId: string): Promise<string[]> {
  const visits = await prisma.botVisit.findMany({ where: { botId }, select: { tgUserId: true } }).catch(() => [] as { tgUserId: string }[]);
  return [...new Set([...visits.map((v) => v.tgUserId), ...ownIds])].filter((id) => id !== excludeId);
}

/** A direct Bot API send that throws Telegram's own error object, so the 429 retry above can read retry_after. */
export async function telegramSend(token: string, chatId: number, text: string): Promise<void> {
  const res = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ chat_id: chatId, text }),
  });
  const data = await res.json().catch(() => ({}));
  if (!data?.ok) throw data;
}

/**
 * One message per person (each with its own text) from one bot. `onBlocked` is called for a person who can no longer be
 * reached (blocked the bot or deleted the account), so the caller can stop queueing them.
 */
export async function sendPersonalMessages(
  token: string,
  texts: Map<string, string>,
  onBlocked?: (id: string) => Promise<unknown>,
): Promise<TelegramBroadcastResult> {
  return sendTelegramBroadcast([...texts.keys()], "", async (chatId) => {
    try {
      await telegramSend(token, chatId, texts.get(String(chatId)) || "");
    } catch (error) {
      if (onBlocked && (error as { error_code?: number })?.error_code === 403) await onBlocked(String(chatId)).catch(() => null);
      throw error;
    }
  });
}
