// Bots promoting each other (owner's order 2026-12-28: "the dating bot shows an ad for another bot, and so on for the other bots"). A grammY
// API transformer for the owner's public bots: now and then one of the bot's own messages to a user carries one extra link button to
// another project of the network (lib/houseNetwork.ts). It never adds a message of its own, never touches a reply keyboard, a money step
// or a short confirmation, never shows the bot itself, and shows at most once every 8 hours in a chat (per server instance).
// Sham Pro, the models, Athar's own bot and the owner-only bots are left alone. Tests: src/lib/__tests__/botCrossPromo.test.ts.
import type { Transformer } from "grammy";
import { pickPromo, TEMPLATE_SELF } from "@/lib/houseNetwork";
import { isPlatformOwner } from "@/lib/platformOwner";

/** The public bots that carry the network's link button, with the projects each one shows first (the owner's examples). */
export const PROMO_TEMPLATES: Record<string, string[]> = {
  AD_BOT: ["palmyra", "zenobia"],
  MARRIAGE_BOT: ["athar"],
  JOBS_BOT: [],
  MEDICAL_BOT: [],
  CONFESSION_BOT: [],
  NAME_COMPAT_BOT: ["match"],
  QUIZ_BOT: [],
  STREAK_BOT: [],
  PRAYER_BOT: ["streak"],
  CAPSULE_BOT: [],
  FADAA_BOT: [],
  ZENOBIA_BOT: ["palmyra", "athar"],
};

const GAP_MS = 8 * 3_600_000;
const MIN_TEXT = 40;
// a message about money, a payment, a wallet or a code stays exactly as the bot wrote it
const MONEY = /(دفع|ادفع|فاتورة|محفظ|رصيد|سحب|إيداع|ايداع|تحويل|حوال|USDT|TON\b|نجوم|⭐|Stars|invoice|wallet|withdraw|deposit|payment|كود|رمز التحقق|OTP)/i;
const lastShown = new Map<string, number>();

type InlineButton = { text: string; url?: string; callback_data?: string };
type Markup = { inline_keyboard?: InlineButton[][]; keyboard?: unknown; remove_keyboard?: unknown; force_reply?: unknown };

/** The reply_markup to send instead (one extra row), or null to send the message unchanged. Exported for tests. */
export function withPromoRow(template: string, chatId: unknown, text: unknown, markup: unknown, now = Date.now(), seen = lastShown): Markup | null {
  const prefer = PROMO_TEMPLATES[template];
  if (!prefer) return null;
  const chat = typeof chatId === "number" ? chatId : /^\d+$/.test(String(chatId ?? "")) ? Number(chatId) : NaN;
  if (!Number.isFinite(chat) || chat <= 0 || isPlatformOwner(chat)) return null;   // private chats with users only
  const body = String(text ?? "");
  if (body.length < MIN_TEXT || MONEY.test(body)) return null;
  let plain: Markup | null = null;
  if (markup && typeof markup === "object") {
    const m = markup as { toJSON?: () => unknown };
    plain = (typeof m.toJSON === "function" ? m.toJSON() : m) as Markup;
    if (!Array.isArray(plain.inline_keyboard) || plain.keyboard || plain.remove_keyboard || plain.force_reply) return null;
    if (plain.inline_keyboard.length >= 8) return null;
    if (plain.inline_keyboard.some((row) => row.some((b) => MONEY.test(String(b?.text || ""))))) return null;
  }
  const key = `${template}:${chat}`;
  const last = seen.get(key);
  if (last !== undefined && now - last < GAP_MS) return null;
  const promo = pickPromo({ self: TEMPLATE_SELF[template] || "", prefer, seed: Math.floor(now / GAP_MS) + chat });
  if (!promo) return null;
  if (seen.size > 5000) seen.clear();
  seen.set(key, now);
  const row: InlineButton[] = [{ text: `✨ ${promo.icon} ${promo.title}`, url: promo.url }];
  return { inline_keyboard: [...(plain?.inline_keyboard || []), row] };
}

export function crossPromoTransformer(template: string): Transformer {
  return async (prev, method, payload, signal) => {
    if (method === "sendMessage" && PROMO_TEMPLATES[template]) {
      try {
        const p = payload as Record<string, unknown>;
        const next = withPromoRow(template, p.chat_id, p.text, p.reply_markup);
        if (next) return prev(method, { ...p, reply_markup: next } as never, signal);
      } catch { /* the promo is optional: never block a message because of it */ }
    }
    return prev(method, payload, signal);
  };
}
