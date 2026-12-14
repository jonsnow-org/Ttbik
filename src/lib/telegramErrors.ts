/**
 * Telegram errors that only mean "this person is not reachable any more" (they blocked the bot, deleted their account, or the chat is gone).
 * They are NOT bugs: the owner must not get a «خطأ غير متوقع» message for each of them and they must not become auto-error issues
 * (owner screenshots 2026-12-14: HUB_APP_BOT and MARRIAGE_BOT, «403: Forbidden: bot was blocked by the user», many per hour, also from the backlog
 * Telegram redelivers after a server switch). Everything else is still reported as before.
 */
export function isUserUnreachableError(err: unknown): boolean {
  const e = err as { error_code?: number; description?: string; message?: string } | null;
  if (!e) return false;
  const text = `${e.description ?? ""} ${e.message ?? ""}`;
  if (e.error_code === 403 || /\b403\b/.test(text)) {
    return /bot was blocked by the user|user is deactivated|bot can't initiate conversation with a user|bot was kicked|chat_write_forbidden/i.test(text);
  }
  return /chat not found/i.test(text) && /Call to '(sendMessage|sendPhoto|sendDocument|sendVideo|copyMessage|editMessageText)' failed/.test(text) && (e.error_code === 400 || /\b400\b/.test(text));
}
