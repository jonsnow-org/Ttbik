/**
 * Sham's words reach Telegram as the model wrote them, in Markdown («أنا **شام برو**»). They were sent as plain text, so Telegram showed the
 * stars literally (owner's screenshot of the bot, 2026-12-11). Every Sham send in a Telegram chat (the live typist, the final edit, the checked
 * send, the card) goes through one bot, so the bot's API converts there: a sendMessage / editMessageText whose text carries Markdown and no
 * parse_mode goes as Telegram HTML (the converter the coding model already uses), and when Telegram refuses that markup the same words go
 * again without the marks. Formatting only: no word of the answer is changed or dropped.
 */
import type { Bot as TelegramBot } from "grammy";
import { markdownToTelegramHtml, stripMarkdown } from "@/lib/telegramMarkdown";

const MARKS = /\*\*|__|`|~~|^\s{0,3}#{1,6}\s|\[[^\]\n]+\]\(https?:\/\//m;

/** Does this text carry Markdown that Telegram would otherwise show literally? */
export function hasMarkdown(text: string): boolean {
  return MARKS.test(String(text || ""));
}

/** While the answer streams, a bold pair may still be open («أنا **شام»): its opening stars are dropped from this edit (the next edit carries the closed pair). */
export function closedPairs(text: string): string {
  const n = (text.match(/\*\*/g) || []).length;
  if (n % 2 === 0) return text;
  const i = text.lastIndexOf("**");
  return text.slice(0, i) + text.slice(i + 2);
}

const installed = new WeakSet<object>();

/** Install once per bot API. Messages with their own parse_mode or entities, and text with no Markdown, pass unchanged. */
export function installShamTelegramFormat(bot: TelegramBot | null | undefined): void {
  const api = (bot as any)?.api;
  if (!api?.config?.use || installed.has(api)) return;
  installed.add(api);
  api.config.use(async (prev: any, method: string, payload: any, signal: any) => {
    const text = payload?.text;
    if (typeof text !== "string" || payload?.parse_mode || payload?.entities || !hasMarkdown(text)) return prev(method, payload, signal);
    if (method === "sendMessageDraft") return prev(method, { ...payload, text: stripMarkdown(text) }, signal);    // a draft is replaced by the committed message
    if (method !== "sendMessage" && method !== "editMessageText") return prev(method, payload, signal);
    const html = markdownToTelegramHtml(closedPairs(text));
    const res = html.length <= 4096 ? await prev(method, { ...payload, text: html, parse_mode: "HTML" }, signal) : null;
    if (res && res.ok !== false) return res;
    if (res && /not modified/i.test(String(res.description || ""))) return res;
    return prev(method, { ...payload, text: stripMarkdown(text).slice(0, 4096) }, signal);           // refused markup (or too long as HTML): the same words, no marks
  });
}
